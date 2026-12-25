"""A review job with several PRs, one of them unmerged, whose Builder is gone: the listener relaunches the Builder at
most twice, naming each PR's state, then asks Devops (whose own limit ends with the owner). A job with one PR keeps
the CI watch's path. Stubbed gh and the in-memory hub; no live services."""
import io
import json
import os
import unittest

from opsctl import agents, qa, watchdog
from opsctl.hub import HubError
from tests.fakes import FakeHandle
from tests.test_ci_watch import GREEN, HEAD, PENDING, RED
from tests.test_merge import URL, URL2
from tests.test_multi_pr_done import TwoPrCase

LONG = 10 ** 6


class PartialCase(TwoPrCase):
    def two_prs(self, ticks=20, rc=1, merged=True, **second):
        self.w.multi_repo = True
        jid = self.review_job(GREEN, builder_ticks=ticks, rc=rc)
        self.w.jobs[jid]["related_repos"] = ["me/lib"]
        self.hub.progress(jid, "PRs open", pr_urls=[URL, URL2])
        self.gh.views[URL2] = dict(self.gh.views[URL], **dict({"mergeable": "CONFLICTING"}, **second))
        if merged:
            self.merge()
        return jid

    def builders(self):
        return [c for c, _ in self.launcher.launched if c.argv[c.argv.index("--agent") + 1] == "ops-builder"]

    def reopens(self):
        return [c for c in self.hub.calls if c[0] == "reopen_job"]


