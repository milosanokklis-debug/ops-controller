"""No merge and no done without QA Kevin's PASS at the head: `opsctl job done` and the listener both hold."""
from opsctl import qa
from tests.fakes import FakeHandle
from tests.test_ci_watch import GREEN, HEAD as LHEAD, URL
from tests.test_gate import HEAD, OTHER, PR
from tests.test_merge import MergeCase
from tests.test_plan_merge import MergeGh
from tests.test_qa_request import QaCase


class DoneTest(QaCase):
    def reviewed(self, *entries):
        self.in_review()
        for e in entries:
            self.hub.progress(self.jid, e)

    def held(self, *words):
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 1, out)
        for w in words:
            self.assertIn(w, out)
        self.assertEqual(self.merges, [])
        self.assertEqual(self.w.jobs[self.jid]["state"], "review")
        return out

    def test_AC_5_1_no_verdict_holds_and_names_kevin(self):
        self.reviewed()
        self.held("QA Kevin")

    def test_AC_5_1_pass_at_the_head_merges_pinned_to_it(self):
        self.reviewed(qa.verdict_entry("PASS", PR, HEAD))
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 0, out)
        self.assertEqual([c[1] for c in self.gh_calls if c[1] in ("ready", "merge")], ["ready", "merge"])
        m = self.merges[0]
        self.assertEqual(m[m.index("--match-head-commit") + 1], HEAD)
        self.assertEqual(self.w.jobs[self.jid]["state"], "done")

    def test_AC_5_1_pass_at_an_older_sha_is_stale(self):
        self.reviewed(qa.verdict_entry("PASS", PR, OTHER))
        self.held("stale")

    def test_AC_5_1_fail_holds(self):
        self.reviewed(qa.verdict_entry("PASS", PR, HEAD), qa.verdict_entry("FAIL", PR, HEAD))
        self.held("FAIL")

    def test_AC_5_1_critical_job_needs_both_gates(self):
        self.w.jobs[self.jid]["mode"] = "critical"
        self.reviewed(qa.verdict_entry("PASS", PR, HEAD))
        self.held("review and verdict")
        self.hub.progress(self.jid, "gate: review=PASS verdict=PASS sha=%s pr=%s" % (HEAD, PR))
        self.assertEqual(self.run_("builder", "done", "--pr", PR)[0], 0)

    def test_AC_5_3_personal_job_without_the_setting_is_done_as_today(self):
        self.lane("personal")
        self.prs[PR]["draft"] = False
        self.in_review()
        self.prs[PR]["state"] = "MERGED"
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.merges, [])


class ListenerTest(MergeCase):
    """lane work: every job here needs QA Kevin."""
    qa_passed = ()

    def test_AC_5_2_merged_without_a_qa_pass_is_not_done(self):
        jid = self.review_job(GREEN)
        self.hub.progress(jid, qa.verdict_entry("PASS", URL, "b" * 40))  # an older head does not count
        self.merge()
        self.run_for(600)
        self.assertEqual(self.state(jid), "review")
        flags = self.flags(jid, "helpmee")
        self.assertEqual(len(flags), 1, flags)
        self.assertIn("QA Kevin", flags[0]["reason"])

    def test_AC_5_2_merged_with_a_qa_pass_at_its_head_is_done(self):
        jid = self.review_job(GREEN)
        self.hub.progress(jid, qa.verdict_entry("PASS", URL, LHEAD))
        self.merge()
        self.run_for(120)
        self.assertEqual(self.state(jid), "done")

    def test_AC_5_2_builder_exit_with_a_merged_pr_and_no_qa_pass_is_not_done(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=5, rc=0, pid=905))
        self.gh.listed = [{"url": URL, "state": "MERGED", "headRefName": "ops/%s" % jid, "isCrossRepository": False,
                           "mergedAt": "2026-11-29T10:00:00Z", "headRefOid": LHEAD}]
        self.run_for(60)
        self.assertNotEqual(self.state(jid), "done")
        self.assertEqual(len(self.flags(jid, "helpmee")), 1)

    def test_AC_5_2_plan_legacy_merge_waits_for_the_qa_pass(self):
        self.gh = MergeGh()
        self.L = self.make(systemctl=self.sc, device="me@pc")
        jid = self.review_job(GREEN, isDraft=True)
        self.w.jobs[jid]["drive"] = "plan"
        self.run_for(300)
        self.assertEqual(self.gh.writes(), [])
        self.hub.progress(jid, qa.verdict_entry("PASS", URL, LHEAD))
        self.run_for(300)
        self.assertEqual(self.state(jid), "done")


class PersonalListenerTest(MergeCase):
    lane = "personal"
    qa_passed = ()

    def test_AC_5_3_personal_job_merged_is_done_as_today(self):
        jid = self.review_job(GREEN)
        self.merge()
        self.run_for(120)
        self.assertEqual(self.state(jid), "done")

    def test_AC_5_3_with_qa_kevin_on_it_holds(self):
        self.L = self.make(systemctl=self.sc, device="me@pc", qa_kevin=True)
        jid = self.review_job(GREEN)
        self.merge()
        self.run_for(300)
        self.assertEqual(self.state(jid), "review")
        self.assertEqual(len(self.flags(jid, "helpmee")), 1)
