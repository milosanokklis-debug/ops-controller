import os
import subprocess
import sys
import unittest

from tests.fakes import FakeHubCli, make_kit, tmpdir

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class DryRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.kit, _ = make_kit(self.tmp.name)
        self.fake = FakeHubCli(self.tmp.name)
        self.env = dict(self.fake.env, OPSCTL_KIT=self.kit, OPSCTL_STATE_DIR=os.path.join(self.tmp.name, "st"))

    def tearDown(self):
        self.tmp.cleanup()

    def dry(self):
        return subprocess.run([sys.executable, "-m", "opsctl", "run", "--dry-run"], cwd=ROOT, env=self.env,
                              capture_output=True, text=True, timeout=60)

    def test_AC_7_1_shows_oldest_claimable_job_and_only_gets(self):
        self.fake.respond("GET", "/jobs", [200, [
            {"id": "run1", "repo": "me/app", "path": "", "state": "running", "title": "busy one"},
            {"id": "old", "repo": "me/app", "path": "", "state": "ready", "title": "blocked by run1"},
            {"id": "next", "repo": "me/app", "path": "projects/app", "state": "ready", "title": "Add a line"},
            {"id": "later", "repo": "me/app", "path": "x", "state": "ready", "title": "later"},
            {"id": "rev", "repo": "me/app", "path": "y", "state": "review", "title": "in review"},
        ]])
        p = self.dry()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("next", p.stdout)
        self.assertIn("Add a line", p.stdout)
        self.assertIn(os.path.join(self.kit, "projects", "app"), p.stdout)
        self.assertNotIn("later", p.stdout)
        methods = {c[1] for c in self.fake.calls()}
        self.assertEqual(methods, {"GET"})

    def test_AC_7_2_nothing_to_claim(self):
        self.fake.respond("GET", "/jobs", [200, [{"id": "d", "repo": "me/app", "path": "", "state": "done"}]])
        p = self.dry()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("nothing to claim", p.stdout)
        self.assertEqual({c[1] for c in self.fake.calls()}, {"GET"})


if __name__ == "__main__":
    unittest.main()
