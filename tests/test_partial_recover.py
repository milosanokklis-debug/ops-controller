"""A review job with several PRs, one of them unmerged, whose Builder is gone: the listener relaunches the Builder at
most twice, naming each PR's state, then asks Devops (whose own limit ends with the owner). A job with one PR keeps
the CI watch's path. Stubbed gh and the in-memory hub; no live services."""
import json
import os
import unittest

from opsctl import agents, qa
from opsctl.hub import HubError
from tests.fakes import FakeHandle
from tests.test_ci_watch import GREEN, HEAD, RED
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
    """A Devops run that fixes nothing and clears the flag that is up as it ends."""

    def __init__(self, hub, jid, ticks):
        super().__init__(ticks=ticks, pid=950)
        self.hub, self.jid = hub, jid

    def poll(self):
        rc = super().poll()
        if rc == 0:
            for kind in ("devops", "stalled"):
                self.hub.clear_flag(self.jid, kind)
        return rc


class HeldCase(PartialCase):
    """This device holds the job with a dead Builder slot; every later Builder run exits rc 1."""
    devops_ticks = 20

    def held(self, state="OPEN", **second):
        jid = self.two_prs(**dict({"mergeable": "MERGEABLE", "state": state}, **second))

        def launch(cmd, env):
            self.launcher.launched.append((cmd, env))
            if cmd.argv[cmd.argv.index("--agent") + 1] == "devops":
                return ClearingDevops(self.hub, jid, self.devops_ticks)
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


if __name__ == "__main__":
    unittest.main()
