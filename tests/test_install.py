"""Step 10 smoke checks: install.sh --dry-run changes nothing; the units are valid; owner steps are written."""
import os
import shutil
import subprocess
import tempfile
import unittest

from opsctl.setup import CLIENT_TAG

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class InstallTest(unittest.TestCase):
    def test_AC_10_1_dry_run_changes_nothing(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as tools:
            from tests import fake_tools
            bindir = fake_tools.make_bin(os.path.join(tools, "fake-bin"))
            os.remove(os.path.join(bindir, "ops-hub"))  # no client yet: the plan downloads it
            env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"), USER="tester",
                       PATH=bindir + os.pathsep + "/usr/bin:/bin", FAKE_LOG=os.path.join(tools, "calls.jsonl"))
            for k in ("XDG_STATE_HOME", "XDG_DATA_HOME", "OPSCTL_SETTINGS", "OPSCTL_STATE_DIR"):
                env.pop(k, None)
            # hermetic: a checkout with node_modules/.bin/ops-hub must not count as "the client is installed"
            env["OPS_HUB_CLI"] = os.path.join(tools, "no-such-client", "ops-hub")
            for args in (["--lane", "personal"], ["--lane", "work", "--user-only"]):
                p = subprocess.run(["bash", os.path.join(ROOT, "install.sh")] + args + ["--dry-run"],
                                   env=env, capture_output=True, text=True, timeout=60)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                for want in ("agents", "ops-builder.md", "ui-layout.md", "local-builder.md", CLIENT_TAG, "settings.json", "daemon-reload",
                             "opsctl-listen.service", "opsctl-watchdog.timer", "opsctl-clean.timer",
                             "opsctl-update.timer", "lane"):
                    self.assertIn(want, p.stdout)
                for bad in ("setup.sh", "repo clone"):
                    self.assertNotIn(bad, p.stdout)
                self.assertIn("would run: claude plugin install kit-code@agent-kit --scope user", p.stdout)
                self.assertEqual(os.listdir(home), [])

    def test_AC_10_1_lane_required(self):
        for args in ([], ["--lane", "bogus"]):
            p = subprocess.run(["bash", os.path.join(ROOT, "install.sh"), "--dry-run"] + args,
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 2, args)

    def test_AC_10_2_units(self):
        d = os.path.join(ROOT, "systemd")
        with open(os.path.join(d, "opsctl-watchdog.timer")) as f:
            self.assertIn("OnUnitActiveSec=30min", f.read())
        with open(os.path.join(d, "opsctl-clean.timer")) as f:
            self.assertIn("OnCalendar=*-*-* 04:00:00", f.read())
        with open(os.path.join(d, "opsctl-listen.service")) as f:
            self.assertIn("ExecStart=@OPSCTL@ listen", f.read())
        with open(os.path.join(d, "opsctl-update.timer")) as f:
            t = f.read()
        for want in ("OnCalendar=hourly", "RandomizedDelaySec=5min", "Persistent=true"):  # c1fe0551
            self.assertIn(want, t)
        with open(os.path.join(d, "opsctl-update.service")) as f:
            t = f.read()
        self.assertIn("Type=oneshot", t)
        self.assertIn("ExecStart=@OPSCTL@ update --trigger timer", t)
        if not shutil.which("systemd-analyze"):
            self.skipTest("no systemd-analyze")
        with tempfile.TemporaryDirectory() as t:
            for n in os.listdir(d):
                with open(os.path.join(d, n)) as f, open(os.path.join(t, n), "w") as g:
                    s = f.read().replace("@OPSCTL@", os.path.join(ROOT, "bin", "opsctl"))
                    g.write(s.replace("@PATH@", os.environ.get("PATH", "/usr/bin:/bin")))
            p = subprocess.run(["systemd-analyze", "--user", "verify"] + sorted(
                os.path.join(t, n) for n in os.listdir(t)), capture_output=True, text=True, timeout=60)
            if p.returncode != 0 and "bus" in p.stderr.lower() and "opsctl-" not in p.stderr:
                self.skipTest("no user systemd bus: " + p.stderr.strip())
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertNotIn("opsctl-", p.stderr)

    def test_AC_10_3_owner_steps(self):
        with open(os.path.join(ROOT, "docs", "owner-steps.md")) as f:
            t = f.read().lower()
        for want in ("secrets.env", "work pc", "gh auth login", "opsctl init", "lane", "live checks",
                     "v3 migrations", "empty queue", "shows no agent"):
            self.assertIn(want, t)


if __name__ == "__main__":
    unittest.main()
