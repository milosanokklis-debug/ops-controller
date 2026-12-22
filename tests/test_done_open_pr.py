"""The safety net for a done job that still has an open PR: every 10 minutes the listener reads the lane's unfinished
PRs, settles what GitHub shows merged or closed, and puts one job a pass back in the queue. Stubbed gh and the in-memory hub; no live services."""
import unittest
from unittest import mock

from opsctl import qa
from opsctl.hub import CliHub, HubError
from tests.fakes import FakeHandle, FakeLauncher
from tests.test_ci_watch import GREEN, HEAD
from tests.test_listener import SIDS
from tests.test_merge import URL, URL2
from tests.test_multi_pr_done import TwoPrCase

DAY = 86400
LONG = 10 ** 6


class DoneCase(TwoPrCase):
    def pr(self, state="OPEN", **kw):
        return dict({"state": state, "headRefName": "ops/x", "headRefOid": HEAD, "baseRefName": "main",
                     "isCrossRepository": False, "mergeable": "CONFLICTING", "statusCheckRollup": GREEN,
                     "mergedAt": "2026-11-29T10:00:00Z" if state == "MERGED" else None}, **kw)

    def half_done(self, state="OPEN", days=1, url=URL2):
        """Job 79d05d29's end state: done, URL merged, the second PR as gh shows it."""
        jid = self.approved()
        self.w.jobs[jid].update(state="done", holder="d1", related_repos=["me/lib"], pr_url=URL, pr_urls=[URL, url])
        self.w.settled[jid, URL] = "merged"
        self.w.done_at[jid] = self.w.now - days * DAY
        self.gh.views[url] = self.pr(state)
        return jid

    def calls(self, name, hub=None):
        return [c for c in (hub or self.hub).calls if c[0] == name]

    def nothing_starts(self, jid):
        self.assertEqual((self.state(jid), self.launcher.launched), ("done", []))


class ReopenTest(DoneCase):
    def test_two_devices_start_one_builder(self):
        jid = self.half_done()
        d2, other = self.w.device("d2", "personal"), FakeLauncher()
        L2 = self.make(launcher=other, state_dir=self.sd + "-2", hub=d2)
        for launcher in (self.launcher, other):
            launcher.add(FakeHandle(ticks=LONG, pid=901))
        for t in range(int(self.w.now), int(self.w.now) + 900):
            self.w.tick(t)
            self.L.tick(t)
            L2.tick(t)
        self.assertEqual((self.state(jid), self.w.reopens), ("building", {jid: 1}))
        self.assertEqual(len(self.launcher.launched) + len(other.launched), 1)

    def test_two_devices_that_read_the_list_together_reopen_it_once(self):
        jid = self.half_done()
        d2 = self.w.device("d2", "personal")
        rows = self.hub.unfinished_prs()
        for hub in (self.hub, d2):
            hub.unfinished_prs = lambda: rows
        L2 = self.make(state_dir=self.sd + "-2", hub=d2)
        self.L._done_open_prs(self.w.now)
        L2._done_open_prs(self.w.now)
        self.assertEqual((self.state(jid), self.w.reopens), ("approved", {jid: 1}))
        self.assertTrue(any("not reopened" in m for m in self.logs), self.logs)

    def test_the_reopened_job_takes_the_claim_path_with_its_old_session_and_worktree(self):
        jid = self.half_done()
        old = "0f0e0d0c-0b0a-4908-8706-050403020100"
        self.w.jobs[jid]["session_ref"] = old
        self.hub.progress(jid, "builder started on me@pc (session %s)" % old)
        self.L = self.make(device="me@pc")
        self.launcher.add(FakeHandle(ticks=LONG, pid=901))
        self.run_for(60)
        (c, _), = self.launcher.launched
        self.assertEqual((self.state(jid), c.argv[c.argv.index("--resume") + 1]), ("building", old))
        self.assertEqual(self.prepared, [(jid, "builder")])
        self.assertIn(jid, self.L.slots[jid]["cwd"])

    def test_without_the_old_session_it_starts_fresh(self):
        jid = self.half_done()
        self.w.jobs[jid]["session_ref"] = "0f0e0d0c-0b0a-4908-8706-050403020100"
        self.launcher.add(FakeHandle(ticks=LONG, pid=901))
        self.run_for(60)
        self.assertEqual(self.flag_of(self.argv(), "--session-id"), SIDS[0])
        self.assertEqual(self.state(jid), "building")

    def test_one_job_a_pass(self):
        third = "https://github.com/me/lib/pull/9"
        jobs = [self.half_done(), self.half_done(url=third)]
        self.L._done_open_prs(self.w.now)
        self.assertEqual(sorted(self.state(j) for j in jobs), ["approved", "done"])
        self.L._done_open_prs(self.w.now + 600)
        self.assertEqual([self.state(j) for j in jobs], ["approved", "approved"])

    def test_a_refused_job_does_not_stop_the_next_one_and_is_asked_every_6_hours(self):
        third = "https://github.com/me/lib/pull/9"
        self.half_done()
        other = self.half_done(url=third)
        self.w.jobs[self.approved()].update(state="awaiting_approval", prompt="finish %s" % URL2)
        self.L._done_open_prs(self.w.now)
        self.assertEqual(self.state(other), "approved")
        for i in range(1, 36):
            self.L._done_open_prs(self.w.now + 600 * i)
        self.assertEqual(len(self.calls("reopen_job")), 2)
        self.L._done_open_prs(self.w.now + 21600)
        self.assertEqual(len(self.calls("reopen_job")), 3)

    def test_after_two_reopens_devops_gets_it(self):
        jid = self.half_done()
        self.w.reopens[jid] = 2
        self.L._done_open_prs(self.w.now)
        self.assertEqual((self.state(jid), len(self.flags(jid, "devops"))), ("review", 1))


