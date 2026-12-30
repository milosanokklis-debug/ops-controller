"""Job acf4b434: what the PM log says about one event."""
import unittest

from opsctl.listen.pm_log import fact


class FactTest(unittest.TestCase):
    def test_an_event_about_a_job_names_it_and_one_about_the_board_names_none(self):
        self.assertEqual(fact("failed:j1", "failed", "Job j1 failed.", "j1")["job_id"], "j1")
        for kind in ("message", "proposal", "review"):
            self.assertIsNone(fact("%s:b1:7" % kind, kind, "The owner wrote.", "b1")["job_id"], kind)

    def test_the_line_is_one_line_within_the_hubs_limit(self):
        self.assertEqual(fact("failed:j1", "failed", "a\nb  c", "j1")["line"], "a b c")
        self.assertEqual(len(fact("failed:j1", "failed", "x" * 400, "j1")["line"]), 300)

    def test_the_line_is_cut_as_the_hub_counts_it(self):
        line = fact("failed:j1", "failed", "x" + "\U0001f680" * 200, "j1")["line"]
        self.assertEqual(line, "x" + "\U0001f680" * 149)
        self.assertLessEqual(len(line.encode("utf-16-le")) // 2, 300)
