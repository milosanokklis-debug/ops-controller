"""A job with several PRs is done only when every one is merged, or dropped with a reason: the replay of job 79d05d29
(two reported PRs, the first merged, the second in conflict), the listener's own completes, `opsctl job done` and
`opsctl job pr-drop`. Stubbed gh and the in-memory hub; no live services."""
import json
import subprocess
import unittest
from unittest import mock

from opsctl.hub import CliHub, HubError
from tests.fakes import FakeHandle
from tests.test_ci_watch import GREEN, HEAD
from tests.test_merge import URL, URL2, MergeCase
from tests.test_multirepo import A, B, JobCase

THIRD = "https://github.com/me/lib/pull/9"


class TwoPrCase(MergeCase):
    def row(self, jid, url, state, **kw):
        return dict({"url": url, "state": state, "headRefName": "ops/%s" % jid, "isCrossRepository": False,
                     "headRefOid": HEAD, "mergedAt": "2026-11-29T10:00:00Z" if state == "MERGED" else None}, **kw)

    def hub_calls(self):
        return [c[0] for c in self.hub.calls]


class ReplayTest(TwoPrCase):
    """Job 79d05d29: both PRs reported, the Builder still running."""

    def two_prs(self, ticks=10 ** 6, rc=1, **second):
        self.w.multi_repo = True
        jid = self.review_job(GREEN, builder_ticks=ticks, rc=rc)
        self.w.jobs[jid]["related_repos"] = ["me/lib"]
        self.hub.progress(jid, "PRs open", pr_urls=[URL, URL2])
        self.gh.views[URL2] = dict(self.gh.views[URL], **second)
        return jid

    def held(self, jid):
        j = self.w.jobs[jid]
        self.assertEqual((j["state"], j["holder"]), ("review", "d1"))
        self.assertIn(jid, self.L.slots)
        self.assertEqual(self.queue(), [])

    def test_the_first_merge_keeps_the_job_its_builder_and_its_slot(self):
        jid = self.two_prs(mergeable="CONFLICTING")
        self.merge()
        self.w.webhook_merged(URL)
        self.run_for(300)
        self.held(jid)
        self.assertEqual(self.L.slots[jid]["state"], "running")
        self.assertEqual(len(self.launcher.launched), 1)
        self.assertNotIn("complete", self.hub_calls())
        self.merge(URL2)
        self.run_for(120)
        self.assertEqual(self.state(jid), "done")
        self.assertEqual(self.w.merged_sent, [[URL, URL2]])

    def test_a_hub_before_v3_97_is_not_told_done_early_either(self):
        self.w.multi_pr = False
        jid = self.two_prs(mergeable="CONFLICTING")
        self.merge()
        self.run_for(300)
        self.held(jid)
        self.merge(URL2)
        self.run_for(120)
        self.assertEqual(self.state(jid), "done")

    def test_an_open_pr_nobody_reported_holds_done_and_is_recorded_once(self):
        jid = self.two_prs()
        self.merge()
        self.merge(URL2)
        self.gh.listed = [self.row(jid, THIRD, "OPEN")]
        self.gh.views[THIRD] = dict(self.gh.views[URL], state="OPEN", mergedAt=None)
        self.run_for(300)
        self.held(jid)
        self.assertEqual(self.w.jobs[jid]["pr_urls"], [URL, URL2, THIRD])
        self.assertEqual(len([t for t in self.texts(jid) if THIRD in t]), 1, self.texts(jid))
        self.qa_pass(jid, THIRD)
        self.merge(THIRD)
        self.run_for(120)
        self.assertEqual(self.state(jid), "done")

    def test_an_unreported_open_pr_is_recorded_later_when_the_hub_was_down(self):
        jid = self.two_prs()
        self.merge()
        self.merge(URL2)
        self.gh.listed = [self.row(jid, THIRD, "OPEN")]
        self.gh.views[THIRD] = dict(self.gh.views[URL], state="OPEN", mergedAt=None)
        real, refused = self.hub.progress, []

        def progress(job_id, text, **kw):
            if THIRD in text and not refused:
                refused.append(text)
                raise HubError("http_503", 503)
            return real(job_id, text, **kw)
        self.hub.progress = progress
        self.run_for(300)
        self.assertEqual(len(refused), 1)
        self.assertEqual(self.w.jobs[jid]["pr_urls"], [URL, URL2, THIRD])
        self.assertEqual(len([t for t in self.texts(jid) if THIRD in t]), 1, self.texts(jid))

    def test_another_devices_job_with_an_unreported_open_pr_is_noted_hourly_at_most(self):
        jid = self.two_prs()
        self.L.slots.pop(jid)
        self.L.handles.pop(jid)
        self.w.jobs[jid]["holder"] = "d2"
        self.merge()
        self.merge(URL2)
        self.gh.listed = [self.row(jid, THIRD, "OPEN")]
        self.run_for(3000)
        self.assertEqual(len([c for c in self.hub.calls if c[0] == "progress" and THIRD in str(c)]), 1)
        self.assertEqual(self.state(jid), "review")

    def test_an_unreported_open_pr_holds_done_on_a_hub_before_v3_97_too(self):
        self.w.multi_pr = False
        jid = self.two_prs()
        self.merge()
        self.merge(URL2)
        self.gh.listed = [self.row(jid, THIRD, "OPEN")]
        self.gh.views[THIRD] = dict(self.gh.views[URL], state="OPEN", mergedAt=None)
        self.run_for(300)
        self.held(jid)

    def test_unreported_prs_of_another_branch_or_closed_ones_do_not_hold_it(self):
        jid = self.two_prs()
        self.merge()
        self.merge(URL2)
        self.gh.listed = [self.row(jid, THIRD, "OPEN", headRefName="feature"), self.row(jid, THIRD, "CLOSED"),
                          self.row(jid, THIRD, "OPEN", isCrossRepository=True)]
        self.run_for(120)
        self.assertEqual(self.state(jid), "done")

    def test_a_failed_list_holds_done(self):
        jid = self.two_prs()
        self.merge()
        self.merge(URL2)
        self.gh.listed = "nonsense"
        self.run_for(120)
        self.held(jid)

    def test_a_closed_pr_holds_done_until_it_is_dropped_with_a_reason(self):
        jid = self.two_prs(ticks=20)
        self.merge()
        self.gh.views[URL2].update(state="CLOSED", mergedAt=None)
        self.run_for(300)
        self.held(jid)
        self.hub.settle_pr(jid, URL2, "dropped", "moved to the first PR")
        self.hub.progress(jid, "PR dropped: %s (moved to the first PR)" % URL2)
        self.run_for(120)
        self.assertEqual(self.state(jid), "done")
        self.assertEqual(self.w.merged_sent[-1], [URL])

    def test_a_drop_note_alone_does_not_settle_a_pr(self):
        jid = self.two_prs(ticks=20)
        self.merge()
        self.gh.views[URL2].update(state="CLOSED", mergedAt=None)
        self.hub.progress(jid, "PR dropped: %s (never told the hub)" % URL2)
        self.run_for(300)
        self.held(jid)

    def helpmee_without_the_gate(self, jid):
        self.held(jid)
        flags = [f for f in self.w.flags if f["job_id"] == jid and f["kind"] == "helpmee"]
        self.assertEqual(len(flags), 1)
        self.assertIn("job merged without", flags[0]["reason"])
        self.assertIn(URL2, flags[0]["reason"])

    def test_a_drop_note_does_not_excuse_a_merged_pr_from_the_gate(self):
        jid = self.two_prs(ticks=20, headRefOid="b" * 40)
        self.hub.progress(jid, "PR dropped: %s (a note anyone could post)" % URL2)
        self.merge()
        self.merge(URL2)
        self.run_for(300)
        self.helpmee_without_the_gate(jid)

    def test_a_drop_note_does_not_excuse_an_unreported_merged_pr_from_the_gate(self):
        jid = self.two_prs(ticks=20)
        self.w.jobs[jid]["pr_urls"] = [URL]
        self.gh.listed = [self.row(jid, URL2, "MERGED", headRefOid="b" * 40)]
        self.hub.progress(jid, "PR dropped: %s (a note anyone could post)" % URL2)
        self.merge()
        self.run_for(300)
        self.helpmee_without_the_gate(jid)

    def test_a_pr_dropped_then_reopened_holds_done_and_needs_the_gate_once_merged(self):
        jid = self.two_prs(ticks=20, headRefOid="b" * 40)
        self.gh.views[URL2].update(state="CLOSED", mergedAt=None)
        self.hub.settle_pr(jid, URL2, "dropped", "not needed")
        self.hub.progress(jid, "PR dropped: %s (not needed)" % URL2)
        self.gh.views[URL2].update(state="OPEN")
        self.merge()
        self.run_for(120)
        self.assertEqual(self.state(jid), "review")
        self.merge(URL2)
        self.run_for(300)
        self.helpmee_without_the_gate(jid)

    def test_a_dropped_pr_gh_cannot_read_holds_done(self):
        jid = self.two_prs(ticks=20)
        self.hub.settle_pr(jid, URL2, "dropped", "not needed")
        self.hub.progress(jid, "PR dropped: %s (not needed)" % URL2)
        del self.gh.views[URL2]
        self.merge()
        self.run_for(300)
        self.held(jid)

    def test_a_single_pr_job_is_completed_as_before(self):
        jid = self.review_job(GREEN)
        self.merge()
        self.run_for(120)
        self.assertEqual(self.state(jid), "done")
        self.assertEqual(self.w.merged_sent, [None])
        self.assertEqual([a for _, a in self.gh.calls if a[:2] == ["pr", "list"]], [])


