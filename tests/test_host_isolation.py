"""The suite never reads the host: no real settings lane, no OPSCTL_* instance or state from the shell."""
import os
import unittest

from opsctl import settings
from tests import NO_SETTINGS


class HostIsolationTest(unittest.TestCase):
    def test_settings_path_is_not_the_real_one(self):
        self.assertEqual(settings.path(os.environ), NO_SETTINGS)

    def test_no_lane_from_the_host(self):
        self.assertIsNone(settings.load(os.environ)["lane"])

    def test_no_host_opsctl_env(self):
        left = sorted(k for k in os.environ if k.startswith(("OPSCTL_", "OPS_")) and k != "OPSCTL_SETTINGS")
        self.assertEqual(left, [])


if __name__ == "__main__":
    unittest.main()