class RelaunchTest(PartialCase):
    def test_a_gone_builder_is_relaunched_once_with_every_pr_in_its_note(self):
        jid = self.two_prs()
        self.launcher.add(FakeHandle(ticks=LONG, pid=901))
        self.run_for(600)
        self.assertEqual(len(self.builders()), 2)
        self.assertEqual((self.L.slots[jid]["state"], self.state(jid)), ("running", "review"))
        note = self.builders()[1].stdin
        self.assertIn("%s: merged" % URL, note)
        self.assertIn("%s: open, merge conflict with main" % URL2, note)
        self.assertIn("never open a new PR for it", note)
        self.assertIn("a new head needs", note)
        self.assertEqual(self.flags(jid, "devops"), [])

    def test_red_checks_and_closed_prs_are_named_too(self):
        jid = self.two_prs(mergeable="MERGEABLE", statusCheckRollup=RED)
        self.launcher.add(FakeHandle(ticks=20, rc=1, pid=901), FakeHandle(ticks=LONG, pid=902))
        self.run_for(60)
        self.gh.views[URL2]["state"] = "CLOSED"
        self.run_for(300)
        self.assertIn("%s: open, checks red" % URL2, self.builders()[1].stdin)
        self.assertIn("%s: closed without a merge" % URL2, self.builders()[2].stdin)
        self.assertIn("opsctl job pr-drop", self.builders()[2].stdin)
        self.assertEqual(self.state(jid), "review")

    def test_after_two_relaunches_devops_once_and_then_the_owner_also_across_restarts(self):
        jid = self.two_prs()
        self.launcher.add(FakeHandle(ticks=20, rc=1, pid=901), FakeHandle(ticks=20, rc=1, pid=902))
        self.run_for(70)
        self.L = self.make(systemctl=self.sc, device="me@pc")
        self.run_for(70)
        self.L = self.make(systemctl=self.sc, device="me@pc")
        self.assertEqual(len(self.builders()), 3)
        self.launcher.add(FakeHandle(ticks=20, rc=1, pid=903), FakeHandle(ticks=20, rc=1, pid=904))
        self.run_for(40)
        self.assertEqual(len(self.flags(jid, "devops")), 1, self.flags(jid, "devops"))
        self.assertIn(URL2, self.flags(jid, "devops")[0]["reason"])
        self.assertEqual(self.flags(jid, "helpmee"), [])
        self.run_for(600)
        self.assertEqual((len(self.builders()), len(self.devops_launches())), (3, 2))
        self.assertEqual((len(self.flags(jid, "devops")), len(self.flags(jid, "helpmee"))), (1, 1))

    def test_a_flag_the_hub_did_not_take_is_set_again(self):
        jid = self.two_prs(mergeable="MERGEABLE")
        self.L.tries["partial:%s" % jid] = 2
        real, down = self.hub.set_flag, [1, 1]

        def set_flag(*a):
            if down:
                down.pop()
                raise HubError("boom", 500)
            return real(*a)
        self.hub.set_flag = set_flag
        self.run_for(400)
        self.assertEqual(len(self.flags(jid, "devops")), 1)
        self.assertEqual(len(self.builders()), 1)

    def test_a_devops_flag_cleared_without_a_fix_brings_no_third_relaunch(self):
        jid = self.two_prs()
        self.launcher.add(*[FakeHandle(ticks=20, rc=1, pid=900 + i) for i in range(6)])
        self.run_for(200)
        self.assertEqual((len(self.builders()), len(self.flags(jid, "devops"))), (3, 1))
        self.devops_done(jid)
        self.run_for(200)
        self.assertEqual(len(self.builders()), 3)
        self.assertIn("merge conflict", self.flags(jid, "devops")[1]["reason"])  # the CI watch goes on as for one PR

    def test_a_cleared_flag_brings_one_builder_not_two(self):
        for mergeable in ("CONFLICTING", "MERGEABLE"):
            with self.subTest(mergeable):
                self.setUp()
                jid = self.two_prs(mergeable=mergeable)
                self.hub.set_flag(jid, "helpmee", "the Builder needs a login")
                self.launcher.add(*[FakeHandle(ticks=LONG, pid=900 + i) for i in range(3)])
                self.run_for(200)
                self.assertEqual((len(self.builders()), self.L.slots[jid]["state"]), (1, "dead"))
                self.w.person_clear_flag(jid, "helpmee")
                self.run_for(600)
                self.assertEqual((len(self.builders()), self.L.slots[jid]["state"]), (2, "running"))

    def test_a_single_pr_job_keeps_the_ci_watch(self):
        jid = self.review_job(GREEN, mergeable="CONFLICTING")
        self.launcher.add(FakeHandle(ticks=LONG, pid=901))
        self.run_for(120)
        self.assertEqual((len(self.builders()), len(self.devops_launches())), (1, 1))
        self.assertIn("merge conflict", self.flags(jid, "devops")[0]["reason"])

    def test_a_refused_done_with_every_seen_pr_merged_goes_to_devops_once(self):
        jid = self.two_prs()
        self.merge(URL2)
        real, unknown = self.w.prs, "https://github.com/me/app/pull/77"
        self.w.prs = lambda j: real(j) + [unknown]  # the hub knows a PR this device never saw
        self.launcher.add(FakeHandle(ticks=LONG, pid=901))
        self.run_for(300)
        self.assertEqual(self.state(jid), "review")
        self.assertEqual(len(self.flags(jid, "devops")), 1)
        self.assertIn("refuses done", self.flags(jid, "devops")[0]["reason"])


class ClearingDevops(FakeHandle):
    """A Devops run of `secs` that fixes nothing and clears the flag that is up as it ends."""

    def __init__(self, hub, jid, secs):
        super().__init__(pid=950)
        self.hub, self.jid, self.ends = hub, jid, hub.w.now + secs

    def poll(self):
        if self.hub.w.now < self.ends:
            return None
        for kind in ("devops", "stalled"):
            self.hub.clear_flag(self.jid, kind)
        return 0


class HeldCase(PartialCase):
    """This device holds the job with a dead Builder slot; every later Builder run exits rc 1."""
    devops_secs = 20

    def held(self, state="OPEN", **second):
        jid = self.two_prs(**dict({"mergeable": "MERGEABLE", "state": state}, **second))

        def launch(cmd, env):
            self.launcher.launched.append((cmd, env))
            if cmd.argv[cmd.argv.index("--agent") + 1] == "devops":
                return ClearingDevops(self.hub, jid, self.devops_secs)
            return FakeHandle(ticks=20, rc=1, pid=901)
        self.launcher.launch = launch
        return jid

    def active(self, jid):
        return [f for f in self.w.flags if f["job_id"] == jid and f["cleared_at"] is None]


