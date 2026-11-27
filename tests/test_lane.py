"""Step 2: the device lane from the settings file, and the lane guard on claim."""
import contextlib
import io
import json
import os
import unittest
from unittest import mock

from opsctl import cli, state
from tests.fakes import FakeHandle, tmpdir

try:
    from opsctl import settings
except ImportError:  # red: the module does not exist yet
    settings = None


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(data if isinstance(data, str) else json.dumps(data))


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.assertIsNotNone(settings, "opsctl.settings is missing")

    def test_AC_2_1_lane_from_xdg_config_home(self):
        write(os.path.join(self.tmp.name, "opsctl", "settings.json"), {"lane": "work"})
        s = settings.load({"XDG_CONFIG_HOME": self.tmp.name})
        self.assertEqual(s["lane"], "work")

    def test_AC_2_1_opsctl_settings_overrides_the_path(self):
        p = os.path.join(self.tmp.name, "elsewhere.json")
        write(p, {"lane": "personal"})
        write(os.path.join(self.tmp.name, "opsctl", "settings.json"), {"lane": "work"})
        s = settings.load({"XDG_CONFIG_HOME": self.tmp.name, "OPSCTL_SETTINGS": p})
        self.assertEqual(s["lane"], "personal")

    def test_AC_2_1_missing_file_gives_defaults(self):
        s = settings.load({"XDG_CONFIG_HOME": self.tmp.name})
        self.assertIsNone(s["lane"])
        self.assertEqual(s["usage_threshold_pct"], 90)

    def test_AC_2_1_bad_lane_names_the_file(self):
        p = os.path.join(self.tmp.name, "opsctl", "settings.json")
        write(p, {"lane": "office"})
        with self.assertRaises(settings.SettingsError) as e:
            settings.load({"XDG_CONFIG_HOME": self.tmp.name})
        self.assertIn(p, str(e.exception))
        self.assertIn("lane", str(e.exception))

    def test_AC_2_1_bad_json_names_the_file(self):
        p = os.path.join(self.tmp.name, "opsctl", "settings.json")
        write(p, "{not json")
        with self.assertRaises(settings.SettingsError) as e:
            settings.load({"XDG_CONFIG_HOME": self.tmp.name})
        self.assertIn(p, str(e.exception))

    def test_AC_2_1_save_merges_and_round_trips(self):
        env = {"XDG_CONFIG_HOME": self.tmp.name}
        write(os.path.join(self.tmp.name, "opsctl", "settings.json"), {"usage_threshold_pct": 80})
        settings.save(env, lane="work")
        s = settings.load(env)
        self.assertEqual((s["lane"], s["usage_threshold_pct"]), ("work", 80))




class StatusTest(unittest.TestCase):
    def test_AC_2_4_status_shows_the_lane_without_the_hub(self):
        with tmpdir() as t:
            write(os.path.join(t, "opsctl", "settings.json"), {"lane": "work"})
            env = {"XDG_CONFIG_HOME": t, "OPSCTL_STATE_DIR": os.path.join(t, "state"), "PATH": "/nonexistent"}
            out = io.StringIO()
            with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(out):
                rc = cli.main(["status"])
            self.assertEqual(rc, 0)
            self.assertIn("lane: work", out.getvalue())

    def test_AC_2_4_status_shows_paused_claims(self):
        with tmpdir() as t:
            sd = os.path.join(t, "state")
            state.update(sd, claims_paused="lane mismatch: got a personal job on a work device")
            env = {"XDG_CONFIG_HOME": t, "OPSCTL_STATE_DIR": sd, "PATH": "/nonexistent"}
            out = io.StringIO()
            with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(out):
                cli.main(["status"])
            self.assertIn("claims paused: lane mismatch", out.getvalue())
            self.assertIn("lane: not set", out.getvalue())


if __name__ == "__main__":
    unittest.main()
