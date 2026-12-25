"""Waiting jobs follow the hub's priority (0 most urgent, 3 least, missing: 2), then the time they waited. Fake hub,
fake launcher; no live services."""
import json
import os
import unittest

from tests.fakes import FakeHandle
from tests.test_listener import Case


class PriorityCase(Case):
    def setUp(self):
        super().setUp()
        self.logs = []
        self.setup_slots()

    def setup_slots(self, **kw):
        self.L = self.make(log=self.logs.append, **dict(dict(max_builds=1), **kw))
        self.launcher.add(*[FakeHandle(ticks=10 ** 6, pid=501 + i) for i in range(8)])

    def job(self, repo="me/app", priority=None, **kw):
        if priority is not None:
            kw["priority"] = priority
        return self.approved(repo=repo, path="p%d" % len(self.w.jobs), **kw)

    def running(self, repo="me/busy", **kw):
        """A Builder that runs, claimed the normal way."""
        jid = self.job(repo, **kw)
        self.poll()
        self.assertEqual(self.state(jid), "running")
        return jid

    def held(self, repo="me/app", priority=None, **kw):
        """A job this device claimed and holds; each one was queued after the ones before it."""
        jid = self.job(repo, priority, **kw)
        job = self.hub.claim_stage("approved")
        self.assertEqual(job["id"], jid)
        self.w.now += 1
        self.L._queue(jid, job, self.w.now)
        return jid

    def finish(self, jid):
        self.w.jobs[jid]["state"] = "cancelled"
        self.L._drop(jid, "test: over", self.w.now)

    def poll(self):
        self.w.now += 1
        self.L._poll(self.w.now)

    def state(self, jid):
        return (self.L.slots.get(jid) or {}).get("state")

    def claims(self):
        return [c for c in self.hub.calls if c[0] == "claim" and c[1] == "approved"]


class WaitingSlotsTest(PriorityCase):
    def test_a_held_p0_starts_before_an_older_held_p2(self):
        old, urgent = self.held(priority=2), self.held(priority=0)
        self.poll()
        self.assertEqual((self.state(old), self.state(urgent)), ("queued", "running"))

    def test_equal_missing_and_invalid_priorities_start_oldest_first(self):
        for older, newer in ((1, 1), (None, None), (None, 2), (2, None), ("0", 2), (2, True), (2, -1), (9, 2)):
            with self.subTest(older=older, newer=newer):
                first, second = self.held(priority=older), self.held(priority=newer)
                self.poll()
                self.assertEqual((self.state(first), self.state(second)), ("running", "queued"))
                self.finish(first)
                self.finish(second)

    def test_a_priority_changed_on_the_hub_reorders_held_jobs(self):
        run = self.running()
        first, second = self.held(priority=2), self.held(priority=2)
        self.poll()
        self.w.jobs[second]["priority"] = 0
        self.poll()
        self.assertEqual((self.state(first), self.state(second)), ("queued", "queued"))
        self.finish(run)
        self.poll()
        self.assertEqual((self.state(first), self.state(second)), ("queued", "running"))

    def test_a_running_job_is_left_alone(self):
        run = self.running(priority=3)
        slot = dict(self.L.slots[run])
        held, waiting = self.held(priority=0), self.job(priority=0)
        for _ in range(5):
            self.poll()
        self.assertEqual(self.L.slots[run], slot)
        self.assertIsNone(self.L.handles[run].poll())
        self.assertEqual(self.state(held), "queued")
        self.assertEqual(self.w.jobs[waiting]["state"], "approved")
        self.assertEqual(len(self.launcher.launched), 1)

    def test_a_held_p0_on_a_full_repo_does_not_stop_another_repo(self):
        self.setup_slots(max_builds=2, max_builds_per_repo=1)
        self.running("me/full")
        blocked, free = self.held("me/full", priority=0), self.held("me/free", priority=2)
        self.poll()
        self.assertEqual((self.state(blocked), self.state(free)), ("queued", "running"))


