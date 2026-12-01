"""PLAN drive (hub contract v3.25): a PLAN job's PRs stay unmerged drafts until the owner allows the merge; then
the listener merges them once CI is green (and the gate passes, for a critical job). `opsctl job done` never merges
a PLAN job, and its Builder never gets to run `gh pr merge`."""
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
    def plan(self, **kw):
        self.w.jobs[self.jid].update(drive="plan", **kw)
        self.building()
        self.prs[PR]["draft"] = True

    def test_AC_7_2_done_without_permission_waits_and_never_merges(self):
        self.plan()
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 1, out)
        self.assertIn("waiting for the owner's merge approval", out)
        self.assertFalse([c for c in self.gh_calls if c[:2] in (["pr", "merge"], ["pr", "ready"])])
        self.assertNotEqual(self.w.jobs[self.jid]["state"], "done")

    def test_AC_7_2_done_with_permission_never_merges_itself_but_completes_once_merged(self):
        self.plan(merge_allowed_at="2026-12-01T10:00:00Z", mode="critical")
        self.hub.progress(self.jid, GATE % (GHEAD, PR))
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 1, out)
        self.assertFalse([c for c in self.gh_calls if c[:2] in (["pr", "merge"], ["pr", "ready"])])
        self.prs[PR]["state"] = "MERGED"
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.jobs[self.jid]["state"], "done")

    def test_AC_7_1_review_on_plan_needs_draft_prs(self):
        self.w.jobs[self.jid]["drive"] = "plan"
        self.building()
        self.refused("builder", "review", "--pr", PR)
        self.prs[PR]["draft"] = True
        rc, out = self.run_("builder", "review", "--pr", PR)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.jobs[self.jid]["state"], "review")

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

    def test_AC_7_3_no_permission_no_merge_relaunch_or_flag(self):
        jid = self.plan_job()
        self.run_for(900)
        self.assertEqual(self.state(jid), "review")
        self.assertEqual(self.gh_writes("merge") + self.gh_writes("ready"), [])
        self.assertEqual(len(self.launcher.launched), 1)
        self.assertEqual([f for f in self.w.flags if f["job_id"] == jid], [])

    def test_AC_7_3_allowed_and_green_is_marked_ready_merged_at_its_head_and_done(self):
        jid = self.plan_job(merge_allowed_at="2026-12-01T10:00:00Z")
        self.run_for(300)
        self.assertEqual(self.gh_writes("ready"), [["pr", "ready", URL]])
        self.assertEqual(self.gh_writes("merge"), [["pr", "merge", URL, "--squash", "--match-head-commit", HEAD]])
        self.assertEqual(self.state(jid), "done")

    def test_AC_7_3_allowed_but_pending_ci_waits(self):
        jid = self.plan_job(PENDING, merge_allowed_at="2026-12-01T10:00:00Z")
        self.run_for(300)
        self.assertEqual(self.gh_writes("merge"), [])
        self.assertEqual(self.state(jid), "review")

    def test_AC_7_3_allowed_critical_without_the_gate_waits_and_with_it_merges(self):
        jid = self.plan_job(merge_allowed_at="2026-12-01T10:00:00Z", mode="critical")
        self.run_for(300)
        self.assertEqual(self.gh_writes("merge"), [])
        self.w.progress.append({"id": "pg", "job_id": jid, "at": self.w.now, "actor": "device:d1",
                                "text": GATE % (HEAD, URL), "issue_url": None, "pr_url": None, "step": None,
                                "of": None, "pr_urls": None})
        self.run_for(300)
        self.assertEqual(len(self.gh_writes("merge")), 1)
        self.assertEqual(self.state(jid), "done")


class BuilderArgvTest(unittest.TestCase):
    def argv(self, **job):
        j = dict({"id": "j1", "repo": "me/app", "agent": "ops-builder", "tier": "sonnet", "mode": "light"}, **job)
        return agents.command("builder", j, cwd="/tmp", session_id=SID).argv

    def test_AC_7_1_a_plan_builder_gets_merge_deny(self):
        argv = self.argv(drive="plan")
        deny = argv[argv.index("--disallowedTools") + 1:]
        self.assertIn("Bash(gh pr merge*)", deny)

    def test_AC_7_4_an_auto_light_builder_does_not(self):
        self.assertNotIn("Bash(gh pr merge*)", self.argv())
        self.assertNotIn("Bash(gh pr merge*)", self.argv(drive="auto"))


class WatchdogTest(unittest.TestCase):
    def test_AC_7_3_a_plan_job_parked_in_review_is_never_stalled(self):
        job = {"id": "j1", "state": "review", "drive": "plan", "flags": [], "questions": []}
        slot = {"role": "builder", "state": "dead", "dead_at": 0, "why": "exited"}
        self.assertIsNone(watchdog.verdict(job, slot, {}, 10 ** 6, os.path.getmtime))
        auto = dict(job, drive="auto")
        self.assertIsNotNone(watchdog.verdict(auto, slot, {}, 10 ** 6, os.path.getmtime))

    def test_AC_7_3_its_builder_ended_on_purpose_also_after_the_merge_is_allowed(self):
        job = {"id": "j1", "state": "review", "drive": "plan", "merge_allowed_at": "2026-12-01T00:00:00Z", "flags": [], "questions": []}
        slot = {"role": "builder", "state": "dead", "dead_at": 0, "why": "exited"}
        self.assertIsNone(watchdog.verdict(job, slot, {}, 10 ** 6, os.path.getmtime))


if __name__ == "__main__":
    unittest.main()