class NobodyHoldsItTest(DoneCase):
    """Reopened to review for Devops: no device holds the job, and Devops clears its flag after each try."""

    def parked(self, **second):
        jid = self.half_done()
        self.gh.views.update({URL: self.pr("MERGED", headRefName="ops/%s" % jid),
                              URL2: self.pr(headRefName="ops/%s" % jid, **second)})
        self.w.reopens[jid] = 2
        self.next_devops_run()
        self.run_for(1)
        self.assertEqual((self.state(jid), self.w.jobs[jid]["lease_expires_at"]), ("review", None))
        return jid

    def next_devops_run(self):
        self.devops = FakeHandle(ticks=LONG, pid=950)
        self.launcher.add(self.devops)

    def active(self, jid, kind):
        return [f for f in self.flags(jid, kind) if f["cleared_at"] is None]

    def devops_clears(self, jid):
        self.assertEqual(len(self.active(jid, "devops")), 1)
        self.run_for(5)
        self.hub.clear_flag(jid, "devops")
        self.devops.killed = True
        self.next_devops_run()

    def to_the_owner(self, jid, tries=3):
        for _ in range(tries):
            self.devops_clears(jid)
            self.run_for(1000)
        self.assertEqual(self.active(jid, "devops"), [])
        (f,) = self.active(jid, "helpmee")
        self.assertIn("Devops ended its tries with a PR still not settled: %s" % URL2, f["reason"])

    def test_devops_gets_it_twice_more_then_the_owner(self):
        for second in ({"mergeable": "CONFLICTING"}, {"mergeable": "MERGEABLE"}):
            with self.subTest(second):
                self.setUp()
                jid = self.parked(**second)
                self.to_the_owner(jid)
                self.assertEqual(len(self.flags(jid, "devops")), 3)
                self.assertEqual((self.state(jid), self.w.reopens[jid], len(self.calls("reopen_job"))), ("review", 3, 1))
                self.run_for(4000)
                self.assertEqual(len(self.flags(jid, "helpmee")), 1)

    def test_an_auto_merge_that_cannot_happen_or_an_old_qa_request_does_not_strand_it(self):
        for name in ("auto-merge", "qa request"):
            with self.subTest(name):
                self.setUp()
                jid = self.parked(**({"autoMergeRequest": {"enabledAt": "x"}} if name == "auto-merge" else {}))
                if name == "qa request":
                    self.w.progress.append({"job_id": jid, "at": self.w.now, "text": qa.request_entry(URL2, HEAD)})
                self.to_the_owner(jid)

    def test_a_pr_this_device_does_not_see_does_not_strand_it_either(self):
        def hidden(jid):
            self.w.pr_rows[jid] = [URL.replace("80", "81")]  # an earlier, longer pr_urls list had it

        def unreported(jid):
            self.gh.listed = [self.row(jid, URL2.replace("5", "9"), "OPEN")]

        def one_pr(jid):
            self.w.jobs[jid]["pr_urls"] = [URL]
            self.w.pr_rows[jid] = [URL2]

        for change in (hidden, unreported, one_pr):
            with self.subTest(change.__name__):
                self.setUp()
                jid = self.parked()
                self.merge(URL2)
                change(jid)
                for _ in range(3):
                    self.devops_clears(jid)
                    self.run_for(1000)
                (f,) = self.active(jid, "helpmee")
                self.assertIn("Devops ended its tries", f["reason"])
                self.assertIn(URL, f["reason"])

    def test_it_is_done_when_devops_merged_the_last_pr_and_no_webhook_came(self):
        def one_pr(jid):
            self.w.jobs[jid].update(pr_url=URL2, pr_urls=[URL2])

        def other_branch(jid):
            self.gh.views[URL2]["headRefName"] = "devops/fix"

        def listed_on_the_branch(jid):
            self.w.jobs[jid]["pr_urls"] = [URL]
            self.w.pr_rows[jid] = [URL2]
            self.gh.listed = [self.row(jid, URL2, "MERGED")]

        for change in (one_pr, other_branch, listed_on_the_branch):
            with self.subTest(change.__name__):
                self.setUp()
                jid = self.parked()
                self.merge(URL2)
                change(jid)
                self.devops_clears(jid)
                self.run_for(1000)
                self.assertEqual((self.state(jid), self.w.settled.get((jid, URL2))), ("done", "merged"))
                self.assertEqual((len(self.flags(jid, "devops")), self.flags(jid, "helpmee")), (1, []))

    def test_a_merged_pr_of_another_branch_is_not_settled_while_a_device_holds_the_job(self):
        jid = self.parked()
        self.merge(URL2)
        self.gh.views[URL2]["headRefName"] = "devops/fix"
        self.w.jobs[jid].update(holder="d2", lease_expires_at=self.w.now - 5000)
        self.devops_clears(jid)
        self.run_for(1000)
        self.assertEqual((self.state(jid), (jid, URL2) in self.w.settled), ("review", False))

    def test_a_cleared_flag_leaves_15_minutes_for_the_checks_and_the_merge(self):
        jid = self.parked()
        self.devops_clears(jid)
        self.run_for(800)
        self.assertEqual(self.active(jid, "devops"), [])
        self.merge(URL2)
        self.run_for(300)
        self.assertEqual((self.state(jid), len(self.flags(jid, "devops"))), ("done", 1))

    def test_it_starts_again_when_the_owner_cleared_the_helpmee_with_the_pr_still_open(self):
        jid = self.parked()
        self.to_the_owner(jid)
        self.w._clear_flag(jid, "helpmee", "person:owner")
        self.run_for(1000)
        self.to_the_owner(jid, tries=2)

    def test_a_flag_the_hub_did_not_take_is_not_counted(self):
        jid = self.parked()
        self.devops_clears(jid)
        real = self.hub.set_flag
        self.hub.set_flag = mock.Mock(side_effect=HubError("http_503", 503))
        self.run_for(2000)
        self.assertGreater(self.hub.set_flag.call_count, 2)
        self.hub.set_flag = real
        self.run_for(200)
        self.assertEqual((len(self.active(jid, "devops")), self.flags(jid, "helpmee")), (1, []))


