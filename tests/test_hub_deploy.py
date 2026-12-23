"""The opt-in hub deploy of `opsctl update` (settings hub_deploy, personal lane only): wrangler login check, D1
backup, migrations, deploy, /health. wrangler, npm and curl are stubbed (FakeRun records argv); nothing reaches the
network or Cloudflare."""
import json
import os
import stat
import subprocess
import unittest
from unittest import mock

from opsctl import settings, updater
from tests.test_update_merge import MergeCase
from tests.test_updater import FakeRun, git

HUB = "milosanokklis-debug/ops-hub"
URL = "https://hub.example.com"


class Run(FakeRun):
    def __init__(self):
        super().__init__()
        self.health = '{"ok":true,"version":"x"}'

    def __call__(self, argv, cwd=None, env=None, **kw):
        p = super().__call__(argv, cwd=cwd, env=env, **kw)
        if argv[0] == "curl" and p.returncode == 0:
            return subprocess.CompletedProcess(argv, 0, self.health, "")
        return p


class DeployCase(MergeCase):
    def setUp(self):
        super().setUp()
        self.run = Run()
        self.hubrepo = self.make_repo("ops-hub", os.path.join(self.code, "ops-hub"))
        self.slug(self.hubrepo, HUB)
        os.makedirs(os.path.join(self.hubrepo, "node_modules"))
        self.env = {"PATH": os.environ["PATH"], "HOME": self.home, "OPS_HUB_URL": URL}

    def advance(self, name, n=1, paths=None):
        """A worker change (src/) unless paths say otherwise: only those deploy."""
        return super().advance(name, n, paths or ["src/f.ts"])

    def go(self, **kw):
        kw.setdefault("env", self.env)
        kw.setdefault("hub_deploy", True)
        return super().go(**kw)

    def wr(self):
        """The deploy's commands, as short names, in order."""
        out = []
        for a in self.run.cmds():
            if a[:2] == ["npx", "wrangler"]:
                out.append(" ".join(a[2:4]) if a[2] == "d1" else a[2])
            elif a[0] == "curl":
                out.append("health")
            elif a[:2] == ["npm", "ci"]:
                out.append("npm ci")
        return out

    def steps(self):
        return {s["name"]: s for s in self.result()["steps"]}


