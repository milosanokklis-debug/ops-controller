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


if __name__ == "__main__":
    unittest.main()