class SettleTest(DoneCase):
    def test_a_merged_pr_is_settled_and_nothing_starts(self):
        jid = self.half_done("MERGED")
        self.run_for(700)
        self.assertEqual(self.w.settled[jid, URL2], "merged")
        self.nothing_starts(jid)

    def test_a_closed_pr_is_settled_as_dropped_and_nothing_starts(self):
        jid = self.half_done("CLOSED")
        self.run_for(700)
        self.assertEqual(self.w.settled[jid, URL2], "closed on GitHub after the job was done")
        self.nothing_starts(jid)

    def test_a_job_done_over_14_days_ago_is_left_done_with_the_reason_recorded_and_logged(self):
        jid = self.half_done(days=15)
        self.run_for(700)
        self.assertIn("more than 14 days ago", self.w.settled[jid, URL2])
        self.assertTrue(any(URL2 in m and "14 days" in m for m in self.logs), self.logs)
        self.nothing_starts(jid)

    def test_an_unreadable_pr_changes_nothing(self):
        jid = self.half_done(days=15)
        self.gh.fail = True
        self.run_for(700)
        self.assertNotIn((jid, URL2), self.w.settled)
        self.nothing_starts(jid)


    def test_a_slow_gh_ends_the_pass_and_the_rest_waits_for_the_next(self):
        jobs = [self.half_done("MERGED", url="https://github.com/me/lib/pull/%d" % n) for n in (21, 22, 23)]
        clock = iter(range(0, 10 ** 4, 40))
        with mock.patch("opsctl.listen.recover.time.monotonic", lambda: next(clock)):
            self.L._done_open_prs(self.w.now)
        self.assertEqual(len([k for k in self.w.settled if k[0] in jobs]), 4)  # each job's first PR, and one more
        self.L._done_open_prs(self.w.now + 600)
        self.assertEqual(len([k for k in self.w.settled if k[0] in jobs]), 6)


