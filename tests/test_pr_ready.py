"""A repo whose greenlight.yml runs only on ready PRs: `opsctl job pr-ready`, the gates that take a ready PR there, and
the listener that marks a parked job's draft ready. A repo without the marker behaves as before."""
from opsctl import ci
from tests.test_ci_watch import GREEN, HEAD as LHEAD, NEW, PENDING, URL, WatchCase, check
from tests.test_gate import HEAD, PR, GateCase
from tests.test_plan_merge import MergeGh
from tests.test_qa_request import QaCase

READY_ONLY = "on:\n  pull_request:\n    types: [opened, reopened, synchronize, ready_for_review]\n"
ON_DRAFTS = "on:\n  pull_request:  # not ready_for_review\n"
UNDO, DISABLE = "gh pr ready --undo %s" % PR, "gh pr merge --disable-auto %s" % PR


class ReadyCase(GateCase):
    def setUp(self):
        super().setUp()
        self.repo.required, self.repo.greenlight = ["verify"], READY_ONLY
        self.building()
        self.w.jobs[self.jid]["mode"] = "critical"
        self.prs[PR].update(draft=True, checks=None)

    def ready(self, *argv):
        return self.run_("builder", "pr-ready", "--pr", PR, *argv)

    def readied(self):
        return [c for c in self.gh_calls if c[:2] == ["pr", "ready"]]


class PrReadyTest(ReadyCase):
    def test_175f4879_marks_the_jobs_draft_ready(self):
        rc, out = self.ready()
        self.assertEqual(rc, 0, out)
        self.assertFalse(self.prs[PR]["draft"])
        rc, out = self.ready()
        self.assertEqual((rc, len(self.readied())), (0, 1), out)
        self.assertIn("already ready", out)

    def test_175f4879_a_repo_that_tests_drafts_keeps_the_draft(self):
        for text in (ON_DRAFTS, None):
            self.repo.greenlight = text
            rc, out = self.ready()
            self.assertEqual((rc, self.readied()), (0, []), out)
            self.assertIn("runs on drafts", out)

    def test_175f4879_an_unreadable_workflow_or_another_branch_is_refused(self):
        self.repo.greenlight = False
        self.assertIn("greenlight.yml", self.refused("builder", "pr-ready", "--pr", PR))
        self.repo.greenlight, self.prs[PR]["branch"] = READY_ONLY, "feature"
        self.refused("builder", "pr-ready", "--pr", PR)
        self.assertEqual(self.readied(), [])

    def test_175f4879_an_armed_auto_merge_is_refused_for_a_gated_job(self):
        self.prs[PR]["auto"] = True
        self.assertIn(DISABLE, self.refused("builder", "pr-ready", "--pr", PR))
        self.w.jobs[self.jid]["mode"] = "light"
        self.assertEqual(self.ready()[0], 0)

    def test_175f4879_a_failed_gh_call_is_refused(self):
        self.gh_fail.add("ready")
        self.assertIn("cannot mark", self.refused("builder", "pr-ready", "--pr", PR))

    def test_175f4879_only_the_builder_may_run_it(self):
        self.refused("qualifier", "pr-ready", "--pr", PR)


class GateTakesReadyTest(ReadyCase):
    def test_175f4879_review_takes_a_ready_pr_there_and_nowhere_else(self):
        self.prs[PR]["draft"] = False
        for text in (ON_DRAFTS, None, False):
            self.repo.greenlight = text
            self.assertIn(UNDO, self.refused("builder", "review", "--pr", PR))
        self.repo.greenlight = READY_ONLY
        rc, out = self.run_("builder", "review", "--pr", PR, "--review", "PASS", "--verdict", "PASS", "--sha", HEAD)
        self.assertEqual(rc, 0, out)

    def test_175f4879_review_refuses_an_armed_auto_merge(self):
        self.prs[PR].update(draft=False, auto=True)
        self.assertIn(DISABLE, self.refused("builder", "review", "--pr", PR))

    def test_175f4879_review_of_a_draft_names_pr_ready(self):
        rc, out = self.run_("builder", "review", "--pr", PR)
        self.assertEqual(rc, 0, out)
        self.assertIn("opsctl job pr-ready --pr %s" % PR, out)


class QaTakesReadyTest(QaCase):
    def setUp(self):
        super().setUp()
        self.repo.required, self.repo.greenlight = ["verify"], READY_ONLY
        self.in_review()

    def test_175f4879_a_ready_green_pr_goes_to_kevin(self):
        self.prs[PR]["draft"] = False
        rc, out = self.request()
        self.assertEqual(rc, 0, out)

    def test_175f4879_refused_when_armed_or_where_drafts_are_tested(self):
        self.prs[PR].update(draft=False, auto=True)
        rc, out = self.request()
        self.assertEqual(rc, 2, out)
        self.assertIn(DISABLE, out)
        self.prs[PR]["auto"], self.repo.greenlight = False, ON_DRAFTS
        rc, out = self.request()
        self.assertEqual(rc, 2, out)
        self.assertIn(UNDO, out)

    def test_175f4879_a_draft_without_ci_names_pr_ready(self):
        self.prs[PR]["checks"] = None
        rc, out = self.request()
        self.assertEqual(rc, 2, out)
        self.assertIn("opsctl job pr-ready --pr %s" % PR, out)


