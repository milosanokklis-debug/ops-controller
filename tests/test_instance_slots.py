"""hub-lane-controller step 4: max_builds counts the running Builders of every opsctl instance on this user."""
import json
import os
import unittest

from opsctl import state
from tests.fakes import FakeHandle
from tests.test_listener import Case

try:
    from opsctl import instance
except ImportError:
    instance = None


def slot(pid, role="builder", st="running"):
    return {"role": role, "state": st, "pid": pid, "session_id": "s%d" % pid}


class SiblingDirsTest(unittest.TestCase):
    def setUp(self):
        from tests.fakes import tmpdir
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.h = self.tmp.name

    def test_default_lists_the_hub_dir_before_it_exists(self):
        # the listener reads the list once at start; a hub set up later must still count
        hub = os.path.join(self.h, ".local", "state", "opsctl-hub")
        self.assertEqual(instance.sibling_state_dirs({"HOME": self.h}), [hub])

    def test_hub_sees_the_default_dir(self):
        env = {"HOME": self.h, "OPSCTL_INSTANCE": "hub"}
        instance.apply(env)
        default = os.path.join(self.h, ".local", "state", "opsctl")
        os.makedirs(default)
        os.makedirs(env["OPSCTL_STATE_DIR"])
        self.assertEqual(instance.sibling_state_dirs(env), [default])


class SiblingBuildersTest(Case):
    def sibling(self, slots):
        d = os.path.join(self.tmp.name, "sibling")
        state.save(d, {"listener": {"slots": slots}})
        return d

    def run_own(self, L):
        L.slots["own"] = {"job_id": "own", "role": "builder", "state": "running", "pid": 1, "repos": ["me/own"],
                          "branch": "ops/own"}

    def full_sibling(self):
        self.alive.update({900 + i: True for i in range(6)})
        return self.sibling({str(i): slot(900 + i) for i in range(6)})

    def test_a_lane_with_no_running_builder_always_has_room(self):
        d = self.full_sibling()
        L = self.make(max_builds=3, siblings=[d])
        self.assertTrue(L._build_room())
        self.run_own(L)
        self.assertFalse(L._build_room())
        self.assertTrue(L._build_room("own"))
        self.assertFalse(self.make(max_builds=0, siblings=[d])._build_room())

    def test_restart_of_a_dead_builder_runs_under_a_full_sibling(self):
        self.L = self.make(max_builds=3, siblings=[self.full_sibling()])
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=1, rc=1, pid=101), FakeHandle(ticks=10 ** 6, pid=102))
        self.run_for(35)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        requests = os.path.join(self.sd, "requests")
        os.makedirs(requests, exist_ok=True)
        with open(os.path.join(requests, "%s.json" % jid), "w") as f:
            json.dump({"job_id": jid}, f)
        self.run_for(35)
        self.assertEqual(self.L.slots[jid]["state"], "running")
        self.assertEqual(len(self.launcher.launched), 2)

    def two_running_sibling_and_one_own(self, logs):
        self.alive.update({901: True, 902: True})
        self.L = self.make(max_builds=3, siblings=[self.sibling({"a": slot(901), "b": slot(902)})], log=logs.append)
        self.launcher.add(*[FakeHandle(ticks=10 ** 6, pid=101 + i) for i in range(3)])

    def test_no_new_claim_past_the_shared_limit(self):
        logs = []
        self.two_running_sibling_and_one_own(logs)
        self.approved(repo="me/a")
        self.run_for(35)
        second = self.approved(repo="me/b")
        local = self.approved(repo="me/c", path="docs", agent="local-builder")
        self.run_for(65)
        self.assertEqual(self.w.jobs[second]["state"], "approved")
        self.assertNotIn(second, self.L.slots)
        self.assertEqual(self.L.slots[local]["state"], "running")
        self.assertTrue([m for m in logs if second in m and "all build slots are busy" in m], logs)

    def test_the_first_builder_is_claimed_past_the_shared_limit(self):
        self.two_running_sibling_and_one_own([])
        self.L.max_builds = 1
        jid = self.approved()
        self.run_for(35)
        self.assertEqual(self.L.slots[jid]["state"], "running")

    def test_a_waiting_auto_resume_takes_the_floor_before_new_jobs(self):
        self.L = self.make(max_builds=3, siblings=[self.full_sibling()])
        jid = self.approved(repo="me/a")
        self.launcher.add(*[FakeHandle(ticks=10 ** 6, pid=101 + i) for i in range(3)])
        self.run_for(5)
        del self.L.handles[jid]
        self.L.slots[jid].update(state="resume", pid=None, auto_resumes=1)
        held = self.approved(repo="me/c")
        self.L._queue(held, self.hub.claim_stage("approved"), self.w.now)
        second = self.approved(repo="me/b")
        self.L._poll(self.w.now)
        self.assertEqual(self.L.slots[jid]["state"], "running")
        self.assertIn("--resume", self.argv(1))
        self.assertEqual(self.L.slots[held]["state"], "queued")
        self.assertEqual(self.w.jobs[second]["state"], "approved")
        self.assertNotIn(second, self.L.slots)

    def test_sibling_builders_fill_max_builds(self):
        d = self.sibling({"a": slot(901), "b": slot(902), "q": slot(903, role="qualifier"),
                          "w": slot(904, st="waiting")})
        self.alive.update({901: True, 902: True, 903: True, 904: True})
        L = self.make(max_builds=2, siblings=[d])
        self.run_own(L)
        self.assertFalse(L._build_room())
        self.alive.update({901: False, 902: False})
        self.assertTrue(L._build_room())

    def test_one_sibling_builder_leaves_one_slot(self):
        d = self.sibling({"a": slot(901)})
        self.alive[901] = True
        self.assertTrue(self.make(max_builds=2, siblings=[d])._build_room())
        L = self.make(max_builds=1, siblings=[d])
        self.assertTrue(L._build_room())
        self.run_own(L)
        L.max_builds = 2
        self.assertFalse(L._build_room())

    def test_missing_or_bad_sibling_counts_zero(self):
        bad = os.path.join(self.tmp.name, "bad")
        os.makedirs(bad)
        with open(os.path.join(bad, state.FILE), "w") as f:
            f.write("{not json")
        odd = self.sibling({"a": "x", "b": {"role": "builder", "state": "running", "pid": "zz"}})
        odd2 = os.path.join(self.tmp.name, "odd2")
        state.save(odd2, {"listener": ["no"]})
        L = self.make(max_builds=1, siblings=[os.path.join(self.tmp.name, "none"), bad, odd, odd2])
        self.assertTrue(L._build_room())


if __name__ == "__main__":
    unittest.main()