class DeployTest(DeployCase):
    def test_off_by_default_nothing_runs(self):
        self.advance("ops-hub")
        self.go(hub_deploy=False)
        self.assertEqual(self.wr(), [])
        self.assertEqual(settings.DEFAULTS["hub_deploy"], False)

    def test_on_runs_login_check_backup_migrate_deploy_health_in_order(self):
        self.advance("ops-hub")
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual(self.wr(), ["whoami", "d1 export", "d1 migrations", "deploy", "health"])
        export = next(a for a in self.run.cmds() if a[:4] == ["npx", "wrangler", "d1", "export"])
        self.assertEqual(export[4:7], ["ops-hub", "--remote", "--output"])
        backup = export[7]
        d = os.path.join(self.home, ".local", "state", "ops")
        self.assertEqual(os.path.dirname(backup), d)
        self.assertRegex(os.path.basename(backup), r"^ops-hub-\d{8}T\d{6}Z\.sql$")
        self.assertEqual(stat.S_IMODE(os.stat(d).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(backup).st_mode), 0o600)
        self.assertIn(["npx", "wrangler", "d1", "migrations", "apply", "ops-hub", "--remote"], self.run.cmds())
        self.assertIn(URL + "/health", next(a for a in self.run.cmds() if a[0] == "curl"))
        for a, cwd in self.run.log:
            if a[0] == "npx":
                self.assertEqual(cwd, self.hubrepo)
        self.assertEqual(self.steps()["hub health"]["result"], "ok")
        self.assertEqual(self.result()["status"], "ok")

    def test_not_moved_does_not_deploy_unless_forced(self):
        self.go()
        self.assertEqual(self.wr(), [])
        self.go(force=True)
        self.assertIn("deploy", self.wr())

    def test_docs_and_tests_only_hub_change_deploys_nothing(self):
        self.advance("ops-hub", paths=["README.md", "tests/a.test.ts"])
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual(self.wr(), [])
        self.assertIn("docs/tests only", self.result()["summary"])

    def test_a_src_change_runs_backup_migrations_deploy_and_health(self):
        self.advance("ops-hub", paths=["src/index.ts"])
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual(self.wr(), ["whoami", "d1 export", "d1 migrations", "deploy", "health"])

    def test_a_file_moved_from_src_to_tests_still_deploys(self):
        self.advance("ops-hub", paths=["src/x.ts"])
        self.go()
        scratch = os.path.join(self.tmp.name, "scratch-ops-hub")
        os.makedirs(os.path.join(scratch, "tests"))
        git(scratch, "mv", "src/x.ts", "tests/x.ts")
        git(scratch, "commit", "-qm", "move")
        git(scratch, "push", "-q", "origin", "main")
        self.run.log.clear()
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertIn("deploy", self.wr())

    def test_a_scripts_only_change_deploys_nothing(self):
        self.advance("ops-hub", paths=["scripts/x.sh"])
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual(self.wr(), [])
        self.assertEqual(self.steps()["hub deploy"]["result"], "skipped")

    def test_a_change_to_a_package_the_worker_bundles_deploys(self):
        self.advance("ops-hub", paths=["packages/client/src/sign.ts"])
        self.go()
        self.assertNotEqual(self.wr(), [])
        self.assertNotEqual(self.steps()["hub deploy"]["result"], "skipped")

    def test_a_worker_file_with_a_non_ascii_name_deploys(self):
        self.advance("ops-hub", paths=["src/\u00e9.ts"])
        self.go()
        self.assertNotEqual(self.steps()["hub deploy"]["result"], "skipped")

    def test_a_failed_worker_deploy_is_retried_by_the_next_merge_whatever_it_changes(self):
        for later in (["scripts/x.sh"], ["README.md"]):
            with self.subTest(later):
                self.run.rc[("npx", "wrangler", "deploy")] = 1
                self.advance("ops-hub", paths=["src/a.ts"])
                self.assertEqual(self.go(), 1)
                del self.run.rc[("npx", "wrangler", "deploy")]
                self.advance("ops-hub", paths=later)
                self.assertEqual(self.go(), 0, self.out.getvalue())
                self.assertEqual(self.steps()["hub deploy"]["result"], "ok")
                self.advance("ops-hub", paths=["scripts/x.sh"])
                self.go()
                self.assertEqual(self.steps()["hub deploy"]["result"], "skipped")

    def test_a_worker_change_pulled_by_hand_is_deployed_by_the_next_merge(self):
        self.go()
        self.advance("ops-hub", paths=["src/a.ts"])
        git(self.hubrepo, "pull", "-q", "--ff-only")
        self.go()
        self.advance("ops-hub", paths=["scripts/x.sh"])
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertIn("deploy", self.wr())

    def test_a_pass_that_dies_after_the_pull_leaves_the_deploy_due_at_the_next_merge(self):
        self.advance("ops-hub", paths=["src/a.ts"])
        with mock.patch.object(updater.Updater, "deploy_hub", side_effect=RuntimeError("killed")):
            try:
                self.go()
            except RuntimeError:
                pass
        self.assertEqual(self.wr(), [])
        self.advance("ops-hub", paths=["README.md"])
        self.go()
        self.assertIn("deploy", self.wr())

    def test_a_docs_only_move_after_a_scripts_only_one_is_still_reported_as_docs_only(self):
        self.advance("ops-hub", paths=["scripts/x.sh"])
        self.go()
        self.advance("ops-hub", paths=["README.md"])
        self.go()
        self.assertEqual(self.wr(), [])
        self.assertIn("docs/tests only: ops-hub", self.result()["summary"])

    def test_a_failed_first_deploy_by_force_is_due_at_the_next_merge(self):
        self.run.rc[("npx", "wrangler", "deploy")] = 1
        self.assertEqual(self.go(force=True), 1)
        del self.run.rc[("npx", "wrangler", "deploy")]
        self.advance("ops-hub", paths=["README.md"])
        self.go()
        self.assertEqual(self.steps()["hub deploy"]["result"], "ok")

    def test_npm_ci_only_when_node_modules_is_missing(self):
        os.rmdir(os.path.join(self.hubrepo, "node_modules"))
        self.advance("ops-hub")
        self.go()
        self.assertEqual(self.wr()[0], "npm ci")

    def test_wrangler_not_logged_in_runs_nothing_else(self):
        self.run.rc[("npx", "wrangler", "whoami")] = 1
        self.advance("ops-hub")
        self.assertEqual(self.go(), 1)
        self.assertEqual(self.wr(), ["whoami"])
        s = [x for x in self.result()["steps"] if x["result"] == "failed"]
        self.assertEqual(len(s), 1)
        self.assertIn("cd %s && npx wrangler login" % self.hubrepo, s[0]["detail"])
        self.assertEqual(self.result()["status"], "failed")
        self.assertIn("npx wrangler login", self.hub.board[0]["prompt"])

    def test_failed_backup_means_no_migrate_and_no_deploy(self):
        self.run.rc[("npx", "wrangler", "d1", "export")] = 1
        self.advance("ops-hub")
        self.assertEqual(self.go(), 1)
        self.assertEqual(self.wr(), ["whoami", "d1 export"])
        self.assertEqual(self.steps()["hub backup"]["result"], "failed")

    def test_failed_migration_names_the_backup_and_time_travel(self):
        self.run.rc[("npx", "wrangler", "d1", "migrations")] = 1
        self.advance("ops-hub")
        self.go()
        self.assertEqual(self.wr(), ["whoami", "d1 export", "d1 migrations"])
        d = self.steps()["hub migrations"]["detail"]
        self.assertIn("wrangler d1 time-travel restore ops-hub", d)
        self.assertIn(os.path.join(self.home, ".local", "state", "ops", "ops-hub-"), d)

    def test_failed_health_check_gives_a_failed_step_and_no_d1_rollback(self):
        self.run.health = '{"ok":false}'
        self.advance("ops-hub")
        self.assertEqual(self.go(), 1)
        self.assertEqual(self.steps()["hub health"]["result"], "failed")
        self.assertGreaterEqual(self.wr().count("health"), 2)  # a few tries
        self.assertFalse([a for a in self.run.cmds() if "time-travel" in a or "rollback" in a])
        self.assertTrue(any("hub health" in line for line in self.hub.board[0]["prompt"].splitlines()))

    def test_work_lane_never_deploys(self):
        self.advance("ops-hub")
        self.go(lane="work")
        self.assertEqual(self.wr(), [])

    def test_a_skipped_or_failed_hub_pull_does_not_deploy(self):
        self.advance("ops-hub")
        with open(os.path.join(self.hubrepo, "README"), "a") as f:
            f.write("edit\n")
        self.go(force=True)
        self.assertEqual(self.wr(), [])

    def test_the_hub_checkout_is_found_by_its_origin_not_its_name(self):
        other = self.make_repo("hubby", os.path.join(self.code, "hubby"))
        self.slug(other, HUB)
        self.slug(self.hubrepo, "me/not-the-hub")
        self.advance("hubby")
        self.go()
        for a, cwd in self.run.log:
            if a[0] == "npx":
                self.assertEqual(cwd, other)
        self.assertIn("deploy", self.wr())

    def test_hub_url_from_the_ops_hub_cli_config(self):
        cfg = os.path.join(self.home, ".config", "ops-hub")
        os.makedirs(cfg, exist_ok=True)
        with open(os.path.join(cfg, "config.json"), "w") as f:
            json.dump({"url": "https://cfg.example.com"}, f)
        env = dict(self.env)
        del env["OPS_HUB_URL"]
        self.advance("ops-hub")
        self.go(env=env)
        self.assertIn("https://cfg.example.com/health", next(a for a in self.run.cmds() if a[0] == "curl"))

    def test_dry_run_prints_the_plan_and_runs_nothing(self):
        self.advance("ops-hub")
        self.go(dry=True)
        self.assertEqual(self.wr(), [])
        out = self.out.getvalue()
        for w in ("d1 export", "d1 migrations apply", "wrangler deploy", "/health"):
            self.assertIn(w, out)


