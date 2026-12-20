import glob
import os
import re
import socket
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUB = "MCowBQYDK2VwAyEAfakefakefakefakefakefakefakefakefakefake="
FAKE = """#!/bin/sh
echo "$@" >> "$FAKE_LOG"
if [ "$1" = keygen ]; then
  if [ -n "$FAKE_KEY_EXISTS" ]; then
    echo "ops-hub: a device key already exists; pass --force to replace it (the old device must then be registered again)" >&2
    exit 1
  fi
  echo "public key: %s"
  echo "private key stored in: $HOME/.config/ops-hub/device-key"
  echo "next: register it with POST /v1/devices {name, lane, public_key}, then: ops-hub set-device <id> --url <hub>"
  exit 0
fi
exit 2
""" % PUB


class InitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        keydir = os.path.join(self.home, ".config", "ops-hub")
        os.makedirs(keydir)
        self.key = os.path.join(keydir, "device-key")
        with open(self.key, "w") as f:
            f.write("SECRET-PRIVATE-KEY-MATERIAL")
        os.chmod(self.key, 0)  # opsctl must never open it; if it tried, it would fail here
        bindir = os.path.join(self.tmp.name, "bin")
        os.makedirs(bindir)
        with open(os.path.join(bindir, "ops-hub"), "w") as f:
            f.write(FAKE)
        os.chmod(os.path.join(bindir, "ops-hub"), 0o755)
        self.log = os.path.join(self.tmp.name, "calls")
        self.env = dict(os.environ, HOME=self.home, PATH=bindir + os.pathsep + "/usr/bin:/bin", FAKE_LOG=self.log, USER="tester",
                        OPSCTL_STATE_DIR=os.path.join(self.tmp.name, "st"))

    def tearDown(self):
        os.chmod(self.key, 0o600)
        self.tmp.cleanup()

    def init(self, **env):
        return subprocess.run([sys.executable, "-m", "opsctl", "init"], cwd=ROOT, env=dict(self.env, **env),
                              capture_output=True, text=True, timeout=30)

    def calls(self):
        with open(self.log) as f:
            return f.read().splitlines()

    def test_AC_9_1_first_run_keygen_and_prints_key_and_name(self):
        p = self.init()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.calls(), ["keygen"])
        self.assertIn(PUB, p.stdout)
        host = re.sub(r"[^a-z0-9-]+", "-", socket.gethostname().split(".")[0].lower()).strip("-")
        self.assertIn("device name: %s@%s" % (self.env["USER"], host), p.stdout)

    def test_AC_9_2_existing_key_not_forced(self):
        p = self.init(FAKE_KEY_EXISTS="1")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.calls(), ["keygen"])
        self.assertNotIn("--force", " ".join(self.calls()))
        self.assertIn("already", (p.stdout + p.stderr).lower())

    def test_AC_9_3_never_reads_key_files(self):
        for env in ({}, {"FAKE_KEY_EXISTS": "1"}):
            p = self.init(**env)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertNotIn("SECRET-PRIVATE-KEY-MATERIAL", p.stdout + p.stderr)
        # weak backstop only: the in-process open tracking below is the real check
        for src in glob.glob(os.path.join(ROOT, "opsctl", "*.py")):
            with open(src) as f:
                text = f.read()
            self.assertNotIn("device-key", text, "%s refers to the key file" % src)


class InitInProcessTest(InitTest):
    def track_opens(self, fn):
        import builtins
        import io
        from unittest import mock
        seen = []
        real_open, real_os_open = builtins.open, os.open

        def o(f, *a, **k):
            seen.append(os.fspath(f) if not isinstance(f, int) else f)
            return real_open(f, *a, **k)

        def oo(f, *a, **k):
            seen.append(os.fspath(f))
            return real_os_open(f, *a, **k)
        with mock.patch("builtins.open", o), mock.patch("os.open", oo), mock.patch.dict(os.environ, self.env, clear=True):
            out = io.StringIO()
            rc = fn(out)
        return rc, out.getvalue(), seen

    def test_AC_9_3_in_process_no_open_under_home(self):
        from opsctl import device
        for extra in ({}, {"FAKE_KEY_EXISTS": "1"}):
            self.env.update(extra)
            rc, out, seen = self.track_opens(lambda o: device.init("ops-hub", dict(self.env), o))
            self.assertEqual(rc, 0, out)
            self.assertFalse([f for f in seen if isinstance(f, str) and f.startswith(self.home)],
                             "opsctl opened files under HOME: %r" % seen)
            self.assertNotIn("private key", out.lower())

    def test_AC_9_1_missing_cli_is_a_clean_error(self):
        from opsctl import device
        import io
        out = io.StringIO()
        rc = device.init(os.path.join(self.tmp.name, "no-such-ops-hub"), dict(self.env), out)
        self.assertEqual(rc, 1)
        self.assertIn("keygen failed", out.getvalue())

    def test_AC_9_2_other_keygen_errors_are_not_success(self):
        from opsctl import device
        import io
        bad = os.path.join(self.tmp.name, "bad-ops-hub")
        with open(bad, "w") as f:
            f.write("#!/bin/sh\necho 'keychain item already exists but is locked' >&2\nexit 1\n")
        os.chmod(bad, 0o755)
        out = io.StringIO()
        self.assertEqual(device.init(bad, dict(self.env), out), 1)


if __name__ == "__main__":
    unittest.main()


class KeygenHelperTest(InitTest):
    cli = property(lambda self: os.path.join(self.tmp.name, "bin", "ops-hub"))

    def test_returns_public_key(self):
        from opsctl import device
        rc, pub, err, exists = device.keygen(self.cli, self.env)
        self.assertEqual((rc, pub, exists), (0, PUB, False))

    def test_existing_key_is_flagged(self):
        from opsctl import device
        rc, pub, err, exists = device.keygen(self.cli, dict(self.env, FAKE_KEY_EXISTS="1"))
        self.assertNotEqual(rc, 0)
        self.assertTrue(exists)

    def test_missing_cli_sets_err(self):
        from opsctl import device
        rc, pub, err, exists = device.keygen(os.path.join(self.tmp.name, "nope"), self.env)
        self.assertNotEqual(rc, 0)
        self.assertTrue(err)
        self.assertFalse(exists)

    def test_only_device_runs_keygen(self):
        with open(os.path.join(ROOT, "opsctl", "setup.py")) as f:
            self.assertNotIn('"keygen"]', f.read())
