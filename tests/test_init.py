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
        self.env = dict(os.environ, HOME=self.home, PATH=bindir + os.pathsep + "/usr/bin:/bin", FAKE_LOG=self.log,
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
        name = "opsctl-" + re.sub(r"[^a-z0-9-]+", "-", socket.gethostname().split(".")[0].lower()).strip("-")
        self.assertIn(name, p.stdout)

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
        for src in glob.glob(os.path.join(ROOT, "opsctl", "*.py")):
            with open(src) as f:
                text = f.read()
            self.assertNotIn("device-key", text, "%s refers to the key file" % src)


if __name__ == "__main__":
    unittest.main()