class ResumeOrderTest(PriorityCase):
    """Two Builders that ran and wait for the one build slot: the P2 waits longer than the P0."""

    def setUp(self):
        super().setUp()
        self.setup_slots(max_builds=2)
        self.old, self.urgent = self.running(priority=2), self.running(priority=0)
        self.L.max_builds = 1

    def wait(self, state, **kw):
        for i, jid in enumerate((self.old, self.urgent)):
            self.L.handles.pop(jid, None)
            self.L.slots[jid].update(state=state, pid=None, **{k: v + i for k, v in kw.items()})

    def assert_urgent_first(self):
        self.assertEqual(self.state(self.urgent), "running")
        self.assertNotEqual(self.state(self.old), "running")

    def test_auto_resumes(self):
        self.wait("resume", auto_resumes=1)
        self.poll()
        self.assert_urgent_first()

    def test_auto_resumes_on_the_heartbeat(self):
        self.wait("resume", auto_resumes=1)
        self.L._renew_all(self.w.now)
        self.assert_urgent_first()

    def test_the_heartbeat_keeps_the_order_of_equal_priorities(self):
        self.w.jobs[self.urgent]["priority"] = 2
        self.poll()
        self.wait("resume", auto_resumes=1)
        self.L._renew_all(self.w.now)
        self.assertEqual((self.state(self.old), self.state(self.urgent)), ("running", "resume"))

    def test_resumes_after_the_usage_limit(self):
        self.wait("usage", resume_at=self.w.now - 10)
        self.poll()
        self.assert_urgent_first()

    def test_restart_requests(self):
        self.wait("dead", dead_at=self.w.now)
        os.makedirs(os.path.join(self.sd, "requests"), exist_ok=True)
        for i, jid in enumerate((self.old, self.urgent)):
            with open(os.path.join(self.sd, "requests", "%s.json" % jid), "w") as f:
                json.dump({"job_id": jid, "at": self.w.now - 10 + i}, f)
        self.poll()
        self.assert_urgent_first()

    def test_a_p2_resume_goes_before_a_held_p0(self):
        self.finish(self.urgent)
        self.L.handles.pop(self.old, None)
        self.L.slots[self.old].update(state="resume", pid=None, auto_resumes=1)
        held = self.held(priority=0)
        self.poll()
        self.assertEqual((self.state(self.old), self.state(held)), ("running", "queued"))