class DoneTest(ReadyCase):
    def setUp(self):
        super().setUp()
        rc, out = self.run_("builder", "review", "--pr", PR, "--review", "PASS", "--verdict", "PASS", "--sha", HEAD)
        self.assertEqual(rc, 0, out)

    def held(self, *words):
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual((rc, self.merges), (1, []), out)
        for w in words:
            self.assertIn(w, out)

    def test_175f4879_a_draft_starts_ci_and_is_merged_by_the_next_done(self):
        for checks in (None, "SUCCESS"):  # a green draft gets a new run too
            self.prs[PR].update(draft=True, checks=checks)
            self.held("CI started; run done again when it is green")
            self.assertFalse(self.prs[PR]["draft"])
        self.prs[PR]["checks"] = "PENDING"
        self.held("pending")
        self.prs[PR]["checks"] = "SUCCESS"
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual((rc, len(self.merges)), (0, 1), out)

    def test_175f4879_a_missing_or_skipped_required_check_is_never_merged(self):
        self.prs[PR]["draft"] = False
        for checks in (None, "SKIPPED", "NEUTRAL"):
            self.prs[PR]["checks"] = checks
            self.held("CI of %s is pending" % PR, "verify")
        self.repo.required, self.prs[PR]["checks"] = False, "SUCCESS"
        self.held("cannot be read")

    def test_175f4879_a_ready_pr_is_not_put_back_to_draft(self):
        self.prs[PR].update(draft=False, checks="SUCCESS")
        self.gh_fail.add("merge")
        self.held("merge")
        self.assertEqual(self.readied(), [])

    def test_175f4879_a_red_armed_or_unreadable_draft_is_not_marked_ready(self):
        self.prs[PR]["checks"] = "FAILURE"
        self.held("is red")
        self.prs[PR].update(checks=None, auto=True)
        self.held(DISABLE)
        self.prs[PR]["auto"], self.repo.greenlight = False, False
        self.held("greenlight.yml")
        self.assertEqual(self.readied(), [])


class ListenerTest(WatchCase):
    def setUp(self):
        super().setUp()
        self.gh = MergeGh()
        self.gh.repo.required, self.gh.repo.greenlight = ["gitleaks", "verify"], READY_ONLY
        self.L = self.make(gh=self.gh)

    def readied(self):
        return [c[1] for c in self.gh.calls if c[1][:2] == ["pr", "ready"]]

    def parked(self, checks=(), **kw):
        return self.review_job(list(checks), isDraft=True, builder_ticks=3, **kw)

    def test_175f4879_a_parked_draft_without_a_run_is_marked_ready_once_per_head(self):
        jid = self.parked([check("${{ matrix.check }}", "SKIPPED")])
        self.run_for(300)
        self.assertEqual(self.readied(), [["pr", "ready", URL]])
        self.assertEqual(len([n for n in self.notes(jid) if "marked ready" in n]), 1)
        self.gh.views[URL]["isDraft"] = True
        self.run_for(300)
        self.assertEqual(len(self.readied()), 1)
        self.gh.views[URL].update(isDraft=True, headRefOid=NEW)
        self.run_for(300)
        self.assertEqual(len(self.readied()), 2)

    def test_175f4879_left_alone_where_it_ran_or_drafts_are_tested_or_auto_merge_is_armed(self):
        self.parked(PENDING)
        self.run_for(200)
        self.gh.views[URL]["statusCheckRollup"] = GREEN
        self.run_for(200)
        self.gh.views[URL].update(statusCheckRollup=[], autoMergeRequest={"mergeMethod": "SQUASH"})
        self.run_for(200)
        self.gh.views[URL]["autoMergeRequest"], self.gh.repo.greenlight = None, ON_DRAFTS
        self.L.gh_rules.clear()
        self.run_for(200)
        self.assertEqual(self.readied(), [])

    def test_175f4879_a_running_builders_draft_is_left_alone(self):
        self.review_job([], isDraft=True, builder_ticks=10 ** 6)
        self.run_for(300)
        self.assertEqual(self.readied(), [])

    def test_175f4879_a_parked_plan_job_is_marked_ready_then_merged_on_green(self):
        jid = self.parked()
        self.w.jobs[jid]["drive"] = "plan"
        self.run_for(300)
        self.assertEqual((self.readied(), self.gh.writes()), ([["pr", "ready", URL]], []))
        self.gh.views[URL]["statusCheckRollup"] = GREEN
        self.run_for(300)
        self.assertEqual([c[1] for c in self.gh.writes()],
                         [["pr", "merge", URL, "--squash", "--match-head-commit", LHEAD]])


class MarkerTest(ReadyCase):
    def test_175f4879_the_marker_is_read_on_the_base_branch_once_and_not_from_comments(self):
        reads = ci.Reads(self.repo)
        self.assertEqual([reads.waits_for_ready("me/app", "main") for _ in range(3)], [True] * 3)
        self.assertEqual(self.repo.reads, ["repos/me/app/contents/.github/workflows/greenlight.yml?ref=main"])
        for text, want in ((ON_DRAFTS, False), (None, False), (False, None)):
            self.repo.greenlight = text
            self.assertIs(ci.Reads(self.repo).waits_for_ready("me/app", "main"), want)
