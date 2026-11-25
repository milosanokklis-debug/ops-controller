import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class StatusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "state")
        os.makedirs(self.state)
        bindir = os.path.join(self.tmp.name, "bin")
        os.makedirs(bindir)
        self.marker = os.path.join(self.tmp.name, "hub-ran")
        fake = os.path.join(bindir, "ops-hub")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\ntouch %s\nexit 1\n" % self.marker)
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
        self.env = dict(os.environ, OPSCTL_STATE_DIR=self.state, PATH=bindir + os.pathsep + "/usr/bin:/bin",
                        OPS_HUB_URL="http://127.0.0.1:9")

    def tearDown(self):
        self.tmp.cleanup()

    def status(self):
        return subprocess.run([sys.executable, "-m", "opsctl", "status"], cwd=ROOT, env=self.env,
                              capture_output=True, text=True, timeout=30)

    def test_AC_5_1_status_shows_job_and_heartbeat_without_hub(self):
        with open(os.path.join(self.state, "state.json"), "w") as f:
            json.dump({"run": {"job": {"id": "j-42", "title": "Add a README line", "repo": "me/app",
                                       "path": "projects/app"},
                               "phase": "waiting on parts", "session_id": "s1",
                               "part_state": {"p1": ["executing", None, None]}},
                       "last_heartbeat_at": "2026-11-25T05:00:00Z", "last_heartbeat_ok": True}, f)
        os.makedirs(os.path.join(self.state, "outbox"))
        for i in (1, 2):
            with open(os.path.join(self.state, "outbox", "%d.json" % i), "w") as f:
                json.dump({"method": "POST", "path": "/queue/j-42/report", "body": {"note": "x"}}, f)
        p = self.status()
        self.assertEqual(p.returncode, 0, p.stderr)
        for want in ("j-42", "Add a README line", "me/app", "projects/app", "waiting on parts",
                     "2026-11-25T05:00:00Z", "outbox: 2", "p1"):
            self.assertIn(want, p.stdout)
        self.assertFalse(os.path.exists(self.marker), "status called the hub CLI")

    def test_AC_5_2_no_state_is_idle(self):
        p = self.status()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("idle", p.stdout)
        self.assertFalse(os.path.exists(self.marker))


if __name__ == "__main__":
    unittest.main()