class UrgentClaimTest(PriorityCase):
    """A build slot opens while a job is held: a more urgent approved job is claimed and takes the slot."""

    def test_an_approved_p0_takes_the_slot_before_an_older_held_p2(self):
        run = self.running()
        held, urgent = self.held(priority=2), self.job(priority=0)
        self.poll()
        self.assertEqual(self.w.jobs[urgent]["state"], "approved")
        self.finish(run)
        self.poll()
        self.assertEqual((self.state(held), self.state(urgent)), ("queued", "running"))

    def test_also_with_the_held_queue_full_and_a_priority_raised_later(self):
        self.setup_slots(max_builds=2)
        run, run2 = self.running("me/x"), self.running("me/y")
        held = [self.held(priority=2), self.held(priority=2)]
        urgent = self.job(priority=2)
        self.poll()
        self.w.jobs[urgent]["priority"] = 0
        self.finish(run)
        self.poll()
        self.assertEqual([self.state(j) for j in held + [urgent, run2]], ["queued", "queued", "running", "running"])

    def test_the_claimed_job_is_not_logged_as_not_claimed(self):
        self.held(priority=2)
        urgent = self.job(priority=0)
        self.poll()
        self.assertEqual(self.state(urgent), "running")
        self.assertEqual([m for m in self.logs if urgent in m and "not claimed" in m], [])

    def test_an_equal_priority_does_not_jump_the_held_job(self):
        held, new = self.held(priority=1), self.job(priority=1)
        self.poll()
        self.assertEqual(self.state(held), "running")
        self.assertEqual(self.w.jobs[new]["state"], "approved")
        self.assertEqual(self.claims(), [("claim", "approved")])  # the one held() made

    def test_with_two_free_slots_each_goes_to_the_most_urgent_job(self):
        self.setup_slots(max_builds=2)
        first, last = self.held(priority=1), self.held(priority=3)
        middle = self.job(priority=2)
        self.poll()
        self.assertEqual([self.state(j) for j in (first, middle, last)], ["running", "running", "queued"])

    def test_the_held_job_starts_in_the_same_poll_when_the_claim_gives_nothing_or_fails(self):
        from opsctl.hub import HubError

        def fail(*a, **kw):
            raise HubError("POST /queue/claim: 500", 500, {})
        for reply in (lambda *a, **kw: None, fail):
            with self.subTest(reply=reply):
                held, urgent = self.held(priority=2), self.job(priority=0)
                claim, self.hub.claim_stage = self.hub.claim_stage, reply
                self.poll()
                self.hub.claim_stage = claim
                self.assertEqual((self.state(held), self.state(urgent)), ("running", None))
                self.w.jobs[urgent]["state"] = "cancelled"
                self.finish(held)

    def test_a_p0_on_a_full_repo_does_not_stop_a_held_job_on_another(self):
        self.setup_slots(max_builds=2, max_builds_per_repo=1)
        self.running("me/full")
        held, urgent = self.held("me/free", priority=2), self.job("me/full", priority=0)
        self.hub.calls.clear()
        self.poll()
        self.assertEqual((self.state(held), self.w.jobs[urgent]["state"]), ("running", "approved"))
        self.assertEqual(self.claims(), [])

    def test_the_claim_skips_only_the_repos_with_no_room(self):
        self.setup_slots(max_builds=2, max_builds_per_repo=1)
        self.running("me/full")
        held = self.held("me/app", priority=2)
        self.job("me/full", priority=0)
        urgent = self.job("me/app", priority=1)
        self.hub.calls.clear()
        self.poll()
        self.assertEqual((self.state(held), self.state(urgent)), ("queued", "running"))
        self.assertEqual(self.claims()[0], ("claim", "approved", "exclude_repos", ("me/full",)))

    def test_a_claimed_job_that_is_no_more_urgent_is_held(self):
        held, urgent, other = self.held(priority=2), self.job(priority=0), self.job(priority=2)
        claim = self.hub.claim_stage

        def stale(stage, **kw):  # the hub no longer offers the P0 the listener saw
            self.w.jobs[urgent]["state"] = "cancelled"
            return claim(stage, **kw)
        self.hub.claim_stage = stale
        self.poll()
        self.assertEqual((self.state(held), self.state(other)), ("running", "queued"))

    def test_a_local_builder_claimed_first_leaves_the_slot_to_the_p0(self):
        held = self.held(priority=2)
        local = self.job(priority=0, agent="local-builder")
        urgent = self.job(priority=0)
        self.poll()
        self.poll()
        self.assertEqual([self.state(j) for j in (held, local, urgent)], ["queued", "running", "running"])

    def test_a_local_builder_alone_claims_nothing_early(self):
        held, local = self.held(priority=2), self.job(priority=0, agent="local-builder")
        self.poll()
        self.assertEqual((self.state(held), self.state(local)), ("running", "running"))
        self.assertEqual(self.claims()[1:], [("claim", "approved", "agent", "local-builder")])

    def test_a_held_job_the_hub_hands_out_again_starts_once(self):
        held, urgent = self.held(priority=2), self.job(priority=0)
        view = self.hub.job(held)
        self.hub.claim_stage = lambda *a, **kw: view
        self.poll()
        self.assertEqual((self.state(held), self.state(urgent)), ("running", None))
        self.assertEqual(len(self.launcher.launched), 1)

    def test_a_job_of_another_lane_stops_the_claims_and_the_held_job_starts(self):
        held = self.held(priority=2)
        urgent = self.job(priority=0)
        self.hub.claim_stage = lambda *a, **kw: dict(self.w.jobs[urgent], lane="work")
        self.poll()
        self.assertEqual((self.state(held), self.state(urgent)), ("running", None))
        self.assertTrue(self.L.paused)

    def test_a_project_job_over_the_cap_does_not_jump(self):
        self.L._projects_capped = lambda now: True
        held, capped = self.held(priority=2), self.job(priority=0, project_role="section")
        self.hub.calls.clear()
        self.poll()
        self.assertEqual((self.state(held), self.w.jobs[capped]["state"]), ("running", "approved"))
        self.assertEqual(self.claims(), [])

    def test_no_early_claim_while_an_update_waits(self):
        self.L._update_pending = lambda now: "test"
        held, urgent = self.held(priority=2), self.job(priority=0)
        self.hub.calls.clear()
        self.poll()
        self.assertEqual((self.state(held), self.w.jobs[urgent]["state"]), ("running", "approved"))
        self.assertEqual(self.claims(), [])

    def test_no_early_claim_while_usage_is_near_the_limit(self):
        self.usage.near = True
        held, urgent = self.held(priority=2), self.job(priority=0)
        self.hub.calls.clear()
        self.poll()
        self.assertEqual((self.state(held), self.w.jobs[urgent]["state"]), ("queued", "approved"))
        self.assertEqual(self.claims(), [])

    def test_no_early_claim_while_the_held_queue_is_over_its_size(self):
        first, second = self.held(priority=2), self.held(priority=2)
        urgent = self.job(priority=0)
        self.hub.calls.clear()
        self.poll()
        self.assertEqual([self.state(j) for j in (first, second, urgent)], ["running", "queued", None])
        self.assertEqual(self.claims(), [])

    def test_a_hub_without_priorities_gets_the_same_claims_as_before(self):
        self.setup_slots(max_builds=2)
        run = self.running("me/x")
        held, new = self.held(), self.job()
        self.hub.calls.clear()
        self.poll()
        self.assertEqual((self.state(held), self.state(new)), ("running", None))
        self.assertEqual(self.claims(), [])
        self.finish(run)
        self.poll()
        self.assertEqual(self.state(new), "running")
        self.assertEqual(self.claims(), [("claim", "approved")])


if __name__ == "__main__":
    unittest.main()
