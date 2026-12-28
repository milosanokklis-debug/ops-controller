"""`opsctl job fast-fix`: a small DevOps fix in an AI-managed project, pushed from devops/<topic> as a ready PR with a
record on the hub. What is too big or touches a forbidden path pushes nothing and becomes one normal job."""
import io
import os
from unittest import mock

from opsctl import fastfix
from opsctl.hub import HubError
from tests.fakes import git
from tests.test_devops_fix import URL, Case, commit, out


class FastCase(Case):
    def setUp(self):
        super().setUp()
        self.pid = self.w.create_project("personal", "App", ["me/app"], state="active")
        self.w.projects[self.pid]["mode"] = "managed"
        self.w.jobs[self.jid].update(project_id=self.pid, project_role="change")

    def fast(self, op, *argv, role="devops"):
        o = io.StringIO()
        env = dict(os.environ, OPSCTL_ROLE=role, OPSCTL_JOB_ID=self.jid, OPSCTL_SETTINGS=self.settings)
        rc = self.jobcli.main(["fast-fix", op, *argv], env=env, hub=self.hub, out=o, gh=self.gh)
        return rc, o.getvalue()

    def open(self, co=None, role="devops", reason="CI is red on every branch"):
        return self.fast("open", "--dir", co or self.co, "--title", "Fix CI", "--reason", reason, role=role)

    def normal_jobs(self):
        return [j for j in self.w.jobs.values() if (j.get("idempotency_key") or "").startswith("pm:fast-fix-")]

    def nothing_pushed(self, rc, text):
        self.refused(rc, text)
        self.assertEqual(self.w.fast_fixes, {})

    def becomes_a_job(self, *names):
        """Refused, nothing pushed, and one normal job that names the files, also when it is run again."""
        for _ in range(2):
            rc, text = self.open()
            self.nothing_pushed(rc, text)
            [job] = self.normal_jobs()
            self.assertIn(job["id"], text)
        self.assertEqual(job["idempotency_key"], "pm:fast-fix-%s-fix-ci" % self.jid[:8])
        self.assertEqual(job["repo"], "me/app")
        self.assertIn("CI is red on every branch", job["prompt"])
        for n in names:
            self.assertIn(n, job["prompt"])
        return text


class OpenTest(FastCase):
    def test_a_small_fix_is_pushed_as_a_ready_pr_with_a_record(self):
        tip = self.on_branch("devops/fix-ci", {"src/author.ts": "x\n"})
        rc, text = self.open()
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.remote_tip("devops/fix-ci"), tip)
        [create] = [c for c in self.gh_calls if c[:2] == ["pr", "create"]]
        self.assertNotIn("--draft", create)
        body = create[create.index("--body") + 1]
        self.assertIn("CI is red on every branch", body)
        self.assertIn(self.jid, body)
        self.assertEqual([c for c in self.gh_calls if c[:2] == ["pr", "merge"]], [])
        [f] = self.w.fast_fixes.values()
        self.assertEqual((f["fast_pr"], f["fast_sha"], f["repo"], f["job_id"], f["reason"], f["starter"], f["state"]),
                         (URL, tip, "me/app", self.jid, "CI is red on every branch", "devops", "open"))
        self.assertIn(f["id"], text)
        self.assertIn(URL, self.w.progress[-1]["text"])

    def test_the_local_checks_are_not_run(self):
        commit(self.co, "red checks", {"scripts/verify.sh": "exit 1\n"})
        git(self.co, "push", "-q", "origin", "HEAD:main")
        self.on_branch("devops/fix-ci")
        rc, text = self.open()
        self.assertEqual(rc, 0, text)

    def test_a_flag_the_pm_set_makes_the_pm_the_starter(self):
        self.hub.set_flag(self.jid, "devops", "PM: unblock CI")
        self.on_branch("devops/fix-ci")
        self.open()
        self.assertEqual([f["starter"] for f in self.w.fast_fixes.values()], ["pm"])

    def test_run_again_on_the_same_branch_moves_the_record_to_the_new_head(self):
        self.on_branch("devops/fix-ci")
        self.open()
        gh = self.gh
        self.gh = lambda argv: (0, URL + "\n") if argv[:2] == ["pr", "list"] else gh(argv)
        commit(self.co, "repair", {"src/fix.txt": "better\n"})
        rc, text = self.open()
        self.assertEqual(rc, 0, text)
        [f] = self.w.fast_fixes.values()
        self.assertEqual(f["fast_sha"], out(self.co, "rev-parse", "HEAD"))
        self.assertEqual(len([c for c in self.gh_calls if c[:2] == ["pr", "create"]]), 1)

    def test_never_force_pushes(self):
        self.on_branch("devops/fix-ci")
        other = self.checkout("me/app")
        theirs = self.on_branch("devops/fix-ci", {"src/other.txt": "x\n"}, co=other)
        git(other, "push", "-q", "origin", "devops/fix-ci")
        rc, text = self.open()
        self.assertEqual(rc, 1, text)
        self.assertEqual(self.remote_tip("devops/fix-ci"), theirs)
        self.assertEqual(self.w.fast_fixes, {})

    def test_exactly_the_limits_pass(self):
        self.on_branch("devops/fix-ci", {"src/%d.txt" % i: "x\n" * 10 for i in range(fastfix.MAX_FILES)})
        rc, text = self.open()
        self.assertEqual(rc, 0, text)


