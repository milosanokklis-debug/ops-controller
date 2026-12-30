"""No merge and no done without QA Kevin's PASS at the head: `opsctl job done` and the listener both hold."""
import os
from opsctl import owner_path, qa, risk
from opsctl.hub import HubError
from tests.fakes import FakeHandle
from tests.test_ci_watch import GREEN, HEAD as LHEAD, URL
from tests.test_gate import HEAD, OTHER, PR
from tests.test_merge import MergeCase
from tests.test_plan_merge import MergeGh
from tests.test_qa_request import QaCase
from tests.test_qa_verdict import VerdictCase
from tests.test_jobcli import INFRA, infra
from opsctl import infra as infra_gate, settings


class DoneTest(QaCase):
    def reviewed(self, *entries):
        self.in_review()
        for e in entries:
            self.hub.progress(self.jid, e)
            self.w.claim_proof(self.jid, "qa", e.split("sha=")[1].split()[0])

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

    def test_a_hold_before_the_proof_test_reads_no_proofs(self):
        self.reviewed()
        self.hub.calls.clear()
        self.held("QA Kevin")
        self.assertEqual([c for c in self.hub.calls if c[0] == "proofs"], [])

    def test_an_unproven_pass_holds_with_a_proof_prefix_the_listener_backs_off_on(self):
        self.in_review()
        self.hub.progress(self.jid, qa.verdict_entry("PASS", PR, HEAD))
        self.assertIn("proof: the QA Kevin PASS", self.held("unproven"))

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
        self.w.claim_proof(self.jid, "review", HEAD)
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
        self.w.claim_proof(jid, "qa", LHEAD)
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
        self.w.claim_proof(jid, "qa", LHEAD)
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


class ManagedDoneTest(QaCase):
    """An AI-managed project's light job: QA Kevin only when one of its PRs is risky, in every lane."""

    def project(self, mode="managed", lane="personal"):
        self.lane(lane)
        pid = self.w.create_project(lane, "Big", ["me/app"], doc="d", doc_version=1)
        self.w.projects[pid]["mode"] = mode
        self.w.jobs[self.jid]["project_id"] = pid
        self.in_review()

    def done(self):
        return self.run_("builder", "done", "--pr", PR)

    def held(self, *words):
        rc, out = self.done()
        self.assertEqual(rc, 1, out)
        for w in words:
            self.assertIn(w, out)
        self.assertEqual(self.merges, [])

    def test_a_harmless_pr_is_merged_without_him_in_every_lane(self):
        for lane in ("personal", "work", "hub"):
            with self.subTest(lane=lane):
                self.tearDown()
                self.setUp()
                self.project(lane=lane)
                self.repo.files = ["docs/a.md", "design/tokens.css", "src/Day.tsx"]
                rc, out = self.done()
                self.assertEqual(rc, 0, out)
                self.assertEqual(len(self.merges), 1)
                self.assertEqual(self.w.jobs[self.jid]["state"], "done")

    def test_a_risky_pr_needs_him_in_every_lane_and_done_names_the_reason(self):
        for lane in ("personal", "work", "hub"):
            with self.subTest(lane=lane):
                self.tearDown()
                self.setUp()
                self.project(lane=lane)
                self.repo.files = ["src/Day.tsx", "migrations/0044_x.sql"]
                self.held("QA Kevin", "migrations/0044_x.sql")
                rc, out = self.request()
                self.assertEqual(rc, 0, out)
                self.hub.progress(self.jid, qa.verdict_entry("PASS", PR, HEAD))
                self.w.claim_proof(self.jid, "qa", HEAD)
                self.assertEqual(self.done()[0], 0)

    def test_a_harmless_pr_that_gains_a_migration_needs_him(self):
        self.project()
        self.repo.files = ["src/Day.tsx"]
        self.prs[PR]["checks"] = "PENDING"
        self.held("CI of")
        self.prs[PR].update(checks="SUCCESS", head=OTHER)
        self.repo.files = ["src/Day.tsx", "migrations/0044_x.sql"]
        self.held("QA Kevin", "migrations/0044_x.sql")

    def test_unreadable_changed_files_need_him(self):
        self.project()
        self.repo.files = False
        self.held("QA Kevin", "changed files")

    def test_a_request_for_a_harmless_pr_is_refused(self):
        self.project(lane="work")
        self.repo.files = ["docs/a.md"]
        rc, out = self.request()
        self.assertEqual(rc, 2, out)
        self.assertIn("risky", out)

    def test_armed_auto_merge_is_refused_before_the_risk_is_known(self):
        self.project()
        self.repo.greenlight = "types: [ready_for_review]"
        self.prs[PR]["auto"] = True
        rc, out = self.run_("builder", "pr-ready", "--pr", PR)
        self.assertEqual(rc, 2, out)
        self.assertIn("auto-merge is armed", out)

    def test_done_leaves_a_harmless_draft_with_auto_merge_armed_alone(self):
        self.project()
        self.repo.greenlight = "types: [ready_for_review]"
        self.repo.files = ["src/Day.tsx"]
        self.prs[PR].update(auto=True, draft=True, checks=None)
        self.held("auto-merge is armed")
        self.assertTrue(self.prs[PR]["draft"])

    def test_a_classic_project_and_an_unreadable_one_follow_the_lane(self):
        def broken(pid):
            raise HubError("503 down")
        for lane, needs in (("work", True), ("hub", True), ("personal", False)):
            for readable in (True, False):
                with self.subTest(lane=lane, readable=readable):
                    self.tearDown()
                    self.setUp()
                    self.project("classic" if readable else "managed", lane)
                    self.repo.files = ["docs/a.md"] if needs else ["migrations/0044_x.sql"]
                    if not readable:
                        self.hub.board = broken
                    if needs:
                        self.held("QA Kevin")
                    else:
                        self.prs[PR]["state"] = "MERGED"
                        self.assertEqual(self.done()[0], 0)
                    self.assertFalse([r for r in self.repo.reads if "/files" in r])