class HeldToOwnerTest(HeldCase):
    def test_devops_gets_it_twice_more_then_the_owner_once(self):
        for state in ("OPEN", "CLOSED"):
            with self.subTest(state):
                self.setUp()
                jid = self.held(state)
                self.run_for(3600)
                self.assertEqual(len(self.flags(jid, "devops")), 3, self.flags(jid, "devops"))
                for f in self.flags(jid, "devops")[1:]:
                    self.assertIn(URL2, f["reason"])
                    self.assertIn("opsctl job pr-drop", f["reason"])
                (f,) = self.active(jid)
                self.assertEqual(f["kind"], "helpmee")
                self.assertIn("Devops ended its tries", f["reason"])
                self.assertIn(URL2, f["reason"])
                self.assertNotIn(URL, f["reason"])
                before = len(self.w.flags), len(self.launcher.launched)
                self.run_for(12 * 3600)
                self.assertEqual((len(self.w.flags), len(self.launcher.launched)), before)
                self.assertEqual(self.state(jid), "review")


class HeldToOwnerEdgeTest(HeldCase):
    def until(self, done, secs=4000):
        for _ in range(secs):
            if done():
                return
            self.run_for(1)
        self.fail("not reached in %d s" % secs)

    def cleared(self, jid):
        return [f for f in self.flags(jid, "devops") if f["cleared_at"] is not None]

    def to_the_owner(self, jid):
        self.until(lambda: self.w.active_flag(jid, "helpmee"))

    def refuse_once(self, kind):
        real, refused = self.hub.set_flag, []

        def set_flag(jid, k, reason):
            if k == kind and not refused:
                refused.append(reason)
                raise HubError("http_503", 503)
            return real(jid, k, reason)
        self.hub.set_flag = set_flag
        return refused

    def test_the_watchdogs_flags_count_too(self):
        self.devops_secs = 1200
        jid = self.held()
        devops_runs = set()  # the launches so far, at each pass with the helpmee up
        for _ in range(24):
            self.run_for(1800)
            watchdog.run(self.hub, self.sd, self.w.now, out=io.StringIO(), mtime=lambda p: self.w.now,
                         pid_alive=lambda pid, sid: True)
            if self.w.active_flag(jid, "helpmee"):
                devops_runs.add(len(self.devops_launches()))
        self.assertGreater(len(self.flags(jid, "stalled")), 0)
        (f,) = self.active(jid)
        self.assertEqual((f["kind"], len(self.flags(jid, "helpmee"))), ("helpmee", 1))
        self.assertEqual(len(devops_runs), 1)
        self.assertLessEqual(max(devops_runs), 4)  # the watchdog can start one more while the last clear settles

    def test_a_ci_fix_after_the_last_try_still_gets_its_15_minutes(self):
        jid = self.held()
        self.until(lambda: len(self.cleared(jid)) == 3)
        self.gh.views[URL2]["mergeable"] = "CONFLICTING"
        self.until(lambda: self.flags(jid, "devops")[-1]["reason"].startswith("CI: "))
        self.gh.views[URL2]["mergeable"] = "MERGEABLE"
        self.until(lambda: len(self.cleared(jid)) == 4)
        self.run_for(800)
        self.assertEqual(self.flags(jid, "helpmee"), [])
        self.to_the_owner(jid)

    def test_a_new_listener_goes_on_counting(self):
        jid = self.held()
        self.until(lambda: self.cleared(jid))
        self.run_for(200)
        self.L = self.make(systemctl=self.sc, device="me@pc")
        self.to_the_owner(jid)
        self.assertEqual(len(self.flags(jid, "devops")), 3)

    def test_a_merge_soon_after_the_clear_ends_the_job(self):
        jid = self.held()
        self.until(lambda: self.cleared(jid))
        self.run_for(600)
        self.merge(URL2)
        self.run_for(600)
        self.assertEqual((self.state(jid), len(self.flags(jid, "devops")), self.flags(jid, "helpmee")), ("done", 1, []))

    def test_a_helpmee_the_owner_cleared_starts_a_new_round(self):
        jid = self.held()
        self.to_the_owner(jid)
        self.w.person_clear_flag(jid, "helpmee")
        self.run_for(800)
        self.assertEqual(self.active(jid), [])
        self.to_the_owner(jid)
        self.run_for(4000)
        self.assertEqual((len(self.flags(jid, "devops")), len(self.flags(jid, "helpmee"))), (6, 2))

    def test_a_flag_the_hub_refused_is_set_later_and_not_counted(self):
        for kind in ("devops", "helpmee"):
            with self.subTest(kind):
                self.setUp()
                jid = self.held()
                self.until(lambda: self.cleared(jid))
                refused = self.refuse_once(kind)
                self.to_the_owner(jid)
                self.assertEqual((len(refused), len(self.flags(jid, "devops"))), (1, 3))

    def test_the_ci_watchs_flags_do_not_count(self):
        jid = self.held()
        self.until(lambda: self.cleared(jid))
        self.gh.views[URL2]["mergeable"] = "CONFLICTING"
        self.until(lambda: len(self.cleared(jid)) == 2)
        self.gh.views[URL2]["mergeable"] = "MERGEABLE"
        self.to_the_owner(jid)
        self.assertEqual([f["reason"].startswith("CI: ") for f in self.flags(jid, "devops")], [False, True, False, False])

    def test_a_pr_the_ci_watch_leaves_alone_reaches_the_owner(self):
        for view in ({"headRefName": "devops/fix", "statusCheckRollup": RED},
                     {"isCrossRepository": True, "statusCheckRollup": RED}, {"statusCheckRollup": PENDING}):
            with self.subTest(view):
                self.setUp()
                jid = self.held(**view)
                self.to_the_owner(jid)
                self.assertEqual(len(self.flags(jid, "devops")), 3)

    def test_checks_pending_after_a_ci_fix_stay_with_the_ci_watch(self):
        jid = self.held(statusCheckRollup=PENDING)
        self.until(lambda: self.cleared(jid))
        self.L.ci[URL2] = {"job_id": jid, "attempts": 1, "busy": True, "acted_at": self.w.now}
        self.run_for(4000)
        self.assertEqual((len(self.flags(jid, "devops")), self.flags(jid, "helpmee")), (1, []))

    def test_a_conflict_stays_with_the_ci_watch(self):
        jid = self.held(mergeable="CONFLICTING")
        self.run_for(6 * 3600)
        self.assertEqual(self.flags(jid, "helpmee"), [])
        later = [f["reason"] for f in self.flags(jid, "devops")[1:]]
        self.assertTrue(later)
        self.assertEqual([r for r in later if not r.startswith("CI: ")], [])


