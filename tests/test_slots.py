"""Build slots with max_builds_per_repo 1: one build per repo (related repos included), several repos in parallel up to settings max_builds,
qualifiers outside the build cap, and the usage pause still holding back new starts."""
import json
import os
import unittest

from opsctl import settings, state
from tests.fakes import FakeHandle, tmpdir
from tests.test_listener import SIDS, Case

LONG = 10 ** 6


def builders(L, st="running"):
    return sorted(j for j, s in L.slots.items() if s.get("role") == "builder" and s.get("state") == st)


class SettingsTest(unittest.TestCase):
    def load(self, data):
        with tmpdir() as d:
            p = os.path.join(d, "settings.json")
            with open(p, "w") as f:
                json.dump(data, f)
            return settings.load({"OPSCTL_SETTINGS": p})

    def test_AC_1_1_max_builds_default_and_value(self):
        self.assertEqual(self.load({})["max_builds"], 2)
        self.assertEqual(self.load({"max_builds": 3})["max_builds"], 3)

    def test_AC_1_1_bad_max_builds_is_refused(self):
        for bad in (0, 11, "2", True, None):
            with self.assertRaises(settings.SettingsError, msg=repr(bad)):
                self.load({"max_builds": bad})


class SlotCase(Case):
    def make(self, **kw):
        kw.setdefault("max_builds_per_repo", 1)  # these tests pin one Builder per repo (tests/test_parallel_builds.py has more)
        return super().make(**kw)

    def finish(self, jid):
        """The job's builder ends with the job done: its slot goes."""
        self.w.jobs[jid]["state"] = "done"
        for h in [h for j, h in self.L.handles.items() if j == jid]:
            h.ticks = 0


class CapTest(SlotCase):
    def test_AC_1_2_qualifiers_do_not_count_toward_the_build_cap(self):
        self.L = self.make(max_builds=1)
        q1, q2 = self.qualifying(), self.qualifying()
        b = self.approved(repo="me/site")
        self.launcher.add(*[FakeHandle(ticks=LONG, pid=100 + i) for i in range(3)])
        self.run_for(95)
        agents = sorted(self.flag_of(c.argv, "--agent") for c, _ in self.launcher.launched)
        self.assertEqual(agents, ["ops-builder", "qualifier", "qualifier"])
        self.assertEqual(builders(self.L), [b])
        self.assertEqual({q1, q2} & set(self.L.slots), {q1, q2})

    def test_AC_1_3_two_repos_build_in_parallel(self):
        self.L = self.make(max_builds=2)
        a, b = self.approved(repo="me/app"), self.approved(repo="me/site")
        self.launcher.add(FakeHandle(ticks=LONG, pid=101), FakeHandle(ticks=LONG, pid=102))
        self.run_for(65)
        self.assertEqual(builders(self.L), sorted([a, b]))
        self.assertEqual(len(self.launcher.launched), 2)

    def test_AC_1_4_cap_respected_third_starts_after_one_ends(self):
        self.L = self.make(max_builds=2)
        a, b, c = self.approved(repo="me/a"), self.approved(repo="me/b"), self.approved(repo="me/c")
        self.launcher.add(*[FakeHandle(ticks=LONG, pid=101 + i) for i in range(3)])
        peak = 0
        for t in range(self.w.now, self.w.now + 200):
            self.w.tick(t)
            self.L.tick(t)
            peak = max(peak, len(builders(self.L)))
        self.assertEqual(len(self.launcher.launched), 2)
        self.assertEqual(self.w.jobs[c]["state"], "approved")  # never claimed while the cap is full
        self.finish(a)
        for t in range(self.w.now + 200, self.w.now + 400):
            self.w.tick(t)
            self.L.tick(t)
            peak = max(peak, len(builders(self.L)))
        self.assertEqual(peak, 2)
        self.assertEqual(builders(self.L), sorted([b, c]))

    def test_held_job_does_not_take_a_build_slot(self):
        self.L = self.make(max_builds=2)
        a = self.approved(repo="me/app")
        self.launcher.add(FakeHandle(ticks=LONG, pid=101))
        self.run_for(35)
        b = self.approved(repo="me/app", path="web")
        c = self.approved(repo="me/site")
        self.launcher.add(FakeHandle(ticks=LONG, pid=102))
        peak = 0
        for t in range(self.w.now, self.w.now + 200):
            self.w.tick(t)
            self.L.tick(t)
            peak = max(peak, len(builders(self.L)))
        self.assertEqual(builders(self.L), sorted([a, c]))
        self.assertEqual(builders(self.L, "queued"), [b])
        self.assertEqual(len(self.launcher.launched), 2)
        self.assertEqual(peak, 2)

    def test_full_running_cap_blocks_claim(self):
        self.L = self.make(max_builds=2)
        a, b = self.approved(repo="me/a"), self.approved(repo="me/b")
        self.launcher.add(FakeHandle(ticks=LONG, pid=101), FakeHandle(ticks=LONG, pid=102))
        self.run_for(35)
        c = self.approved(repo="me/c")
        self.run_for(200)
        self.assertEqual(builders(self.L), sorted([a, b]))
        self.assertEqual(self.w.jobs[c]["state"], "approved")
        self.assertEqual(len(self.launcher.launched), 2)

    def test_held_slots_are_capped(self):
        self.L = self.make(max_builds=2)
        self.approved(repo="me/app")
        self.launcher.add(FakeHandle(ticks=LONG, pid=101))
        self.run_for(35)
        more = [self.approved(repo="me/app", path="p%d" % i) for i in range(4)]
        self.run_for(200)
        self.assertEqual(len(builders(self.L, "queued")), 2)
        self.assertEqual(len([j for j in more if self.w.jobs[j]["state"] == "approved"]), 2)
        self.assertEqual(len(self.launcher.launched), 1)

    def test_AC_1_4_default_cap_is_two(self):
        for r in ("me/a", "me/b", "me/c"):
            self.approved(repo=r)
        self.launcher.add(*[FakeHandle(ticks=LONG, pid=101 + i) for i in range(3)])
        self.run_for(200)
        self.assertEqual(len(builders(self.L)), 2)