class ManagedListenerTest(MergeCase):
    """The listener settles a merged PR of a managed project by the same rule."""
    qa_passed = ()

    def setUp(self):
        super().setUp()
        self.logs = []
        self.L = self.make(systemctl=self.sc, device="me@pc", log=self.logs.append)
        self.L._pm_start = lambda now: None  # what the PM does with the item: tests/test_owner_path.py

    def job(self, mode="managed"):
        pid = self.w.create_project(self.lane, "Big", ["me/app"], doc="d", doc_version=1)
        self.w.projects[pid]["mode"] = mode
        jid = self.review_job(GREEN)
        self.w.jobs[jid]["project_id"] = pid
        return jid

    def told(self, jid):
        """What the project's PM got for the owner; the owner himself got nothing."""
        self.assertEqual(self.flags(jid, "helpmee"), [])
        return [i["text"] for i in owner_path.items(self.sd).values() if i["job"] == jid]

    def merged(self, files, mode="managed"):
        self.gh.repo.files = files
        jid = self.job(mode)
        self.merge()
        self.run_for(600)
        return jid

    def test_a_harmless_merged_pr_is_done(self):
        self.assertEqual(self.state(self.merged(["src/Day.tsx"])), "done")

    def test_a_risky_merged_pr_without_his_pass_is_held_and_the_pm_told_why(self):
        jid = self.merged(["migrations/0044_x.sql"])
        self.assertEqual(self.state(jid), "review")
        (told,) = self.told(jid)
        self.assertIn("migrations/0044_x.sql", told)
        self.assertEqual(len([r for r in self.gh.repo.reads if "/files" in r]), 1)

    def test_files_unreadable_for_an_hour_are_told_to_the_pm_once(self):
        jid = self.merged(False)
        self.run_for(2 * 3600)
        self.assertEqual(self.state(jid), "review")
        (told,) = self.told(jid)
        self.assertIn(risk.UNREAD, told)

    def test_a_held_job_does_not_read_its_file_list_every_minute(self):
        for files, most in ((["f%d.py" % i for i in range(3000)], 1), (False, 16)):
            with self.subTest(most=most):
                self.tearDown()
                self.setUp()
                jid = self.merged(files)
                self.run_for(2 * 3600)
                self.assertEqual(len(self.told(jid)), 1)
                self.assertLessEqual(len([r for r in self.gh.repo.reads if "/files" in r]), most)

    def test_unreadable_files_hold_the_job_until_they_are_read_and_tell_nobody(self):
        jid = self.merged(False)
        self.assertEqual((self.state(jid), self.flags(jid, "helpmee")), ("review", []))
        self.gh.repo.files = ["src/Day.tsx"]
        self.run_for(600)
        self.assertEqual(self.state(jid), "done")

    def test_a_classic_project_follows_the_lane(self):
        jid = self.merged(["src/Day.tsx"], mode="classic")
        self.assertEqual(self.state(jid), "review")
        self.assertEqual(len(self.flags(jid, "helpmee")), 1)