class HoldTest(PartialCase):
    def quiet(self, jid, secs=200):
        """Nothing is started for the job while something else is on it."""
        n = len(self.builders())
        self.run_for(secs)
        self.assertEqual(len(self.builders()), n)
        return jid

    def test_a_flag_or_an_open_question_holds_it(self):
        for kind in ("helpmee", "usage"):
            with self.subTest(kind):
                self.setUp()
                jid = self.two_prs()
                self.hub.set_flag(jid, kind, "someone is on it")
                self.quiet(jid)

    def test_a_pending_qa_request_holds_it(self):
        jid = self.two_prs(mergeable="MERGEABLE")
        self.w.progress = [p for p in self.w.progress if "pr=%s" % URL2 not in p["text"]]
        self.hub.progress(jid, qa.request_entry(URL2, HEAD))
        self.launcher.add(FakeHandle(ticks=LONG, pid=950))  # QA Kevin
        self.quiet(jid)

    def test_a_qa_request_for_an_older_head_still_holds_it(self):
        jid = self.two_prs(mergeable="MERGEABLE")
        self.hub.progress(jid, qa.request_entry(URL2, "b" * 40))  # QA Kevin does not start on it
        self.quiet(jid)

    def test_an_armed_auto_merge_holds_it(self):
        jid = self.two_prs(mergeable="MERGEABLE", autoMergeRequest={"enabledAt": "x"})
        self.quiet(jid)

    def test_a_queued_restart_holds_it(self):
        jid = self.two_prs()
        self.L._restarts = lambda now: None  # it waits, as for a build slot
        os.makedirs(os.path.join(self.sd, "requests"), exist_ok=True)
        with open(os.path.join(self.sd, "requests", "%s.json" % jid), "w") as f:
            json.dump({"job_id": jid, "note": "go on"}, f)
        self.quiet(jid)

    def test_usage_near_the_limit_waits_without_asking_devops(self):
        jid = self.two_prs()
        self.run_for(5)
        self.L._near_now = lambda now: True
        self.quiet(jid)
        self.assertEqual(self.flags(jid, "devops"), [])
        del self.L._near_now
        self.launcher.add(FakeHandle(ticks=LONG, pid=901))
        self.run_for(120)
        self.assertEqual(len(self.builders()), 2)

    def test_no_free_build_slot_waits_without_asking_devops(self):
        jid = self.two_prs()
        self.L._build_room = lambda j=None: False
        self.quiet(jid)
        self.assertEqual(self.flags(jid, "devops"), [])