class RepoLockTest(SlotCase):
    def test_AC_1_5_same_repo_other_path_is_held_then_started(self):
        self.L = self.make(max_builds=2)
        a = self.approved(repo="me/app")
        self.launcher.add(FakeHandle(ticks=LONG, pid=101))
        self.run_for(35)
        b = self.approved(repo="me/app", path="web")
        self.launcher.add(FakeHandle(ticks=LONG, pid=102))
        self.run_for(1300)  # past two 10-minute leases
        self.assertEqual(len(self.launcher.launched), 1)
        self.assertEqual(builders(self.L), [a])
        self.assertEqual(builders(self.L, "queued"), [b])
        self.assertEqual((self.w.jobs[b]["state"], self.w.jobs[b]["holder"]), ("building", "d1"))
        self.finish(a)
        self.run_for(65)
        self.assertEqual(len(self.launcher.launched), 2)
        self.assertEqual(self.launcher.launched[1][0].cwd, os.path.join(self.tmp.name, "work", b))
        self.assertEqual(builders(self.L), [b])

    def test_dead_builder_of_a_review_job_does_not_lock_its_repo(self):
        self.L = self.make(max_builds=2)
        a = self.approved(repo="me/app")
        self.launcher.add(FakeHandle(ticks=40, rc=1, pid=101))  # rc 0 would auto-resume it
        self.run_for(10)
        self.hub.report(a, "PR open", state="review", pr_url="https://github.com/me/app/pull/2")
        self.run_for(100)
        self.assertEqual(self.L.slots[a]["state"], "dead")
        b = self.approved(repo="me/app", path="web")
        self.launcher.add(FakeHandle(ticks=LONG, pid=102))
        self.run_for(65)
        self.assertEqual(builders(self.L), [b])
        self.assertEqual(builders(self.L, "queued"), [])
        self.assertEqual(len(self.launcher.launched), 2)

    def test_a_builder_waiting_for_its_auto_resume_keeps_its_branch(self):
        self.L.slots = {"j1": {"job_id": "j1", "role": "builder", "state": "resume", "repos": ["me/app"],
                               "branch": "ops/j1"}}
        self.assertFalse(self.L._repo_room("j2", ["me/app"], "ops/j1"))
        self.assertTrue(self.L._repo_room("j2", ["me/app"], "ops/j2"))

    def test_only_running_and_waiting_slots_lock_their_repos(self):
        self.L = self.make(max_builds=2)
        for st, locked in (("running", True), ("waiting", True), ("dead", False), ("queued", False), ("resume", False)):
            self.L.slots = {"j1": {"job_id": "j1", "role": "builder", "state": st, "repos": ["me/app"]}}
            self.assertEqual(self.L._busy_repos(), {"me/app"} if locked else set(), st)

    def test_AC_1_6_related_repos_are_locked_too_normalised(self):
        self.L = self.make(max_builds=3, owner="me")
        a = self.approved(repo="Me/App", related_repos=["https://github.com/me/site.git"])
        self.launcher.add(FakeHandle(ticks=LONG, pid=101))
        self.run_for(35)
        b = self.approved(repo="site")  # bare name: the default owner's me/site
        c = self.approved(repo="me/other")
        self.launcher.add(FakeHandle(ticks=LONG, pid=102), FakeHandle(ticks=LONG, pid=103))
        self.run_for(200)
        self.assertEqual(builders(self.L), sorted([a, c]))
        self.assertEqual(builders(self.L, "queued"), [b])
        self.finish(a)
        self.run_for(65)
        self.assertEqual(builders(self.L), sorted([b, c]))

    def test_AC_1_6_primary_busy_blocks_a_job_that_lists_it_as_related(self):
        self.L = self.make(max_builds=3)
        a = self.approved(repo="me/site")
        self.launcher.add(FakeHandle(ticks=LONG, pid=101))
        self.run_for(35)
        b = self.approved(repo="me/app", related_repos=["ME/SITE"])
        self.launcher.add(FakeHandle(ticks=LONG, pid=102))
        self.run_for(100)
        self.assertEqual(builders(self.L), [a])
        self.assertEqual(builders(self.L, "queued"), [b])

    def test_AC_1_7_usage_near_holds_a_queued_start(self):
        self.L = self.make(max_builds=2)
        a = self.approved(repo="me/app")
        self.launcher.add(FakeHandle(ticks=LONG, pid=101))
        self.run_for(35)
        b = self.approved(repo="me/app", path="web")
        self.launcher.add(FakeHandle(ticks=LONG, pid=102))
        self.run_for(65)
        self.assertEqual(builders(self.L, "queued"), [b])
        self.usage.near = True
        self.finish(a)
        self.run_for(200)
        self.assertEqual(len(self.launcher.launched), 1)
        self.assertEqual(builders(self.L, "queued"), [b])
        self.usage.near = False
        self.w.usage.pop("personal", None)
        self.run_for(100)
        self.assertEqual(builders(self.L), [b])


