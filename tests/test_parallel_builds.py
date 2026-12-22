"""Parallel builds, step 2: several Builders on one repo up to max_builds_per_repo (max_builds stays the overall cap),
never two on one branch, restarts held by the repo cap, and CI watch, merge check and the update gate per job.
The in-memory hub holds one building job per (repo, path), so jobs on one repo get their own paths here. Fake hub,
fake launcher, fake gh and fake systemctl; no live services."""
import json
import os
import unittest

from tests.fakes import FakeHandle
from tests.test_ci_watch import GREEN, HEAD, RED
from tests.test_listener import Case
from tests.test_merge import START, MergeCase

LONG = 10 ** 6
PR1 = "https://github.com/me/app/pull/81"
PR2 = "https://github.com/me/app/pull/82"


def builders(L, st="running"):
    return sorted(j for j, s in L.slots.items() if s.get("role") == "builder" and s.get("state") == st)


class ParallelCase(Case):
    def job(self, path, repo="me/app", **kw):
        return self.approved(repo=repo, path=path, **kw)

    def handles(self, n, ticks=LONG):
        self.launcher.add(*[FakeHandle(ticks=ticks, pid=500 + i + len(self.launcher.launched)) for i in range(n)])

    def finish(self, jid):
        """The job's Builder ends with the job done: its slot goes."""
        self.w.jobs[jid]["state"] = "done"
        h = self.L.handles.get(jid)
        if h is not None:
            h.ticks = 0

    def review_dead(self, jid):
        """The job's Builder (already launched with a short handle) opened its PR and exited: its slot is dead."""
        self.hub.report(jid, "PR open", state="review", pr_url="https://github.com/me/app/pull/7")
        self.run_for(100)
        self.assertEqual(self.L.slots[jid]["state"], "dead")


class SameRepoTest(ParallelCase):
    def test_AC_2_1_two_jobs_on_one_repo_run_together_in_their_own_worktrees(self):
        self.L = self.make(max_builds=3, max_builds_per_repo=3)
        a, b = self.job("p1"), self.job("p2")
        self.handles(2)
        self.run_for(65)
        self.assertEqual(builders(self.L), sorted([a, b]))
        self.assertEqual(builders(self.L, "queued"), [])
        cwds = sorted(c.cwd for c, _ in self.launcher.launched)
        self.assertEqual(cwds, sorted(os.path.join(self.tmp.name, "work", j) for j in (a, b)))

    def test_AC_2_2_per_repo_cap_holds_the_third_until_one_ends(self):
        self.L = self.make(max_builds=5, max_builds_per_repo=2)
        a, b, c = self.job("p1"), self.job("p2"), self.job("p3")
        self.handles(3)
        self.run_for(100)
        self.assertEqual(builders(self.L), sorted([a, b]))
        self.assertEqual(builders(self.L, "queued"), [c])
        self.assertEqual(len(self.launcher.launched), 2)
        self.finish(a)
        self.run_for(65)
        self.assertEqual(builders(self.L), sorted([b, c]))

    def test_AC_2_2_other_repos_are_not_held_by_a_full_repo(self):
        self.L = self.make(max_builds=5, max_builds_per_repo=2)
        a, b, c = self.job("p1"), self.job("p2"), self.job("p3")
        self.handles(3)
        self.run_for(100)
        d = self.job("", repo="me/site")
        self.handles(1)
        self.run_for(65)
        self.assertEqual(builders(self.L), sorted([a, b, d]))
        self.assertEqual(builders(self.L, "queued"), [c])

    def test_AC_2_3_max_builds_stays_the_overall_cap(self):
        self.L = self.make(max_builds=2, max_builds_per_repo=3)
        jobs = [self.job("p%d" % i) for i in range(3)]
        self.handles(3)
        peak = 0
        for t in range(self.w.now, self.w.now + 300):
            self.w.tick(t)
            self.L.tick(t)
            peak = max(peak, len(builders(self.L)))
        self.assertEqual(peak, 2)
        self.assertEqual(len(builders(self.L)), 2)
        self.assertEqual(len(self.launcher.launched), 2)
        self.assertEqual(len([j for j in jobs if j in builders(self.L)]), 2)

    def test_AC_2_6_per_repo_one_keeps_the_old_rule_related_repos_included(self):
        self.L = self.make(max_builds=4, max_builds_per_repo=1)
        a = self.job("p1", related_repos=["me/site"])
        self.handles(1)
        self.run_for(35)
        b, c, d = self.job("p2"), self.job("", repo="me/site"), self.job("", repo="me/other")
        self.handles(3)
        self.run_for(100)
        self.assertEqual(builders(self.L), sorted([a, d]))
        self.assertEqual(builders(self.L, "queued"), sorted([b, c]))

    def test_AC_2_6_default_is_three_per_repo(self):
        self.L = self.make(max_builds=5)
        jobs = [self.job("p%d" % i) for i in range(4)]
        self.handles(4)
        self.run_for(150)
        self.assertEqual(len(builders(self.L)), 3)
        self.assertEqual(len(builders(self.L, "queued")), 1)
        self.assertEqual(set(builders(self.L)) | set(builders(self.L, "queued")), set(jobs))


