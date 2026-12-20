"""PLAN drive: a PLAN Builder builds and merges as an AUTO Builder of its mode does. A PLAN job left in review by the
old merge gate (draft PRs, Builder ended) is merged by the listener once CI is green (and the gate passes, for a
critical job)."""
import os
import unittest

from opsctl import agents, watchdog
from tests.fakes import FakeHandle
from tests.test_ci_watch import GREEN, HEAD, PENDING, URL, FakeGh
from tests.test_gate import PR, GateCase
from tests.test_gate import HEAD as GHEAD
from tests.test_merge import MergeCase

GATE = "gate: review=PASS verdict=PASS sha=%s pr=%s"
SID = "11111111-1111-4111-8111-000000000001"


class DoneTest(GateCase):
    def test_AC_1_light_plan_builder_reviews_a_ready_pr_and_is_done_once_merged(self):
        self.w.jobs[self.jid].update(drive="plan", mode="light")
        self.building()
        rc, out = self.run_("builder", "review", "--pr", PR)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.jobs[self.jid]["state"], "review")
        self.prs[PR]["state"] = "MERGED"
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.jobs[self.jid]["state"], "done")

    def test_AC_1_critical_plan_job_merges_through_the_gate_like_auto(self):
        self.w.jobs[self.jid].update(drive="plan", mode="critical")
        self.building()
        self.refused("builder", "review", "--pr", PR)
        self.prs[PR]["draft"] = True
        self.hub.progress(self.jid, GATE % (GHEAD, PR))
        self.w.claim_proof(self.jid, "review", GHEAD)
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.merges), 1)
        self.assertEqual(self.w.jobs[self.jid]["state"], "done")

    def test_AC_7_4_auto_light_review_takes_a_ready_pr_as_before(self):
        self.building()
        rc, out = self.run_("builder", "review", "--pr", PR)
        self.assertEqual(rc, 0, out)


class MergeGh(FakeGh):
    """FakeGh plus `gh pr ready [--undo]` and `gh pr merge` (which merges the PR)."""

    def __call__(self, repo, argv):
        if argv[:2] == ["pr", "ready"]:
            self.calls.append((repo, list(argv)))
            self.views[argv[2]]["isDraft"] = "--undo" in argv
            return 0, ""
        if argv[:2] == ["pr", "merge"]:
            self.calls.append((repo, list(argv)))
            self.views[argv[2]].update(state="MERGED", mergedAt="2026-12-01T10:00:00Z")
            return 0, ""
        return super().__call__(repo, argv)