CAPS = infra_gate.caps(settings.DEFAULTS)
NUMS = {"cost_usd_month": 10, "grafana_queries_day": 100, "grafana_active_series": 500, "grafana_logs_gb_month": 1,
        "grafana_traces_gb_month": 0.5, "storage_mb_month": 20, "latency_ms_p95": 0}
BASIS = {"cost": "one worker on the free plan", "grafana": "one dashboard", "storage": "a row per job",
         "latency": "None expected: no request path"}
OWNER = {"by": "person:owner@x", "source": "owner", "at": "2026-12-01T00:00:00Z"}


class InfraQaTest(VerdictCase):
    """Step 5: on a work-lane job with an infra estimate QA Kevin gives his final numbers with his verdict."""

    def setUp(self):
        super().setUp()
        self.estimate()

    def estimate(self, approval=None, **n):
        self.w.jobs[self.jid]["infra_estimate"] = dict(NUMS, **n, basis=dict(BASIS), caps=CAPS, approval=approval)

    def qa(self, v, *extra):
        return self.verdict(v) if not extra else self.run_(
            "qa-kevin", "qa", "--verdict", v, "--pr", PR, "--sha", HEAD, "--findings-file", self.findings, *extra)

    def body(self):
        c = self.comments()[-1]
        with open(c[c.index("--body-file") + 1]) as f:
            return f.read()

    def steven_questions(self):
        return [q for q in self.w.questions if q["job_id"] == self.jid and q["audience"] == "steven"]

    def test_a_pass_without_the_infra_numbers_is_refused(self):
        self.requested()
        for extra in ((), INFRA, ("--infra-agree", "yes")):
            rc, out = self.qa("PASS", *extra)
            self.assertEqual(rc, 2, (extra, out))
        self.assertNotIn("qa: verdict=PASS sha=%s pr=%s" % (HEAD, PR), self.texts())
        self.assertIsNone(self.w.jobs[self.jid].get("infra_review"))

    def test_a_pass_within_stores_the_review_and_comments_the_table(self):
        self.requested()
        rc, out = self.qa("PASS", *INFRA, "--infra-agree", "yes")
        self.assertEqual(rc, 0, out)
        r = self.w.jobs[self.jid]["infra_review"]
        self.assertEqual((r["reviewer"], r["sha"], r["pr"], r["verdict"], r["agree"]), ("qa-kevin", HEAD, PR, "PASS", True))
        self.assertEqual(r["final"]["storage_mb_month"], 20)
        self.assertEqual(r["basis"], BASIS)
        self.assertIn("qa: verdict=PASS sha=%s pr=%s" % (HEAD, PR), self.texts())
        self.assertIn("| cost_usd_month | 10 | 10 | within |", self.body())
        self.assertIn("10000", self.body())

    def test_a_pass_with_agree_yes_is_refused_when_over_unexplained_or_grafana_over(self):
        self.requested()
        for extra in (infra(infra_storage_mb="40"), infra(infra_cost="30", infra_cost_basis="None expected: x")):
            rc, out = self.qa("PASS", *extra, "--infra-agree", "yes")
            self.assertEqual(rc, 2, (extra, out))
        self.w.create_job("work", "me/b", "B", "x", state="building", infra_estimate=dict(NUMS, grafana_active_series=9600))
        rc, out = self.qa("PASS", *INFRA, "--infra-agree", "yes")
        self.assertEqual(rc, 2, out)
        self.assertIn("Grafana", out)
        self.assertNotIn("qa: verdict=PASS sha=%s pr=%s" % (HEAD, PR), self.texts())

    def test_cost_over_25_inside_an_owner_approved_estimate_is_accepted(self):
        self.estimate(OWNER, cost_usd_month=35)
        self.requested()
        rc, out = self.qa("PASS", *infra(infra_cost="33"), "--infra-agree", "yes")
        self.assertEqual(rc, 0, out)
        self.assertIn("qa: verdict=PASS sha=%s pr=%s" % (HEAD, PR), self.texts())

    def test_AC6_after_fail_infra_the_owner_approves_and_kevins_new_pass_at_the_same_head_is_accepted(self):
        self.requested()
        over = infra(infra_storage_mb="40")
        rc, out = self.qa("PASS", *over, "--infra-agree", "no")
        self.assertEqual(rc, 0, out)
        self.assertIn("qa: verdict=FAIL sha=%s pr=%s" % (HEAD, PR), self.texts())
        os.remove(os.path.join(self.sd, "requests", "%s.json" % self.jid))
        self.w.jobs[self.jid]["infra_review"]["approval"] = OWNER
        self.requested()
        rc, out = self.qa("PASS", *over, "--infra-agree", "yes")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.jobs[self.jid]["infra_review"]["approval"]["source"], "owner")
        self.assertEqual([t for t in self.texts() if t.startswith("qa: verdict")][-1],
                         "qa: verdict=PASS sha=%s pr=%s" % (HEAD, PR))

    def test_disagreement_records_fail_infra_and_asks_steven_with_the_table(self):
        self.requested()
        rc, out = self.qa("PASS", *infra(infra_storage_mb="40"), "--infra-agree", "no")
        self.assertEqual(rc, 0, out)
        self.assertIn("qa: verdict=FAIL sha=%s pr=%s" % (HEAD, PR), self.texts())
        self.assertNotIn("qa: verdict=PASS sha=%s pr=%s" % (HEAD, PR), self.texts())
        r = self.w.jobs[self.jid]["infra_review"]
        self.assertEqual((r["verdict"], r["agree"]), ("FAIL", False))
        self.assertTrue(self.body().startswith("QA Kevin: FAIL (infra)"), self.body())
        q = self.steven_questions()[-1]["text"]
        self.assertIn("infra overrun: check, approve from task, find a cheaper fix, or HELPMEE", q)
        self.assertIn("| storage_mb_month | 20 | 40 | over |", q)
        self.assertEqual(self.rq()["kind"], "qa-handback")

    def test_a_grafana_overrun_asks_for_a_cheaper_fix_or_helpmee_only(self):
        self.w.create_job("work", "me/b", "B", "x", state="building", infra_estimate=dict(NUMS, grafana_active_series=9600))
        self.requested()
        rc, out = self.qa("FAIL", *INFRA, "--infra-agree", "no")
        self.assertEqual(rc, 0, out)
        q = self.steven_questions()[-1]["text"]
        self.assertIn("cheaper fix or HELPMEE", q)
        self.assertNotIn("approve from task", q)

    def test_a_work_job_without_an_estimate_needs_no_infra_numbers(self):
        self.w.jobs[self.jid]["infra_estimate"] = None
        self.requested()
        rc, out = self.qa("PASS")
        self.assertEqual(rc, 0, out)