class RetryTest(DeployCase):
    def fail_deploy(self):
        self.run.rc[("npx", "wrangler", "deploy")] = 1
        self.advance("ops-hub")
        self.assertEqual(self.go(), 1, self.out.getvalue())
        del self.run.rc[("npx", "wrangler", "deploy")]
        self.run.log.clear()

    def stamped(self):
        with open(updater.installed_file(self.sd)) as f:
            return json.load(f).get("hub")

    def causes(self):
        with open(updater.causes_file(self.sd)) as f:
            return json.load(f)

    def dirty(self, repo):
        path = os.path.join(repo, "local-edit")
        with open(path, "w") as f:
            f.write("mine\n")
        return path

    def test_f9baf71c_a_failed_deploy_is_retried_when_nothing_moved(self):
        self.dirty(self.repos["tool"])
        self.fail_deploy()
        self.go()
        self.assertEqual(self.result()["status"], "partial")
        self.assertEqual(self.wr(), ["whoami", "d1 export", "d1 migrations", "deploy", "health"])
        self.assertEqual(self.stamped(), git(self.hubrepo, "rev-parse", "HEAD"))
        self.assertEqual([jid for jid, _ in self.hub.cancelled], ["b1"])
        self.run.log.clear()
        self.go()
        self.assertEqual(self.wr(), [])

    def test_f9baf71c_a_pass_that_skips_the_hub_steps_keeps_the_job(self):
        self.fail_deploy()
        self.dirty(self.hubrepo)
        self.go()
        self.assertEqual(self.result()["status"], "partial")
        self.assertEqual(self.wr(), [])
        self.assertEqual(self.hub.cancelled, [])
        self.assertIn("step:hub deploy", self.causes())

    def test_f9baf71c_a_step_that_no_longer_needs_to_run_is_cancelled_by_the_deploy(self):
        os.rmdir(os.path.join(self.hubrepo, "node_modules"))
        self.run.rc[("npm", "ci")] = 1
        self.advance("ops-hub")
        self.assertEqual(self.go(), 1, self.out.getvalue())
        self.assertIn("step:hub npm ci", self.causes())
        os.makedirs(os.path.join(self.hubrepo, "node_modules"))
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual([jid for jid, _ in self.hub.cancelled], ["b1"])

    def test_f9baf71c_a_failed_health_check_is_checked_again_without_a_deploy(self):
        self.run.health = '{"ok":false}'
        self.advance("ops-hub")
        self.assertEqual(self.go(), 1, self.out.getvalue())
        self.run.log.clear()
        self.assertEqual(self.go(), 1, self.out.getvalue())
        self.assertEqual(set(self.wr()), {"health"})
        self.assertEqual(self.hub.cancelled, [])
        self.run.health = '{"ok":true}'
        self.run.log.clear()
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual(self.wr(), ["health"])
        self.assertEqual([jid for jid, _ in self.hub.cancelled], ["b1"])
        self.run.log.clear()
        self.go()
        self.assertEqual(self.wr(), [])


class SettingTest(unittest.TestCase):
    def test_hub_deploy_is_a_validated_bool(self):
        from tests.fakes import tmpdir
        with tmpdir() as t:
            env = {"OPSCTL_SETTINGS": os.path.join(t, "s.json")}
            self.assertIs(settings.load(env)["hub_deploy"], False)
            self.assertIs(settings.save(env, hub_deploy=True)["hub_deploy"], True)
            with open(env["OPSCTL_SETTINGS"], "w") as f:
                json.dump({"hub_deploy": "yes"}, f)
            with self.assertRaises(settings.SettingsError):
                settings.load(env)


if __name__ == "__main__":
    unittest.main()