class ForbiddenTest(FastCase):
    def forbidden(self, name):
        self.on_branch("devops/fix-ci", {name: "x\n", "src/ok.ts": "x\n"})
        self.assertIn(name, self.becomes_a_job(name))

    def test_a_migration(self):
        self.forbidden("migrations/0001_a.ts")

    def test_a_secret(self):
        self.forbidden("config/credentials.json")

    def test_sign_in(self):
        self.forbidden("src/userSession.ts")

    def test_ci(self):
        self.forbidden(".github/workflows/ci.yml")

    def test_51_lines(self):
        self.on_branch("devops/fix-ci", {"src/a.txt": "x\n" * 51})
        self.assertIn("51 changed lines", self.becomes_a_job("51 changed lines"))

    def test_6_files(self):
        self.on_branch("devops/fix-ci", {"src/%d.txt" % i: "x\n" for i in range(6)})
        self.assertIn("6 files", self.becomes_a_job("6 files", "src/5.txt"))

    def test_a_binary_file(self):
        self.on_branch("devops/fix-ci", {"src/a.bin": "\0\1\n"})
        self.assertIn("src/a.bin", self.becomes_a_job("src/a.bin"))

    def test_a_symlink(self):
        git(self.co, "checkout", "-q", "-b", "devops/fix-ci")
        os.symlink("/etc/hosts", os.path.join(self.co, "link"))
        git(self.co, "add", "link")
        commit(self.co, "link")
        self.assertIn("link", self.becomes_a_job("link"))

    def test_a_forbidden_file_hidden_in_an_earlier_commit(self):
        self.on_branch("devops/fix-ci", {"src/login.ts": "x\n"})
        git(self.co, "rm", "-q", "src/login.ts")
        commit(self.co, "gone", {"src/ok.ts": "x\n"})
        self.assertIn("src/login.ts", self.becomes_a_job("src/login.ts"))

    def test_a_forbidden_file_renamed_away(self):
        commit(self.co, "auth", {"src/auth.ts": "x\n"})
        git(self.co, "push", "-q", "origin", "HEAD:main")
        git(self.co, "checkout", "-q", "-b", "devops/fix-ci")
        git(self.co, "mv", "src/auth.ts", "src/plain.ts")
        commit(self.co, "rename")
        self.assertIn("src/auth.ts", self.becomes_a_job("src/auth.ts"))

    def test_the_hubs_daily_cap_is_told_and_logged(self):
        def full(*a, **k):
            raise HubError("manager_limit", 429, {"error": "manager_limit"})
        self.hub.create_project_job = full
        self.on_branch("devops/fix-ci", {"a.sql": "x\n"})
        rc, text = self.open()
        self.nothing_pushed(rc, text)
        self.assertIn("manager_limit", text)
        self.assertIn("manager_limit", self.w.progress[-1]["text"])