class BuilderExitTest(TwoPrCase):
    """The same rules when the Builder exits rc 0 with the job still building."""

    def exited(self, second_state, listed=(), **second):
        self.w.multi_repo = True
        jid = self.approved(related_repos=["me/lib"])
        self.launcher.add(FakeHandle(ticks=20, rc=0, pid=905))
        self.run_for(5)
        self.hub.progress(jid, "PRs open", pr_url=URL, pr_urls=[URL, URL2])
        view = {"state": "MERGED", "mergedAt": "2026-11-29T10:00:00Z", "headRefName": "ops/%s" % jid, "headRefOid": HEAD,
                "baseRefName": "main", "isCrossRepository": False, "mergeable": "MERGEABLE", "statusCheckRollup": GREEN}
        self.gh.views[URL] = view
        self.gh.views[URL2] = dict(view, state=second_state, **second)
        self.gh.listed = [self.row(jid, u, s) for u, s in listed]
        self.run_for(60)
        return jid

    def test_every_pr_merged_ends_the_job(self):
        jid = self.exited("MERGED")
        self.assertEqual(self.state(jid), "done")
        self.assertEqual((self.w.jobs[jid]["pr_url"], self.w.merged_sent), (URL, [[URL, URL2]]))

    def test_an_open_second_pr_keeps_it_building(self):
        self.assertEqual(self.state(self.exited("OPEN", mergedAt=None)), "building")

    def test_a_recorded_pr_on_another_branch_counts_as_not_finished(self):
        self.assertEqual(self.state(self.exited("OPEN", mergedAt=None, headRefName="feature")), "building")

    def test_a_recorded_pr_merged_from_another_branch_does_not_finish_it(self):
        self.assertEqual(self.state(self.exited("MERGED", headRefName="feature")), "building")

    def test_an_unreported_open_pr_keeps_it_building(self):
        self.assertEqual(self.state(self.exited("MERGED", listed=[(THIRD, "OPEN")])), "building")


