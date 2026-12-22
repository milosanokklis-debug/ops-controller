"""scripts/verify.sh: at most OPS_VERIFY_SLOTS full runs at once per user, with a bounded wait."""
import fcntl
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

VERIFY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "verify.sh")
WAITING = "verify: waiting for a free slot"


class VerifySlotsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(tmp.name, "repo")
        self.ran = os.path.join(tmp.name, "ran")
        self.slots = os.path.join(tmp.name, "slots")
        os.makedirs(os.path.join(self.repo, "scripts"))
        os.makedirs(os.path.join(self.repo, "tests"))
        os.makedirs(self.slots)
        shutil.copy(VERIFY, os.path.join(self.repo, "scripts", "verify.sh"))
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        self.repo_test("open(%r, 'w').close()" % self.ran)
        self.env = dict(os.environ, OPS_VERIFY_SLOT_DIR=self.slots, OPS_VERIFY_SLOTS="1")
        for name in ("CI", "VERIFY_SLOT_HELD"):
            self.env.pop(name, None)

    def repo_test(self, body):
        with open(os.path.join(self.repo, "tests", "__init__.py"), "w"):
            pass
        with open(os.path.join(self.repo, "tests", "test_x.py"), "w") as f:
            f.write("import os\nimport subprocess\nimport unittest\n\n\nclass T(unittest.TestCase):\n"
                    "    def test_x(self):\n        %s\n" % body)

    def hold_slot(self):
        f = open(os.path.join(self.slots, "1"), "a")
        self.addCleanup(f.close)
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f

    def verify(self, **env):
        return subprocess.run(["bash", "scripts/verify.sh"], cwd=self.repo, env=dict(self.env, **env),
                              capture_output=True, text=True, timeout=60)

    def test_runs_anyway_after_the_bounded_wait(self):
        self.hold_slot()
        p = self.verify(OPS_VERIFY_SLOT_WAIT="1")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(WAITING, p.stdout)
        self.assertIn("verify: no slot free after 1s, running anyway", p.stdout)
        self.assertTrue(os.path.exists(self.ran))

    def test_waits_until_a_slot_is_free(self):
        held = self.hold_slot()
        p = subprocess.Popen(["bash", "scripts/verify.sh"], cwd=self.repo,
                             env=dict(self.env, OPS_VERIFY_SLOT_WAIT="60"), stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.kill)
        self.assertEqual(p.stdout.readline().strip(), WAITING)
        time.sleep(3)
        self.assertFalse(os.path.exists(self.ran))
        held.close()
        self.assertEqual(p.wait(timeout=60), 0)
        self.assertTrue(os.path.exists(self.ran))

    def test_a_run_inside_a_run_needs_no_second_slot(self):
        self.repo_test("os.environ.get('INNER') or subprocess.run(['bash', 'scripts/verify.sh'], check=True, "
                       "env=dict(os.environ, INNER='1'))")
        p = self.verify(OPS_VERIFY_SLOT_WAIT="3")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn(WAITING, p.stdout)

    def test_ci_does_not_wait(self):
        self.hold_slot()
        p = self.verify(CI="1", OPS_VERIFY_SLOT_WAIT="60")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn(WAITING, p.stdout)
        self.assertTrue(os.path.exists(self.ran))

    def test_a_leftover_background_process_keeps_no_slot(self):
        pid = self.ran + ".pid"
        self.repo_test("p = subprocess.Popen(['sleep', '60'], close_fds=False, stdout=subprocess.DEVNULL, "
                       "stderr=subprocess.DEVNULL); open(%r, 'w').write(str(p.pid))" % pid)
        p = self.verify()
        self.assertEqual(p.returncode, 0, p.stderr)
        with open(pid) as f:
            sleeper = int(f.read())
        self.addCleanup(os.kill, sleeper, signal.SIGKILL)
        os.kill(sleeper, 0)
        self.hold_slot()


if __name__ == "__main__":
    unittest.main()