class BranchTest(ParallelCase):
    def test_AC_2_4_same_branch_is_held_other_branch_starts(self):
        self.L = self.make(max_builds=4, max_builds_per_repo=3)
        a = self.job("p1", branch="feat/x")
        self.handles(1)
        self.run_for(35)
        b, c = self.job("p2", branch="feat/x"), self.job("p3", branch="feat/y")
        self.handles(2)
        self.run_for(100)
        self.assertEqual(builders(self.L), sorted([a, c]))
        self.assertEqual(builders(self.L, "queued"), [b])
        self.finish(a)
        self.run_for(65)
        self.assertEqual(builders(self.L), sorted([b, c]))

    def test_AC_2_4_same_branch_name_on_another_repo_is_not_held(self):
        self.L = self.make(max_builds=4, max_builds_per_repo=3)
        a = self.job("", branch="feat/x")
        self.handles(1)
        self.run_for(35)
        b = self.job("", repo="me/site", branch="feat/x")
        self.handles(1)
        self.run_for(65)
        self.assertEqual(builders(self.L), sorted([a, b]))

    def test_AC_2_5_dead_slot_keeps_its_branch_but_frees_its_count(self):
        self.L = self.make(max_builds=4, max_builds_per_repo=1)
        a = self.job("p1", branch="feat/x")
        self.launcher.add(FakeHandle(ticks=40, rc=0, pid=101))
        self.run_for(10)
        self.review_dead(a)
        b = self.job("p2", branch="feat/x")
        self.handles(1)
        self.run_for(65)
        self.assertEqual(builders(self.L), [])
        self.assertEqual(builders(self.L, "queued"), [b])
        c = self.job("p3", branch="feat/y")
        self.run_for(65)
        self.assertEqual(builders(self.L), [c])

    def test_AC_2_5_old_slot_without_a_branch_takes_it_from_its_job(self):
        self.L = self.make(max_builds=4, max_builds_per_repo=3)
        a = self.job("p1", branch="feat/x")
        self.handles(1)
        self.run_for(35)
        self.L.slots[a].pop("branch", None)  # a slot saved before slots kept their branch
        b = self.job("p2", branch="feat/x")
        self.handles(1)
        self.run_for(65)
        self.assertEqual(builders(self.L), [a])
        self.assertEqual(builders(self.L, "queued"), [b])