class DoneTest(JobCase):
    def setUp(self):
        super().setUp()
        self.w.multi_repo = True
        self.run_("builder", "review", "--pr", A, "--pr", B)

    def state(self):
        return self.w.jobs[self.jid]["state"]

    def test_done_with_one_pr_named_still_checks_the_recorded_one(self):
        self.states = {A: "MERGED", B: "OPEN"}
        rc, out = self.run_("builder", "done", "--pr", A)
        self.assertEqual((rc, self.state()), (1, "review"), out)
        self.assertIn(B, out)
        self.states[B] = "MERGED"
        rc, out = self.run_("builder", "done", "--pr", A)
        self.assertEqual((rc, self.state()), (0, "done"), out)
        self.assertEqual(self.w.merged_sent, [[A, B]])

    def test_an_open_pr_nobody_reported_on_the_jobs_branch_holds_done(self):
        extra = "https://github.com/me/site/pull/7"
        self.states = {A: "MERGED", B: "MERGED", extra: "OPEN"}
        rc, out = self.run_("builder", "done", "--pr", A, "--pr", B)
        self.assertEqual((rc, self.state()), (1, "review"), out)
        self.assertIn(extra, out)
        self.states[extra] = "MERGED"
        rc, out = self.run_("builder", "done", "--pr", A, "--pr", B)
        self.assertEqual((rc, self.state()), (0, "done"), out)
        self.assertEqual(self.w.merged_sent, [[A, B, extra]])

    def test_done_keeps_the_primary_pr_whatever_the_order(self):
        self.states = {A: "MERGED", B: "MERGED"}
        rc, out = self.run_("builder", "done", "--pr", B, "--pr", A)
        self.assertEqual((rc, self.w.jobs[self.jid]["pr_url"]), (0, A), out)

    def test_a_closed_pr_is_not_done_and_the_text_names_pr_drop(self):
        self.states = {A: "MERGED", B: "CLOSED"}
        rc, out = self.run_("builder", "done", "--pr", A)
        self.assertEqual((rc, self.state()), (1, "review"), out)
        self.assertIn("opsctl job pr-drop --pr %s --reason" % B, out)
        rc, out = self.run_("builder", "pr-drop", "--pr", B, "--reason", "not needed any more")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.settled[self.jid, B], "not needed any more")
        rc, out = self.run_("builder", "done", "--pr", A)
        self.assertEqual((rc, self.state()), (0, "done"), out)

    def test_a_dropped_pr_named_in_done_does_not_hold_it(self):
        self.states = {A: "MERGED", B: "CLOSED"}
        self.run_("builder", "pr-drop", "--pr", B, "--reason", "not needed any more")
        rc, out = self.run_("builder", "done", "--pr", B, "--pr", A)
        self.assertEqual((rc, self.state()), (0, "done"), out)

    def test_a_drop_note_excuses_only_a_pr_github_shows_closed(self):
        self.hub.progress(self.jid, "PR dropped: %s (a note anyone could post)" % B)
        self.states = {A: "MERGED", B: "OPEN"}
        rc, out = self.run_("builder", "done", "--pr", A)
        self.assertEqual((rc, self.state()), (1, "review"), out)
        self.assertIn("%s (OPEN)" % B, out)
        self.states[B] = "MERGED"
        rc, out = self.run_("builder", "done", "--pr", A)
        self.assertEqual((rc, self.state()), (0, "done"), out)
        self.assertEqual(self.w.merged_sent, [[A, B]])

    def test_progress_may_not_be_written_as_a_drop(self):
        for text in ("PR dropped: %s (not needed)" % B, "  pr dropped: %s (x)" % B):
            rc, out = self.run_("builder", "progress", "--text", text)
            self.assertEqual(rc, 2, out)
            self.assertIn("opsctl job pr-drop", out)
        self.assertFalse([p for p in self.w.progress if "dropped" in p["text"]])

    def test_a_pr_only_the_hub_knows_is_named_when_done_is_refused(self):
        self.states = {A: "MERGED", B: "MERGED"}
        real = self.w.prs
        self.w.prs = lambda j: real(j) + [THIRD]
        rc, out = self.run_("builder", "done", "--pr", A)
        self.assertEqual((rc, self.state()), (1, "review"), out)
        self.assertIn(THIRD, out)

    def test_pr_drop_only_for_a_pr_github_shows_closed(self):
        for st in ("OPEN", "MERGED"):
            self.states = {B: st}
            rc, out = self.run_("builder", "pr-drop", "--pr", B, "--reason", "r")
            self.assertEqual(rc, 2, out)
            self.assertIn(st, out)
        self.assertEqual(self.w.settled, {})

    def test_pr_drop_is_for_the_builder_and_devops(self):
        self.states = {B: "CLOSED"}
        self.assertEqual(self.run_("qa-kevin", "pr-drop", "--pr", B, "--reason", "r")[0], 2)
        self.assertEqual(self.run_("devops", "pr-drop", "--pr", B, "--reason", "r")[0], 0)

    def test_pr_drop_of_a_pr_that_is_not_the_jobs_is_refused(self):
        self.states = {THIRD: "CLOSED"}
        rc, out = self.run_("builder", "pr-drop", "--pr", THIRD, "--reason", "r")
        self.assertEqual(rc, 2, out)
        self.assertEqual(self.w.settled, {})

    def test_pr_drop_on_a_hub_before_v3_97_is_noted_and_lets_done_through(self):
        self.w.multi_pr = False
        self.states = {A: "MERGED", B: "CLOSED"}
        rc, out = self.run_("builder", "pr-drop", "--pr", B, "--reason", "not needed")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.run_("builder", "done", "--pr", A)[0], 0)
        self.assertEqual(self.state(), "done")

    def drop_both(self, first=A, second=B):
        self.states.update({first: "CLOSED", second: "CLOSED"})
        for pr, why in ((first, "wrong approach"), (second, "moved (to the next job)")):
            rc, out = self.run_("builder", "pr-drop", "--pr", pr, "--reason", why)
            self.assertEqual(rc, 0, out)

    def held_naming(self, pr, *absent):
        rc, out = self.run_("builder", "done", "--pr", A)
        self.assertEqual((rc, self.state()), (1, "review"), out)
        self.assertIn(pr, out)
        for other in absent:
            self.assertNotIn(other, out)

    def test_65fda917_every_pr_dropped_ends_done_with_the_reasons(self):
        for named in (A, B):
            with self.subTest(named):
                self.setUp()
                self.drop_both()
                rc, out = self.run_("builder", "done", "--pr", named)
                self.assertEqual((rc, self.state()), (0, "done"), out)
                note = self.w.jobs[self.jid]["note"]
                self.assertTrue(note.startswith("no PR merged; dropped: "), note)
                self.assertEqual(sorted(note[len("no PR merged; dropped: "):].split("; ")),
                                 ["%s (wrong approach)" % A, "%s (moved (to the next job))" % B])
                self.assertIn(note, out)
                self.assertEqual(self.w.merged_sent, [None])

    def test_65fda917_the_newest_drop_reason_wins(self):
        self.drop_both()
        self.run_("builder", "pr-drop", "--pr", A, "--reason", "second thoughts")
        self.assertEqual(self.run_("builder", "done", "--pr", A)[0], 0)
        self.assertIn("%s (second thoughts)" % A, self.w.jobs[self.jid]["note"])
        self.assertNotIn("wrong approach", self.w.jobs[self.jid]["note"])

    def test_65fda917_a_closed_pr_without_a_drop_still_holds_it(self):
        self.states = {A: "CLOSED", B: "CLOSED"}
        self.run_("builder", "pr-drop", "--pr", A, "--reason", "not needed")
        self.held_naming(B, A)

    def test_65fda917_an_unreported_open_pr_holds_it_in_a_one_repo_job_too(self):
        second, extra = "https://github.com/me/app/pull/91", "https://github.com/me/app/pull/92"
        for related, last in ((["me/site"], B), ([], second)):
            with self.subTest(related):
                self.setUp()
                self.w.jobs[self.jid].update(related_repos=related, pr_urls=[A, last])
                self.drop_both(A, last)
                self.states[extra] = "OPEN"
                self.held_naming(extra, A, last)
                self.states[extra] = "MERGED"
                rc, out = self.run_("builder", "done", "--pr", A)
                self.assertEqual((rc, self.state()), (0, "done"), out)
                self.assertEqual(self.w.merged_sent, [[extra]])

    def test_65fda917_a_pr_reopened_after_its_drop_holds_it(self):
        self.drop_both()
        self.states[B] = "OPEN"
        self.held_naming("%s (OPEN)" % B, A)

    def test_65fda917_a_dropped_pr_gh_cannot_read_holds_it(self):
        self.drop_both()
        real = self.gh
        self.gh = lambda argv: (1, "HTTP 404") if argv[:3] == ["pr", "view", B] else real(argv)
        self.held_naming("%s (gh failed)" % B, A)

    def test_65fda917_the_hubs_refusal_is_told(self):
        self.drop_both()
        self.w.settled.pop((self.jid, B))
        self.held_naming("the hub refused done")

    def test_65fda917_a_one_pr_job_with_its_pr_dropped_stays_as_it_was(self):
        self.w.jobs[self.jid].update(pr_urls=[A], related_repos=[])
        self.states = {A: "CLOSED"}
        self.run_("builder", "pr-drop", "--pr", A, "--reason", "not needed")
        self.held_naming("%s (CLOSED)" % A)


