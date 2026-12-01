"""Parallel builds, step 1: the max_builds_per_repo setting (default 3, 1-10) and the listener's copy of it."""
import json
import os
import unittest

from opsctl import settings
from tests.fakes import tmpdir
from tests.test_listener import Case


def load(data):
    with tmpdir() as d:
        p = os.path.join(d, "settings.json")
        with open(p, "w") as f:
            json.dump(data, f)
        return settings.load({"OPSCTL_SETTINGS": p})


class SettingTest(unittest.TestCase):
    def test_AC_1_1_default_and_value(self):
        with tmpdir() as d:
            s = settings.load({"OPSCTL_SETTINGS": os.path.join(d, "missing.json")})
        self.assertEqual(s.get("max_builds_per_repo"), 3)
        self.assertEqual(load({"max_builds_per_repo": 2}).get("max_builds_per_repo"), 2)
        self.assertEqual(load({"max_builds_per_repo": 10}).get("max_builds_per_repo"), 10)

    def test_AC_1_2_bad_values_are_refused(self):
        for bad in (0, 11, "2", True, None, 2.5):
            with self.assertRaises(settings.SettingsError, msg=repr(bad)):
                load({"max_builds_per_repo": bad})


class ListenerTest(Case):
    def test_AC_1_3_listener_takes_the_setting(self):
        self.assertEqual(getattr(self.make(), "max_builds_per_repo", None), 3)
        try:
            L = self.make(max_builds_per_repo=2)
        except TypeError as e:
            self.fail("Listener does not take max_builds_per_repo: %s" % e)
        self.assertEqual(L.max_builds_per_repo, 2)


if __name__ == "__main__":
    unittest.main()