class OldStateTest(SlotCase):
    def test_AC_1_8_old_state_slots_are_adopted_and_lock_their_repo(self):
        a = self.approved(repo="me/app")
        self.w.jobs[a].update(state="building", holder="d1", lease_expires_at=self.w.now + 600)
        cwd = os.path.join(self.tmp.name, "work", a)
        old = {a: {"job_id": a, "role": "builder", "pid": 101, "session_id": SIDS[40], "cwd": cwd,
                   "state": "running", "started_at": self.w.now - 100, "dead_at": None, "log": None, "seen_q": []}}
        state.update(self.sd, listener={"slots": old, "aux": {}, "tries": {}, "lane": "personal", "near": False,
                                        "paused": None, "saved_at": self.w.now - 5})
        self.alive[101] = True
        b = self.approved(repo="me/app", path="web")
        self.launcher.add(FakeHandle(ticks=LONG, pid=102))
        self.L = self.make(max_builds=2)
        self.run_for(100)
        self.assertEqual(self.launcher.launched, [])
        self.assertEqual(builders(self.L), [a])
        self.assertEqual(builders(self.L, "queued"), [b])


class QueuedSafetyTest(SlotCase):
    def held(self):
        self.L = self.make(max_builds=2)
        a = self.approved(repo="me/app")
        self.launcher.add(FakeHandle(ticks=LONG, pid=101))
        self.run_for(35)
        b = self.approved(repo="me/app", path="web")
        self.run_for(65)
        self.assertEqual(builders(self.L, "queued"), [b])
        return a, b

    def test_AC_1_5_restart_request_never_starts_a_held_job(self):
        a, b = self.held()
        d = os.path.join(self.sd, "requests")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "%s.json" % b), "w") as f:
            json.dump({"job_id": b, "note": "restart"}, f)
        self.run_for(100)
        self.assertEqual(len(self.launcher.launched), 1)
        self.assertEqual(builders(self.L, "queued"), [b])
        self.assertFalse(os.path.exists(os.path.join(d, "%s.json" % b)))

    def test_AC_1_5_held_job_that_ended_meanwhile_is_dropped_not_started(self):
        a, b = self.held()
        self.w.jobs[b]["state"] = "dead"  # the owner killed it while it was held
        self.launcher.add(FakeHandle(ticks=LONG, pid=102))
        self.finish(a)
        self.run_for(100)
        self.assertEqual(len(self.launcher.launched), 1)
        self.assertNotIn(b, self.L.slots)

    def test_AC_1_6_one_bad_related_name_keeps_the_others_normalised(self):
        self.L = self.make(max_builds=2)
        a = self.approved(repo="https://github.com/Me/App", related_repos=["not a repo!"])
        self.launcher.add(FakeHandle(ticks=LONG, pid=101))
        self.run_for(35)
        b = self.approved(repo="me/app", path="web")
        self.launcher.add(FakeHandle(ticks=LONG, pid=102))
        self.run_for(65)
        self.assertEqual(builders(self.L), [a])
        self.assertEqual(builders(self.L, "queued"), [b])