class HubClientTest(unittest.TestCase):
    def client(self, answers):
        """A CliHub whose ops-hub CLI gives these (status, body) answers, and the bodies it was sent."""
        sent = []

        def run(argv, **kw):
            sent.append(json.loads(argv[-1]))
            status, body = answers.pop(0)
            return subprocess.CompletedProcess(argv, 0, json.dumps(body), "%d\n" % status)
        p = mock.patch("opsctl.hub.subprocess.run", run)
        p.start()
        self.addCleanup(p.stop)
        return CliHub(env={}), sent

    def test_complete_without_merged_prs_after_an_old_hubs_422(self):
        hub, sent = self.client([(422, {"error": "bad_body"}), (200, {})])
        self.assertTrue(hub.complete("j1", "done", pr_url=A, merged_prs=[A, B]))
        self.assertEqual(sent, [{"result": "done", "pr_url": A, "merged_prs": [A, B]}, {"result": "done", "pr_url": A}])

    def test_an_agents_refused_complete_says_why(self):
        hub, _ = self.client([(409, {"error": "prs_open", "detail": "%s not merged" % B})])
        with self.assertRaises(HubError) as e:
            hub.complete("j1", "done")
        self.assertIn(B, str(e.exception))


if __name__ == "__main__":
    unittest.main()