class LeftAloneTest(DoneCase):
    def test_a_held_job_79d05d29_starts_nothing(self):
        jid = self.half_done()
        self.w.jobs[jid]["reopen_hold"] = "finished by job 9531b3d0"
        self.run_for(700)
        self.nothing_starts(jid)
        self.assertEqual((self.calls("reopen_job"), self.calls("settle_pr")), ([], []))

    def test_a_pr_another_open_job_has_starts_nothing(self):
        jid = self.half_done()
        self.w.jobs[self.approved()].update(state="awaiting_approval", prompt="finish %s" % URL2)
        self.run_for(700)
        self.nothing_starts(jid)

    def test_a_second_pass_within_ten_minutes_makes_no_call(self):
        self.half_done("CLOSED")
        self.run_for(590)
        self.assertEqual((len(self.calls("unfinished_prs")), len(self.gh.views_of(URL2))), (1, 1))
        self.run_for(20)
        self.assertEqual(len(self.calls("unfinished_prs")), 2)

    def test_a_hub_without_the_route_is_asked_once(self):
        self.w.multi_pr = False
        self.half_done()
        self.run_for(1900)
        self.assertEqual((len(self.calls("unfinished_prs")), self.gh.calls), (1, []))
        self.assertEqual(len([m for m in self.logs if "v3.98" in m]), 1, self.logs)

    def test_a_failing_hub_is_asked_again(self):
        self.w.hub_errors.add("unfinished_prs")
        jid = self.half_done("MERGED")
        self.run_for(60)
        self.w.hub_errors.clear()
        self.run_for(700)
        self.assertEqual(self.w.settled[jid, URL2], "merged")


class FlagTest(DoneCase):
    def test_a_flag_on_a_done_job_is_refused(self):
        jid = self.half_done()
        with self.assertRaises(HubError) as e:
            self.hub.set_flag(jid, "devops", "conflict")
        self.assertEqual((e.exception.status, e.exception.body["error"]), (409, "job_done"))


class CliHubTest(unittest.TestCase):
    def test_the_query(self):
        hub, seen = CliHub(cli="x", env={}), []
        hub._ok = lambda *a: (seen.append(a), (200, [{"url": URL2, "job_done_at": "2026-12-22T03:00:53.000Z"}]))[1]
        self.assertEqual(hub.unfinished_prs()[0]["url"], URL2)
        self.assertEqual(seen, [("GET", "/prs?unfinished=1")])

    def test_a_hub_that_ignores_the_query_is_too_old(self):
        hub = CliHub(cli="x", env={})
        hub._ok = lambda *a: (200, [{"url": URL2, "state": "open", "job_state": "review"}])
        with self.assertRaises(HubError) as e:
            hub.unfinished_prs()
        self.assertEqual(e.exception.status, 404)


if __name__ == "__main__":
    unittest.main()