class LocalBuilderClaimTest(SlotCase):
    def test_local_builder_is_claimed_with_the_running_cap_full(self):
        self.L = self.make(max_builds=1)
        a = self.approved(repo="me/a")
        self.launcher.add(FakeHandle(ticks=LONG, pid=101), FakeHandle(ticks=LONG, pid=102))
        self.run_for(35)
        older = self.approved(repo="me/c")  # the hub would hand this one out first without the agent filter
        loc = self.approved(repo="me/b", agent="local-builder")
        self.run_for(100)
        self.assertEqual(builders(self.L), sorted([a, loc]))
        self.assertEqual(self.w.jobs[older]["state"], "approved")
        self.assertEqual(len(self.launcher.launched), 2)

    def test_repo_builder_is_still_not_claimed_with_the_cap_full(self):
        self.L = self.make(max_builds=1)
        self.approved(repo="me/a")
        self.launcher.add(FakeHandle(ticks=LONG, pid=101))
        self.run_for(35)
        c = self.approved(repo="me/b")
        self.run_for(100)
        self.assertEqual(self.w.jobs[c]["state"], "approved")

    def test_running_local_builder_does_not_use_a_build_slot(self):
        self.L = self.make(max_builds=2)
        a = self.approved(repo="me/a")
        loc = self.approved(repo="me/b", agent="local-builder")
        self.launcher.add(*[FakeHandle(ticks=LONG, pid=101 + i) for i in range(3)])
        self.run_for(100)
        c = self.approved(repo="me/c")
        self.run_for(100)
        self.assertEqual(builders(self.L), sorted([a, loc, c]))
        self.assertEqual(builders(self.L, "queued"), [])

    def test_running_local_builder_does_not_lock_its_repo(self):
        self.L = self.make(max_builds=3)
        loc = self.approved(repo="me/a", path="p1", agent="local-builder")
        self.launcher.add(FakeHandle(ticks=LONG, pid=101), FakeHandle(ticks=LONG, pid=102))
        self.run_for(35)
        b = self.approved(repo="me/a", path="p2")
        self.run_for(100)
        self.assertEqual(builders(self.L), sorted([loc, b]))
        self.assertEqual(builders(self.L, "queued"), [])

    def test_local_builder_starts_with_its_repo_locked_and_is_not_counted(self):
        self.L = self.make(max_builds=2)
        a = self.approved(repo="me/a")
        self.launcher.add(FakeHandle(ticks=LONG, pid=101), FakeHandle(ticks=LONG, pid=102), FakeHandle(ticks=LONG, pid=103))
        self.run_for(35)
        loc = self.approved(repo="me/a", path="p2", agent="local-builder")
        self.run_for(100)
        self.assertEqual(builders(self.L), sorted([a, loc]))