class SlotlessTest(PartialCase):
    """A review job this device holds but has no slot for (its state was lost): the hub puts it back in the queue."""

    def slotless(self, **kw):
        jid = self.two_prs(ticks=LONG, **kw)
        self.L.slots.pop(jid)
        self.L.handles.pop(jid)
        return jid

    def test_it_is_reopened_and_claimed_by_one_builder(self):
        jid = self.slotless()
        self.launcher.add(FakeHandle(ticks=LONG, pid=901))
        self.run_for(300)
        self.assertEqual(len(self.reopens()), 1)
        self.assertEqual(self.reopens()[0][2], [URL2])
        self.assertEqual((len(self.builders()), self.state(jid)), (2, "building"))

    def test_a_job_nobody_holds_ends_once_devops_merged_its_last_pr_without_a_webhook(self):
        jid = self.slotless()
        self.w.jobs[jid]["holder"] = None  # reopened twice before: in review for Devops
        self.w._set_flag(jid, "devops", "reopened with a PR still open", "device:d1")
        self.merge(URL2)
        self.run_for(300)
        self.assertEqual((self.state(jid), len(self.builders())), ("done", 1))

    def test_a_job_nobody_holds_ends_too_when_its_other_pr_was_dropped(self):
        jid = self.slotless(merged=False)
        self.gh.views[URL2].update(state="CLOSED")
        self.hub.settle_pr(jid, URL2, "dropped", "not needed")
        self.hub.progress(jid, agents.dropped_entry(URL2, "not needed"))
        self.w.jobs[jid]["holder"] = None
        self.merge()
        self.run_for(300)
        self.assertEqual(self.state(jid), "done")

    def test_another_devices_job_is_refused_and_asked_every_6_hours(self):
        jid = self.slotless()
        self.w.jobs[jid]["holder"] = "d2"
        self.run_for(21000)
        self.assertEqual((len(self.reopens()), len(self.builders())), (1, 1))
        self.assertEqual(self.state(jid), "review")
        self.run_for(1000)
        self.assertEqual(len(self.reopens()), 2)
        self.assertEqual(self.flags(jid, "devops") + self.flags(jid, "helpmee"), [])

    def test_a_hub_without_the_route_is_asked_once(self):
        self.w.multi_pr = False
        self.slotless()
        self.run_for(4000)
        self.assertEqual(len(self.reopens()), 1)


