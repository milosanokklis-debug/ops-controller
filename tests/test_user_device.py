"""user-setup step 1: the device is <user>@<host>, and two users on one host never take each other's sessions."""
import os
import re
import socket
import subprocess
import sys
import unittest
from unittest import mock

from opsctl import config, device, listener
from tests.fakes import FakeLauncher, tmpdir

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SID = "11111111-1111-4111-8111-000000000001"


def host():
    return re.sub(r"[^a-z0-9-]+", "-", socket.gethostname().split(".")[0].lower()).strip("-")


class DeviceNameTest(unittest.TestCase):
    def test_AC_1_1_user_at_host(self):
        with mock.patch("socket.gethostname", return_value="PC1.lan"):
            self.assertEqual(device.device_name({"USER": "alice"}), "alice@pc1")
            self.assertEqual(device.device_name({"USER": "Bob Smith!"}), "bob-smith@pc1")
            self.assertEqual(device.device_name({"USER": "a.b_c-d"}), "a.b_c-d@pc1")

    def test_AC_1_1_no_user_env_uses_login_name(self):
        import pwd
        want = re.sub(r"[^a-z0-9._-]+", "-", pwd.getpwuid(os.getuid()).pw_name.lower()).strip("-")
        with mock.patch("socket.gethostname", return_value="pc1"):
            self.assertEqual(device.device_name({}), "%s@pc1" % want)


class ResumableTest(unittest.TestCase):
    def make(self, t, name):
        L = listener.Listener(hub=None, launcher=FakeLauncher(), state_dir=os.path.join(t, name), lane="personal",
                              env={}, prepare=None, session_exists=lambda cwd, sid: True, device=name)
        return L

    def test_AC_1_2_only_the_starting_user_resumes(self):
        job = {"progress": [{"text": "builder started on alice@pc1 (session %s)" % SID}]}
        with tmpdir() as t:
            self.assertTrue(self.make(t, "alice@pc1")._resumable(job, "builder", SID))
            for other in ("a@pc1", "bob@pc1", "lice@pc1", "alice@pc"):
                self.assertFalse(self.make(t, other)._resumable(job, "builder", SID), other)


class StateDirTest(unittest.TestCase):
    def test_AC_1_3_state_dir_uses_env_home(self):
        with tmpdir() as t:
            self.assertEqual(config.state_dir({"HOME": t}), os.path.join(t, ".local", "state", "opsctl"))
            self.assertTrue(os.path.isdir(os.path.join(t, ".local", "state", "opsctl")))


class InitNameTest(unittest.TestCase):
    def test_AC_1_4_init_prints_user_at_host(self):
        with tmpdir() as t:
            fake = os.path.join(t, "ops-hub")
            with open(fake, "w") as f:
                f.write('#!/bin/sh\necho "public key: PUBKEY"\n')
            os.chmod(fake, 0o755)
            env = dict(os.environ, HOME=t, USER="alice", OPS_HUB_CLI=fake, OPSCTL_STATE_DIR=os.path.join(t, "st"))
            p = subprocess.run([sys.executable, "-m", "opsctl", "init"], cwd=ROOT, env=env, capture_output=True,
                               text=True, timeout=30)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("device name: alice@%s\n" % host(), p.stdout)


if __name__ == "__main__":
    unittest.main()
