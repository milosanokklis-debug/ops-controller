"""Projects phase 3 step 5: the lane's project share of this week's usage against its cap."""
import unittest

try:
    from opsctl import projectcap
except ImportError:  # red: the module does not exist yet
    projectcap = None

RESET = 1795640000
WEEKLY = {"pct": 80, "resets_at": RESET}


def summary(projects, total):
    return {"totals": {"cost_usd": total}, "projects": {"cost_usd": projects}}


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(projectcap, "opsctl.projectcap is missing")

    def test_P3_5_share_over_cap_blocks_until_the_reset(self):
        self.assertEqual(projectcap.check(WEEKLY, summary(3, 4), 50), {"blocked": True, "share": 60, "until": RESET})

    def test_P3_5_share_under_cap_is_not_blocked(self):
        self.assertFalse(projectcap.check(WEEKLY, summary(3, 4), 70)["blocked"])

    def test_P3_5_missing_data_never_blocks(self):
        for weekly, summ, cap in ((None, summary(3, 4), 50), (WEEKLY, None, 50), (WEEKLY, summary(0, 0), 50),
                                  (WEEKLY, summary(3, 4), None)):
            self.assertFalse(projectcap.check(weekly, summ, cap)["blocked"], (weekly, summ, cap))

    def test_P3_5_cap_zero_with_a_reading_blocks(self):
        self.assertTrue(projectcap.check(WEEKLY, summary(0, 0), 0)["blocked"])
        self.assertTrue(projectcap.check(WEEKLY, summary(0, 4), 0)["blocked"])


if __name__ == "__main__":
    unittest.main()
