"""planner_url: the Access secret goes only to https:// or to the loopback host 127.0.0.1 itself."""
import json
import os
import unittest

from opsctl import settings
from tests.fakes import tmpdir

BAD = ("http://127.0.0.1.evil.com/", "http://127.0.0.1@evil.com/", "https://user@evil.com", "https://",
       "http://localhost:8787", "http://127.0.0.1:8787/a b", "ftp://127.0.0.1/")
GOOD = ("http://127.0.0.1:8787", "http://127.0.0.1:8787/path", "https://planner.example.com")


def load(u):
    with tmpdir() as d:
        p = os.path.join(d, "settings.json")
        with open(p, "w") as f:
            json.dump({"planner_url": u}, f)
        return settings.load({"OPSCTL_SETTINGS": p})


class SettingsPlannerUrlTest(unittest.TestCase):
    def test_look_alike_and_userinfo_urls_are_refused(self):
        for u in BAD:
            with self.subTest(u=u), self.assertRaisesRegex(settings.SettingsError, "planner_url"):
                load(u)

    def test_https_and_loopback_urls_load(self):
        for u in GOOD:
            with self.subTest(u=u):
                self.assertEqual(load(u)["planner_url"], u)


if __name__ == "__main__":
    unittest.main()
