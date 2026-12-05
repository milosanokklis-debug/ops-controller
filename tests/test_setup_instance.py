"""hub-lane-controller step 3: `install.sh --lane hub` installs a second instance next to the personal one, with
template units, its own settings, state, device file and ops-hub key; the personal instance stays byte-identical."""
import json
import os

from tests import fake_tools
from tests.test_setup import Case, snapshot

HUB_UNITS = ("opsctl-listen@.service", "opsctl-clean@.service", "opsctl-clean@.timer", "opsctl-watchdog@.service",
             "opsctl-watchdog@.timer", "opsctl-sweep@.service")


class HubInstanceSetupTest(Case):
    def personal(self):
        b = self.box()
        b.sign_in("alice@example.com")
        self.ok(b.run("--lane", "personal"))
        b.register("dev-alice")
        mine = [os.path.join(b.home, ".config", p, "") for p in ("opsctl", "ops-hub", "systemd")]
        before = {k: v for k, v in snapshot(b.home).items() if k.startswith(tuple(mine))}
        return b, mine, before

    def test_hub_install_next_to_personal(self):
        b, mine, before = self.personal()
        n = len(self.calls())
        out = self.ok(b.run("--lane", "hub", script="install"))
        cs = self.calls()[n:]
        enables = [c for c in cs if c[0] == "systemctl" and "enable" in c]
        self.assertTrue(any("opsctl-listen@hub.service" in c for c in enables), cs)
        self.assertTrue(any("opsctl-clean@hub.timer" in c and "opsctl-watchdog@hub.timer" in c for c in enables), cs)
        self.assertFalse(any("opsctl-listen.service" in c for c in cs if c[0] == "systemctl"
                             and ("enable" in c or "try-restart" in c or "stop" in c)), cs)
        units = os.path.join(b.home, ".config", "systemd", "user")
        for u in HUB_UNITS:
            text = b.read(".config", "systemd", "user", u)
            if u.endswith(".service"):
                self.assertIn("Environment=OPSCTL_INSTANCE=%i", text.splitlines())
            self.assertNotIn("@OPSCTL@", text)
        self.assertTrue(os.path.isdir(units))
        s = json.loads(b.read(".config", "opsctl-hub", "opsctl", "settings.json"))
        self.assertEqual((s["lane"], s["work_root"]), ("hub", "~/code-hub"))
        dev = json.loads(b.read(".config", "opsctl-hub", "opsctl", "device.json"))
        self.assertEqual(dev["lane"], "hub")
        key = b.read(".config", "opsctl-hub", "ops-hub", "device-key")
        self.assertIn("store=file", key)
        self.assertTrue(os.path.isdir(os.path.join(b.home, ".local", "state", "opsctl-hub")))
        self.assertIn("XDG_CONFIG_HOME=%s OPS_HUB_KEY_STORE=file ops-hub set-device"
                      % os.path.join(b.home, ".config", "opsctl-hub"), out)
        after = {k: v for k, v in snapshot(b.home).items() if k.startswith(tuple(mine))
                 and not os.path.basename(k).startswith(HUB_UNITS)}
        self.assertEqual(after, before)

    def test_hub_dry_run_plans_the_hub_units_only(self):
        b, mine, before = self.personal()
        n = len(self.calls())
        out = self.ok(b.run("--lane", "hub", "--dry-run", script="install"))
        self.assertIn("opsctl-listen@hub.service", out)
        self.assertNotIn("would write: %s" % os.path.join(b.home, ".config", "opsctl", ""), out)
        self.assertNotIn("would write: %s" % os.path.join(b.home, ".config", "systemd", "user", "opsctl-listen.service"),
                         out)
        self.assertEqual(fake_tools.changing(self.calls()[n:]), [])

    def test_personal_keygen_env_unchanged(self):
        b = self.box()
        self.ok(b.run("--lane", "personal"))
        self.assertEqual(b.read(".config", "ops-hub", "device-key"), "FAKE-PRIVATE-KEY")
