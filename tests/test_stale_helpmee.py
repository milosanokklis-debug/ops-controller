"""The listener asks the hub once to clear a HELPMEE that a later state change made stale (hub v3.85); the hub decides."""
import unittest

from tests.fakes import FakeHandle
from tests.test_ci_watch import GREEN, HEAD, URL
from tests.test_merge import MergeCase

REASON = "Job approved but its lease was lost"


class StaleHelpmeeTest(MergeCase):
    def review_with_old_helpmee(self):
        """A helpmee set while the job was approved; then the Builder claimed it, opened a PR and ended (rc 1)."""
        jid = self.approved()
        self.w._set_flag(jid, "helpmee", REASON, "device:d9")
        self.w.now += 1
        self.launcher.add(FakeHandle(ticks=20, rc=1, pid=900))
        self.run_for(10)
        self.hub.report(jid, "PR open", state="review", pr_url=URL)
        self.hub.progress(jid, "PR opened", pr_url=URL)
        self.gh.views[URL] = {"state": "OPEN", "headRefName": "ops/%s" % jid, "headRefOid": HEAD, "baseRefName": "main",
                              "isCrossRepository": False, "mergeable": "MERGEABLE", "statusCheckRollup": GREEN}
        return jid

    def clears(self, jid):
        return [c for c in self.hub.calls if c[:3] == ("clear_flag", jid, "helpmee")]

    def test_stale_helpmee_is_cleared_once_with_a_recovery_note(self):
        self.w.stale_helpmee = True
        jid = self.review_with_old_helpmee()
        self.run_for(60)
        self.assertEqual(len(self.clears(jid)), 1)
        self.assertIsNone(self.w.active_flag(jid, "helpmee"))
        self.assertIn('recovery: HELPMEE "%s" is stale (job moved on to review); cleared' % REASON, self.texts(jid))
        fid = self.flags(jid, "helpmee")[0]["id"]
        self.assertEqual(self.L.tries.get("stale-helpmee:%s" % fid), 1)
        self.run_for(120)
        self.assertEqual(len(self.clears(jid)), 1)

    def test_a_hub_that_answers_403_gets_one_log_line_and_no_retry(self):
        jid = self.review_with_old_helpmee()
        self.run_for(60)
        self.run_for(120)
        self.assertEqual(len(self.clears(jid)), 1)
        self.assertIsNotNone(self.w.active_flag(jid, "helpmee"))
        self.assertEqual(len([m for m in self.logs if "not stale" in m and jid in m]), 1, self.logs)
        self.assertFalse([t for t in self.texts(jid) if t.startswith("recovery: HELPMEE")])

    def test_a_helpmee_newer_than_every_progress_entry_is_not_asked(self):
        self.w.stale_helpmee = True
        jid = self.review_job(GREEN)
        self.run_for(30)
        self.w.now += 1
        self.w._set_flag(jid, "helpmee", "Need the owner", "device:d9")
        self.run_for(120)
        self.assertEqual(self.clears(jid), [])
        self.assertIsNotNone(self.w.active_flag(jid, "helpmee"))


if __name__ == "__main__":
    unittest.main()