class AllDroppedTest(PartialCase):
    """Job 65fda917: both PRs closed on purpose and dropped with a reason, and nobody left to run `opsctl job done`."""
    drops = ((URL, "wrong approach"), (URL2, "moved to the next job"))

    def drop(self, jid):
        for pr, why in self.drops:
            self.hub.settle_pr(jid, pr, "dropped", why)

    def dropped(self, ticks=20, rc=1, hub_knows=True, **second):
        jid = self.two_prs(ticks=ticks, rc=rc, merged=False, **second)
        for pr, why in self.drops:
            self.gh.views[pr].update(state="CLOSED")
            self.hub.progress(jid, agents.dropped_entry(pr, why))
        if hub_knows:
            self.drop(jid)
        return jid

    def ended(self, jid):
        self.assertEqual(self.state(jid), "done")
        note = self.w.jobs[jid]["note"]
        self.assertTrue(note.startswith("no PR merged; dropped: "), note)
        for pr, why in self.drops:
            self.assertIn("%s (%s)" % (pr, why), note)
        self.assertNotIn(jid, self.L.slots)
        self.assertEqual((len(self.launcher.launched), self.queue()), (1, []))

    def flagged(self, jid):
        return [f["kind"] for f in self.w.flags if f["job_id"] == jid]

    def completes(self):
        return [c for c in self.hub.calls if c[0] == "complete"]

    def test_65fda917_every_pr_dropped_and_the_builder_gone_ends_done(self):
        for rc in (1, 0):
            with self.subTest(rc=rc):
                self.setUp()
                jid = self.dropped(rc=rc)
                self.run_for(300)
                self.ended(jid)
                self.assertEqual(self.flagged(jid), [])

    def test_65fda917_a_running_builder_keeps_it_in_review(self):
        jid = self.dropped(ticks=LONG)
        self.run_for(600)
        self.assertEqual((self.state(jid), self.completes()), ("review", []))

    def test_65fda917_an_open_question_keeps_it_in_review(self):
        jid = self.dropped(ticks=LONG)
        self.hub.ask(jid, "open a new PR instead?")
        self.L.slots[jid]["state"] = "dead"
        self.run_for(60)
        self.assertEqual((self.state(jid), self.completes()), ("review", []))

    def test_65fda917_an_unreported_open_pr_keeps_it_in_review(self):
        extra = "https://github.com/me/app/pull/99"
        for related in (["me/lib"], []):
            with self.subTest(related):
                self.setUp()
                jid = self.dropped()
                if not related:
                    second = "https://github.com/me/app/pull/81"
                    self.w.jobs[jid].update(related_repos=[], pr_urls=[URL, second])
                    self.w.settled[jid, second] = "not needed"
                    self.gh.views[second] = self.gh.views[URL2]
                    self.hub.progress(jid, agents.dropped_entry(second, "not needed"))
                self.gh.listed = [self.row(jid, extra, "OPEN")]
                self.gh.views[extra] = dict(self.gh.views[URL], state="OPEN")
                self.run_for(55)
                self.assertEqual((self.state(jid), self.completes()), ("review", []))
                self.assertIn(extra, self.w.jobs[jid]["pr_urls"])

    def test_65fda917_an_unreported_merged_pr_goes_through_the_gate(self):
        extra = "https://github.com/me/lib/pull/99"
        for passed in (False, True):
            with self.subTest(passed=passed):
                self.setUp()
                jid = self.dropped()
                if passed:
                    self.qa_pass(jid, extra)
                self.gh.listed = [self.row(jid, extra, "MERGED")]
                self.run_for(300)
                if passed:
                    self.assertEqual((self.state(jid), self.w.merged_sent), ("done", [[extra]]))
                    self.assertIn("merged: %s" % extra, self.w.jobs[jid]["note"])
                    self.assertEqual([e["job_id"] for e in self.queue()], [jid])
                else:
                    self.assertEqual((self.state(jid), self.completes()), ("review", []))
                    self.assertIn("job merged without", self.flags(jid, "helpmee")[0]["reason"])

    def test_65fda917_a_failed_list_or_read_keeps_it_in_review(self):
        for broken in ("list", "view"):
            with self.subTest(broken):
                self.setUp()
                jid = self.dropped()
                if broken == "list":
                    self.gh.listed = "nonsense"
                else:
                    del self.gh.views[URL2]
                self.run_for(120)
                self.assertEqual((self.state(jid), self.completes()), ("review", []))

    def test_65fda917_drops_the_hub_does_not_have_reach_the_owner_once(self):
        jid = self.dropped(hub_knows=False)
        self.run_for(4 * 3600)
        self.assertEqual((self.state(jid), self.flagged(jid)), ("review", ["helpmee"]))
        reason = self.flags(jid, "helpmee")[0]["reason"]
        for want in (URL, URL2, "opsctl job pr-drop", "website"):
            self.assertIn(want, reason)
        self.assertEqual((len(self.launcher.launched), len(self.completes())), (1, 1))
        self.drop(jid)
        self.w.person_clear_flag(jid, "helpmee")
        self.run_for(120)
        self.ended(jid)

    def test_65fda917_the_owner_is_asked_again_hourly_at_most(self):
        jid = self.dropped(hub_knows=False)
        self.run_for(120)
        self.w.person_clear_flag(jid, "helpmee")
        self.L = self.make(systemctl=self.sc, device="me@pc")
        self.run_for(3000)
        self.assertEqual(self.flagged(jid), ["helpmee"])
        self.run_for(1000)
        self.assertEqual(self.flagged(jid), ["helpmee", "helpmee"])
        self.assertEqual(len(self.launcher.launched), 1)

    def test_65fda917_a_job_no_device_holds_ends_done(self):
        jid = self.dropped(ticks=LONG, hub_knows=False)
        self.L.slots.pop(jid)
        self.L.handles.pop(jid)
        self.w.jobs[jid].update(holder=None, lease_expires_at=None)
        self.run_for(300)
        self.assertEqual((self.state(jid), self.flagged(jid)), ("done", []))
        self.assertEqual([self.w.settled[jid, pr] for pr, _ in self.drops], [why for _, why in self.drops])

    def test_65fda917_another_devices_job_is_left_alone_for_an_hour(self):
        jid = self.dropped(ticks=LONG)
        self.L.slots.pop(jid)
        self.L.handles.pop(jid)
        self.w.jobs[jid]["holder"] = "d2"
        self.run_for(3000)
        self.assertEqual((self.state(jid), len(self.completes()), self.flagged(jid)), ("review", 1, []))

    def test_65fda917_a_complete_in_the_outbox_is_sent_once(self):
        jid = self.dropped()
        self.w.complete_queued = True
        flush, self.hub.flush = self.hub.flush, lambda: 0  # the hub is down: the outbox keeps it
        self.run_for(600)
        self.assertEqual((self.state(jid), len(self.completes())), ("review", 1))
        self.hub.flush = flush
        self.run_for(60)
        self.assertEqual(len(self.completes()), 1)
        self.ended(jid)

    def test_65fda917_a_project_doc_is_not_told_it_merged(self):
        jid = self.dropped()
        self.w.jobs[jid].update(project_id="p1", project_role="section", section_key="s1")
        told = []
        self.L._scribe = lambda key, job, text, now: told.append(text)
        self.run_for(300)
        self.assertEqual((self.state(jid), told), ("done", []))

    def test_65fda917_the_watchdog_does_not_bring_devops_back(self):
        jid = self.dropped()

        def launch(cmd, env):
            self.launcher.launched.append((cmd, env))
            return ClearingDevops(self.hub, jid, 20)
        self.launcher.launch = launch
        self.hub.set_flag(jid, "stalled", "builder dead for 15 min (exited (rc 1) with the job still review)")
        for _ in range(24):
            self.run_for(1800)
            watchdog.run(self.hub, self.sd, self.w.now, out=io.StringIO(), mtime=lambda p: self.w.now,
                         pid_alive=lambda pid, sid: True)
        self.assertEqual((self.state(jid), self.flagged(jid)), ("done", ["stalled"]))
        self.assertLessEqual(len(self.devops_launches()), 1)
        self.assertEqual(len(self.builders()), 1)


if __name__ == "__main__":
    unittest.main()