class RestartOrderTest(SlotCase):
    def request(self, jid, **rq):
        d = os.path.join(self.sd, "requests")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "%s.json" % jid)
        with open(p, "w") as f:
            json.dump(dict({"job_id": jid, "note": "restart"}, **rq), f)
        return p

    def two_dead_builders(self):
        """Two jobs of this device whose Builders exited after opening a PR, then room for only one Builder; the
        ids come back in filename order."""
        self.L = self.make(max_builds=2)
        jobs = [self.approved(repo="me/app"), self.approved(repo="me/other")]
        self.launcher.add(FakeHandle(ticks=40, rc=0, pid=101), FakeHandle(ticks=40, rc=0, pid=102))
        self.run_for(40)
        for jid in jobs:
            self.hub.report(jid, "PR open", state="review", pr_url="https://github.com/me/app/pull/7")
        self.run_for(100)
        self.assertEqual(builders(self.L, "dead"), sorted(jobs))
        self.L.max_builds = 1
        self.launcher.add(FakeHandle(ticks=LONG, pid=103))
        return sorted(jobs)

    def test_1d4eb3e9_restart_requests_are_served_oldest_first(self):
        first, last = self.two_dead_builders()
        younger = self.request(first, at=2000.0)
        older = self.request(last, at=1000.0)
        self.run_for(35)
        self.assertEqual(builders(self.L), [last])
        self.assertFalse(os.path.exists(older))
        self.assertTrue(os.path.exists(younger))

    def test_1d4eb3e9_a_request_without_a_numeric_at_goes_first(self):
        first, last = self.two_dead_builders()
        self.request(first, at=1000.0)
        self.request(last, at="soon")
        self.run_for(35)
        self.assertEqual(builders(self.L), [last])

    def test_1d4eb3e9_a_request_that_is_not_an_object_is_dropped(self):
        self.L = self.make(log=(logs := []).append)
        p = self.request("j9")
        with open(p, "w") as f:
            f.write("[1]")
        self.run_for(35)
        self.assertFalse(os.path.exists(p))
        self.assertIn("restart request j9.json: no job of this device; dropped", logs)


class RestartOfUnclaimedJobTest(SlotCase):
    def test_restart_of_a_job_without_a_slot_says_it_is_not_claimed_yet(self):
        self.L = self.make(log=(logs := []).append)
        d = os.path.join(self.L.state_dir, "requests")
        os.makedirs(d)
        p = os.path.join(d, "j9.json")
        with open(p, "w") as f:
            json.dump({"job_id": "j9"}, f)
        self.run_for(35)
        self.assertFalse(os.path.exists(p))
        self.assertIn("restart request j9.json: job not claimed on this device yet (if approved, it waits for a claim); dropped", logs)

    def test_malformed_restart_request_keeps_the_generic_log(self):
        self.L = self.make(log=(logs := []).append)
        d = os.path.join(self.L.state_dir, "requests")
        os.makedirs(d)
        with open(os.path.join(d, "bad.json"), "w") as f:
            f.write("{")
        self.run_for(35)
        self.assertIn("restart request bad.json: no job of this device; dropped", logs)


class ResumeBlockedTest(SlotCase):
    def blocked(self, running, request=True):
        self.L = self.make(max_builds=1)
        self.L.slots = {"dead1": {"job_id": "dead1", "role": "builder", "state": "dead"}}
        if running:
            self.L.slots["run1"] = {"job_id": "run1", "role": "builder", "state": "running"}
        if request:
            os.makedirs(os.path.join(self.sd, "requests"), exist_ok=True)
            with open(os.path.join(self.sd, "requests", "dead1.json"), "w") as f:
                json.dump({"job_id": "dead1", "kind": "qa-handback"}, f)
        self.L._save(self.w.now)
        return state.load(self.sd)["listener"].get("resume_blocked")

    def test_queued_resume_without_room_is_listed(self):
        self.assertEqual(self.blocked(running=True), ["dead1"])

    def test_room_or_no_request_lists_nothing(self):
        self.assertEqual(self.blocked(running=True, request=False), [])
        self.assertEqual(self.blocked(running=False), [])


if __name__ == "__main__":
    unittest.main()