class PathTest(FastCase):
    def test_whole_words_only(self):
        for path, kind in (
                ("db/migrate/1.rb", "migration"), ("api/alembic/env.py", "migration"), ("prisma/schema.prisma", "migration"),
                ("db/x.SQL", "migration"), ("app/db-migrations/a.py", "migration"),
                (".env.local", "secret"), ("a/key.pem", "secret"), ("src/tokens.ts", "secret"), ("src/apiToken.ts", "secret"),
                (".gitleaks.toml", "secret"), (".claude/settings.json", "secret"),
                ("src/auth/a.ts", "sign-in"), ("src/OAuth2Client.ts", "sign-in"), ("src/JWTVerifier.ts", "sign-in"),
                ("src/signIn.ts", "sign-in"), ("src/sign-up.ts", "sign-in"), ("lib/user_permissions.py", "sign-in"),
                ("LOGIN.md", "sign-in"), ("src/PasskeyForm.tsx", "sign-in"),
                (".github/dependabot.yml", "CI"), ("scripts/verify.sh", "CI"), (".gitlab-ci.yml", "CI"),
                (".circleci/config.yml", "CI"), (".githooks/pre-push", "CI"), (".husky/pre-commit", "CI")):
            self.assertEqual(fastfix.forbidden(path), kind, path)
        for path in ("src/author.ts", "src/authority.py", "docs/migrations.md", "src/assessions.ts", "src/tokenizer.py",
                     "src/blog/index.ts", "src/github.ts", "scripts/verify_links.sh"):
            self.assertIsNone(fastfix.forbidden(path), path)


class RefuseTest(FastCase):
    def test_a_checkout_on_main(self):
        commit(self.co, "fix", {"src/fix.txt": "x\n"})
        tip = out(self.origin, "rev-parse", "main")
        rc, text = self.open()
        self.nothing_pushed(rc, text)
        self.assertEqual(out(self.origin, "rev-parse", "main"), tip)
        self.assertEqual(self.normal_jobs(), [])

    def test_a_classic_project_and_a_job_without_one(self):
        self.on_branch("devops/fix-ci")
        self.w.projects[self.pid]["mode"] = "classic"
        self.nothing_pushed(*self.open())
        self.w.jobs[self.jid]["project_id"] = None
        self.nothing_pushed(*self.open())
        self.assertEqual(self.normal_jobs(), [])

    def test_a_repo_outside_the_project(self):
        self.on_branch("devops/fix-ci")
        self.w.projects[self.pid]["repos"] = ["me/other"]
        self.w.jobs[self.jid]["repo"] = "me/other"
        self.nothing_pushed(*self.open())

    def test_only_devops(self):
        self.on_branch("devops/fix-ci")
        self.nothing_pushed(*self.open(role="builder"))

    def test_a_hub_without_the_routes(self):
        self.on_branch("devops/fix-ci")
        self.w.fast_fix_routes = False
        rc, text = self.open()
        self.assertEqual(rc, 1, text)
        self.assertIn("hub too old", text)
        self.assertEqual(self.remote_tip("devops/fix-ci"), "")
        self.assertEqual(self.gh_calls, [])

    def test_4373de1a_the_installed_controller(self):
        home = os.path.join(self.tmp.name, "home")
        units = os.path.join(home, ".config", "systemd", "user")
        os.makedirs(units)
        with open(os.path.join(units, "opsctl-listen.service"), "w") as f:
            f.write("[Service]\nExecStart=%s/bin/opsctl listen\n" % self.co)
        self.on_branch("devops/fix-ci")
        with mock.patch.dict(os.environ, {"HOME": home, "XDG_CONFIG_HOME": os.path.join(home, ".config")}):
            rc, text = self.open()
        self.nothing_pushed(rc, text)
        self.assertIn("installed", text)


class FixPrTest(FastCase):
    def test_fix_pr_on_a_repo_of_a_managed_project_names_fast_fix(self):
        self.on_branch("devops/fix-ci")
        rc, text = self.fix_pr()
        self.nothing_pushed(rc, text)
        self.assertIn("fast-fix open", text)

    def test_fix_pr_stays_for_another_repo_a_classic_project_and_an_older_hub(self):
        def elsewhere():
            self.w.projects[self.pid]["repos"] = ["me/other"]
            self.w.jobs[self.jid]["repo"] = "me/other"

        def classic():
            self.w.projects[self.pid].update(repos=["me/app"], mode="classic")

        def old_hub():
            self.w.projects[self.pid]["mode"] = "managed"
            self.w.fast_fix_routes = False
        self.on_branch("devops/fix-ci")
        for change in (elsewhere, classic, old_hub):
            change()
            rc, text = self.fix_pr()
            self.assertEqual(rc, 0, "%s: %s" % (change.__name__, text))
