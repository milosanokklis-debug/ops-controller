"""The listener never completes a critical job whose merged PRs lack a passing gate at their head."""
from tests.fakes import FakeHandle
from tests.test_ci_watch import GREEN, HEAD, URL
from tests.test_merge import MergeCase

GATE = "gate: review=PASS verdict=PASS sha=%s pr=%s"


class ListenerGateTest(MergeCase):
    def critical(self, jid):
        self.w.jobs[jid]["mode"] = "critical"

    def test_AC_5_1_merged_without_a_gate_is_not_done(self):
        jid = self.review_job(GREEN)
        self.critical(jid)
        self.hub.progress(jid, GATE % ("b" * 40, URL))  # a gate at an older head does not count
        self.merge()
        self.run_for(600)
        self.assertEqual(self.state(jid), "review")
        flags = self.flags(jid, "helpmee")
        self.assertEqual(len(flags), 1, flags)
        self.assertIn(URL, flags[0]["reason"])
        self.assertEqual(self.queue(), [])

    def test_AC_5_2_merged_with_the_gate_at_its_head_is_done(self):
        jid = self.review_job(GREEN)
        self.critical(jid)
        self.hub.progress(jid, GATE % (HEAD, URL))
        self.w.claim_proof(jid, "review", HEAD)
        self.merge()
        self.run_for(120)
        self.assertEqual(self.state(jid), "done")
        self.assertEqual(self.flags(jid, "helpmee"), [])

    def test_merged_with_an_unproven_gate_at_its_head_is_done(self):
        jid = self.review_job(GREEN)
        self.critical(jid)
        self.hub.progress(jid, GATE % (HEAD, URL))
        self.merge()
        self.run_for(120)
        self.assertEqual(self.state(jid), "done")
        self.assertEqual(self.flags(jid, "helpmee"), [])

    def test_AC_5_3_light_job_is_done_as_today(self):
        jid = self.review_job(GREEN)
        self.w.jobs[jid]["mode"] = "light"
        self.merge()
        self.run_for(120)
        self.assertEqual(self.state(jid), "done")

    def test_AC_5_1_builder_exit_with_a_merged_pr_and_no_gate_is_not_done(self):
        jid = self.approved()
        self.critical(jid)
        self.launcher.add(FakeHandle(ticks=5, rc=0, pid=905))
        self.gh.listed = [{"url": URL, "state": "MERGED", "headRefName": "ops/%s" % jid, "isCrossRepository": False,
                           "mergedAt": "2026-11-29T10:00:00Z", "headRefOid": HEAD}]
        self.run_for(60)
        self.assertNotEqual(self.state(jid), "done")
        self.assertEqual(len(self.flags(jid, "helpmee")), 1)