class RestartTest(ParallelCase):
    def test_AC_2_7_restart_of_a_dead_slot_waits_for_room_on_its_repo(self):
        self.L = self.make(max_builds=4, max_builds_per_repo=1)
        a = self.job("p1")
        self.launcher.add(FakeHandle(ticks=40, rc=0, pid=101))
        self.run_for(10)
        self.review_dead(a)
        b = self.job("p2")
        self.handles(1)
        self.run_for(65)
        self.assertEqual(builders(self.L), [b])
        d = os.path.join(self.sd, "requests")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "%s.json" % a), "w") as f:
            json.dump({"job_id": a, "note": "restart"}, f)
        n = len(self.launcher.launched)
        self.handles(1)
        self.run_for(100)
        self.assertEqual(len(self.launcher.launched), n)
        self.assertEqual(self.L.slots[a]["state"], "dead")
        self.finish(b)
        self.run_for(100)
        self.assertEqual(len(self.launcher.launched), n + 1)
        self.assertEqual(builders(self.L), [a])


    def test_1d4eb3e9_a_request_replaced_during_the_poll_is_served_as_replaced(self):
        self.L = self.make(max_builds=2)
        first, last = self.job("p1"), self.job("p2")
        self.handles(2)
        self.run_for(40)
        d = os.path.join(self.sd, "requests")
        os.makedirs(d, exist_ok=True)

        def request(jid, at, note):
            with open(os.path.join(d, "%s.json" % jid), "w") as f:
                json.dump({"job_id": jid, "note": note, "at": at}, f)

        request(first, 1000.0, "restart")
        request(last, 2000.0, "the older note")
        fresh = self.L._fresh

        def replace_then_read(jid):
            if jid == first:
                request(last, 3000.0, "the newer note")
            return fresh(jid)

        self.L._fresh = replace_then_read
        self.handles(2)
        self.run_for(35)
        self.assertIn("the newer note", self.launcher.launched[-1][0].stdin)


class PerJobWatchTest(MergeCase):
    qa_passed = (PR1, PR2)

    def two_in_review(self, view1, view2, ticks2=60):
        self.L = self.make(systemctl=self.sc, device="me@pc", max_builds=3, max_builds_per_repo=3)
        a, b = self.approved(path="p1"), self.approved(path="p2")
        self.launcher.add(FakeHandle(ticks=60, rc=0, pid=901), FakeHandle(ticks=ticks2, rc=0, pid=902))
        self.run_for(40)  # one claim per poll: the second job starts on the second poll
        self.assertEqual(builders(self.L), sorted([a, b]))  # both run at once
        for jid, pr, checks in ((a, PR1, view1), (b, PR2, view2)):
            if checks is None:
                continue
            self.hub.report(jid, "PR open", state="review", pr_url=pr)
            self.gh.views[pr] = {"state": "OPEN", "headRefName": "ops/%s" % jid, "headRefOid": HEAD,
                                 "baseRefName": "main", "isCrossRepository": False, "mergeable": "MERGEABLE",
                                 "statusCheckRollup": checks}
        return a, b

    def test_AC_2_8_red_ci_flags_only_its_own_job(self):
        a, b = self.two_in_review(RED, GREEN)
        self.run_for(200)
        self.assertEqual(self.L.slots[a]["state"], "dead")
        self.assertEqual(self.L.slots[b]["state"], "dead")
        self.assertEqual(len(self.flags(a, "devops")), 1)
        self.assertEqual(self.flags(b, "devops"), [])

    def test_AC_2_8_one_merge_completes_only_its_job(self):
        a, b = self.two_in_review(GREEN, GREEN)
        self.run_for(120)
        self.merge(PR2)
        self.run_for(300)
        self.assertEqual(self.state(b), "done")
        self.assertNotIn(b, self.L.slots)
        self.assertEqual(self.state(a), "review")
        self.assertEqual(self.L.slots[a]["state"], "dead")

    def test_AC_2_9_c1fe0551_update_runs_beside_the_other_job_on_the_repo(self):
        a, b = self.two_in_review(GREEN, None, ticks2=LONG)
        self.run_for(60)
        self.merge(PR1)
        self.run_for(300)
        self.assertEqual(self.state(a), "done")
        self.assertEqual(self.state(b), "building")  # its Builder works in a .wt worktree; the pass never stops it
        self.assertEqual(self.sc.starts(), [START])


if __name__ == "__main__":
    unittest.main()
