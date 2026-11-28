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
            json.dump({"listener": {"slots": {"j-42": {"role": "builder", "state": "running",
                                                        "cwd": "/home/u/code/.wt/app/j-42"}}},
                       "last_heartbeat_at": "2026-11-25T05:00:00Z", "last_heartbeat_ok": True}, f)
        os.makedirs(os.path.join(self.state, "outbox"))
        for i in (1, 2):
            with open(os.path.join(self.state, "outbox", "%d.json" % i), "w") as f:
                json.dump({"method": "POST", "path": "/queue/j-42/report", "body": {"note": "x"}}, f)
        p = self.status()
        self.assertEqual(p.returncode, 0, p.stderr)
        for want in ("job j-42: builder running", "/home/u/code/.wt/app/j-42", "2026-11-25T05:00:00Z", "outbox: 2"):
            self.assertIn(want, p.stdout)
        self.assertFalse(os.path.exists(self.marker), "status called the hub CLI")

    def test_AC_5_2_no_state_is_idle(self):
        p = self.status()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("idle", p.stdout)
        self.assertFalse(os.path.exists(self.marker))
        self.assertIn("update: never ran", p.stdout)

    def test_last_update_from_last_json(self):
        os.makedirs(os.path.join(self.state, "update"))
        with open(os.path.join(self.state, "update", "last.json"), "w") as f:
            json.dump({"status": "partial", "finished_at": "2026-11-29T05:12:00Z",
                       "repos": [{"name": "a", "result": "skipped_dirty"}, {"name": "b", "result": "updated"},
                                 {"name": "c", "result": "skipped_branch"}]}, f)
        p = self.status()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("update: last 2026-11-29T05:12:00Z partial (2 skipped)", p.stdout)
        self.assertFalse(os.path.exists(self.marker))


class UserStatusTest(unittest.TestCase):
    """user-setup step 3: status shows this OS user's lane, device, accounts and units (fake tools, temp HOME)."""

    def setUp(self):
        from tests import fake_tools
        self.fake_tools = fake_tools
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "alice")
        os.makedirs(self.home)
        self.log = os.path.join(self.tmp.name, "calls.jsonl")
        bindir = fake_tools.make_bin(os.path.join(self.tmp.name, "bin"))
        self.env = {"HOME": self.home, "USER": "alice", "PATH": bindir + os.pathsep + "/usr/bin:/bin",
                    "FAKE_LOG": self.log, "LANG": "C.UTF-8"}

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, rel, text):
        p = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def status(self):
        p = subprocess.run([sys.executable, "-m", "opsctl", "status"], cwd=ROOT, env=self.env, capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertFalse([c for c in self.fake_tools.calls(self.log) if c[0] == "ops-hub"], "status called the hub")
        return p.stdout

    def test_AC_3_1_status_shows_this_users_accounts(self):
        import re
        import socket
        host = re.sub(r"[^a-z0-9-]+", "-", socket.gethostname().split(".")[0].lower()).strip("-")
        self.put(".config/opsctl/settings.json", json.dumps({"lane": "work", "github": {
            "default": "alice-gh", "accounts": {"acme/*": "alice-work"}}}))
        self.put(".config/ops-hub/config.json", json.dumps({"device_id": "dev-alice-1", "url": "https://hub.x"}))
        self.put(".claude.json", json.dumps({"oauthAccount": {"emailAddress": "alice@example.com"}}))
        self.put(".fake/claude_token", "sk-ant-oat01-FAKE-alice")
        self.put(".fake/gh_user", "alice-gh")
        self.put(".fake/enabled", "opsctl-listen.service opsctl-watchdog.timer")
        self.put(".fake/linger", "yes")
        out = self.status()
        for want in ("user: alice", "lane: work", "alice@" + host, "dev-alice-1", "claude: alice@example.com",
                     "token in keychain", "github: alice-gh", "acme/*", "alice-work",
                     "opsctl-listen.service active", "opsctl-watchdog.timer active",
                     "opsctl-clean.timer inactive", "opsctl-update.timer inactive", "linger: on"):
            self.assertIn(want, out)
        self.assertNotIn("sk-ant-oat01-FAKE", out)
        self.assertNotIn("gho_FAKE", out)

    def test_AC_3_2_empty_home(self):
        out = self.status()
        for want in ("user: alice", "lane: not set", "device: not registered", "claude: not signed in",
                     "no token in keychain", "github: not signed in", "linger: off"):
            self.assertIn(want, out)


if __name__ == "__main__":
    unittest.main()
