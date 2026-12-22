import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class HelpTest(unittest.TestCase):
    def test_help_lists_subcommands(self):
        p = subprocess.run([sys.executable, "-m", "opsctl", "--help"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        for cmd in ("listen", "status", "init", "update"):
            self.assertIn(cmd, p.stdout)
        usage = " ".join(p.stdout.split("\n\n")[0].split())
        for cmd in ("docs", "project", "console", "connections", "browser"):
            self.assertIn("," + cmd + ",", usage.replace(" ", ""))


class UpdateCliTest(unittest.TestCase):
    def test_update_dry_run_lists_its_steps(self):
        with tempfile.TemporaryDirectory() as t:
            from tests import fake_tools
            bindir = fake_tools.make_bin(os.path.join(t, "bin"))
            os.remove(os.path.join(bindir, "git"))  # real git: the dry run only reads
            home, sd = os.path.join(t, "home"), os.path.join(t, "state")
            os.makedirs(os.path.join(home, "code"))
            settings = os.path.join(t, "settings.json")
            with open(settings, "w") as f:
                json.dump({"lane": "personal"}, f)
            env = dict(os.environ, HOME=home, OPSCTL_SETTINGS=settings, OPSCTL_STATE_DIR=sd,
                       OPS_HUB_CLI=os.path.join(bindir, "ops-hub"), FAKE_LOG=os.path.join(t, "calls.jsonl"),
                       PATH=bindir + os.pathsep + os.environ.get("PATH", ""), OPSCTL_WORK_ROOT=os.path.join(home, "code"))
            p = subprocess.run([sys.executable, "-m", "opsctl", "update", "--dry-run"], cwd=ROOT, env=env,
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            for want in ("ops-controller", "setup --lane personal --no-pull", "would check", "would roll back",
                         "/d/v1/updates", "nothing changed"):
                self.assertIn(want, p.stdout)
            self.assertEqual(os.listdir(sd) if os.path.isdir(sd) else [], [])
            self.assertEqual(fake_tools.changing(fake_tools.calls(env["FAKE_LOG"])), [])

    def test_update_takes_merge_job_and_repo(self):
        from opsctl import cli
        a = cli.parser().parse_args(["update", "--merge-job", "j1", "--repo", "me/app", "--repo", "me/lib",
                                     "--trigger", "merge"])
        self.assertEqual((a.merge_job, a.repo, a.trigger), ("j1", ["me/app", "me/lib"], "merge"))



class SweepCliTest(unittest.TestCase):
    def test_sweep_dry_run_posts_a_dry_run_report(self):
        from tests.fakes import FakeHubCli
        from tests.test_accounts import FakeGh
        with tempfile.TemporaryDirectory() as t:
            hub, gh = FakeHubCli(t), FakeGh(t, {})
            hub.respond("GET", "/jobs?open=1", [200, []])
            hub.respond("GET", "/jobs", [200, []])
            home, sd = os.path.join(t, "home"), os.path.join(t, "state")
            q = os.path.join(sd, "qualify", "gone")
            os.makedirs(q)
            os.utime(q, (1, 1))
            env = dict(hub.env, HOME=home, OPSCTL_STATE_DIR=sd, OPSCTL_WORK_ROOT=os.path.join(home, "code"),
                       OPS_HUB_CLI=hub.path, FAKE_GH_DIR=gh.dir,
                       PATH=os.pathsep.join([hub.bin, gh.env["PATH"]]))
            env.pop("OPSCTL_INSTANCE", None)
            env.pop("OPSCTL_SETTINGS", None)
            p = subprocess.run([sys.executable, "-m", "opsctl", "sweep", "--dry-run"], cwd=ROOT, env=env,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("would remove qualify " + q, p.stdout)
            self.assertTrue(os.path.isdir(q))
            posts = [c for c in hub.calls() if c[1:3] == ["POST", "/admin/sweeps"]]
            self.assertEqual(len(posts), 1)
            body = json.loads(posts[0][3])
            self.assertEqual((body["dry_run"], body["freed_count"]), (True, 0))


if __name__ == "__main__":
    unittest.main()