class ListenerMergeTest(MergeCase):
    def setUp(self):
        super().setUp()
        self.gh = MergeGh()
        self.L = self.make(systemctl=self.sc, device="me@pc")

    def plan_job(self, checks=GREEN, **job):
        jid = self.review_job(checks, isDraft=True, builder_ticks=3)
        self.w.jobs[jid].update(drive="plan", **job)
        return jid

    def gh_writes(self, verb):
        return [c[1] for c in self.gh.calls if c[1][:2] == ["pr", verb]]

    def test_AC_2_parked_plan_job_with_green_ci_is_marked_ready_merged_at_its_head_and_done(self):
        jid = self.plan_job()
        self.run_for(300)
        self.assertEqual(self.gh_writes("ready"), [["pr", "ready", URL]])
        self.assertEqual(self.gh_writes("merge"), [["pr", "merge", URL, "--squash", "--match-head-commit", HEAD]])
        self.assertEqual(self.state(jid), "done")

    def test_AC_2_pending_ci_waits(self):
        jid = self.plan_job(PENDING)
        self.run_for(300)
        self.assertEqual(self.gh_writes("merge"), [])
        self.assertEqual(self.state(jid), "review")

    def test_AC_2_critical_without_the_gate_waits_and_with_it_merges(self):
        jid = self.plan_job(mode="critical")
        self.run_for(300)
        self.assertEqual(self.gh_writes("merge"), [])
        self.w.progress.append({"id": "pg", "job_id": jid, "at": self.w.now, "actor": "device:d1",
                                "text": GATE % (HEAD, URL), "issue_url": None, "pr_url": None, "step": None,
                                "of": None, "pr_urls": None})
        self.w.claim_proof(jid, "review", HEAD)
        self.run_for(300)
        self.assertEqual(len(self.gh_writes("merge")), 1)
        self.assertEqual(self.state(jid), "done")

    def test_AC_2_a_running_builder_is_not_merged_for(self):
        jid = self.review_job(GREEN, isDraft=True, builder_ticks=10 ** 6)
        self.w.jobs[jid].update(drive="plan")
        self.run_for(300)
        self.assertEqual(self.gh_writes("merge") + self.gh_writes("ready"), [])
        self.assertEqual(self.state(jid), "review")

    def test_AC_2_an_active_devops_flag_holds_the_merge(self):
        jid = self.plan_job()
        self.hub.set_flag(jid, "devops", "fixing something")
        self.run_for(300)
        self.assertEqual(self.gh_writes("merge"), [])

    def test_AC_2_an_aux_agent_on_the_job_holds_the_merge(self):
        jid = self.plan_job()
        self.L.aux["x"] = {"job_id": jid, "role": "devops"}
        self.run_for(300)
        self.assertEqual(self.gh_writes("merge"), [])

    def test_AC_2_a_queued_restart_or_handback_holds_the_merge(self):
        jid = self.plan_job()
        self.usage.near = True  # the request is kept until usage is ok again
        os.makedirs(os.path.join(self.sd, "requests"), exist_ok=True)
        with open(os.path.join(self.sd, "requests", "%s.json" % jid), "w") as f:
            f.write('{"job_id": "%s"}' % jid)
        self.run_for(300)
        self.assertEqual(self.gh_writes("merge"), [])

    def test_AC_2_no_builder_slot_on_this_device_no_merge(self):
        jid = self.plan_job()
        self.L.slots.pop(jid, None)
        self.run_for(300)
        self.assertEqual(self.gh_writes("merge"), [])

    def test_AC_2_an_auto_job_is_not_merged_by_the_listener(self):
        jid = self.review_job(GREEN, isDraft=True, builder_ticks=3)
        self.run_for(300)
        self.assertEqual(self.gh_writes("merge"), [])
        self.assertEqual(self.state(jid), "review")


class BuilderArgvTest(unittest.TestCase):
    def argv(self, **job):
        j = dict({"id": "j1", "repo": "me/app", "agent": "ops-builder", "tier": "sonnet", "mode": "light"}, **job)
        return agents.command("builder", j, cwd="/tmp", session_id=SID).argv

    def test_AC_1_a_light_plan_builder_has_no_merge_deny(self):
        self.assertNotIn("Bash(gh pr merge*)", self.argv(drive="plan"))
        self.assertIn("Bash(gh pr merge*)", self.argv(drive="plan", mode="critical"))

    def test_AC_7_4_an_auto_light_builder_does_not(self):
        self.assertNotIn("Bash(gh pr merge*)", self.argv())
        self.assertNotIn("Bash(gh pr merge*)", self.argv(drive="auto"))


class WatchdogTest(unittest.TestCase):
    def test_AC_2_a_plan_review_job_with_a_dead_builder_gets_the_same_verdict_as_auto(self):
        job = {"id": "j1", "state": "review", "drive": "plan", "flags": [], "questions": []}
        slot = {"role": "builder", "state": "dead", "dead_at": 0, "why": "exited"}
        plan = watchdog.verdict(job, slot, {}, 10 ** 6, os.path.getmtime)
        self.assertIsNotNone(plan)
        self.assertEqual(plan, watchdog.verdict(dict(job, drive="auto"), slot, {}, 10 ** 6, os.path.getmtime))


if __name__ == "__main__":
    unittest.main()
