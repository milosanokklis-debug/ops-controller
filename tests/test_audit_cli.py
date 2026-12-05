"""auditors-controller step 2: `opsctl job finding`, `spawn-fix` and `target-note`, for the `auditor` role only. The
auditor comes from the job and the target from the session env, never from a flag."""
import io
import os
import unittest

from opsctl import jobcli
from tests.fakes import tmpdir
from tests.memhub3 import World

TARGET = "agents/builder.md"


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.w = World()
        self.hub = self.w.device("d1", "hub")
        self.jid = self.w.create_job("hub", "me/ops-controller", "Audit cycle: agent-audit", "p",
                                     auditor="agent-audit", agent="agent-audit", tier="opus")
        self.w.jobs[self.jid]["state"] = "approved"
        self.hub.claim_stage("audit")
        self.outcome = os.path.join(self.tmp.name, "outcome")

    def run_(self, role, *argv, target=TARGET):
        env = {"OPSCTL_ROLE": role, "OPSCTL_JOB_ID": self.jid, "OPSCTL_AUDIT_OUTCOME": self.outcome}
        if target:
            env["OPSCTL_AUDIT_TARGET"] = target
        out = io.StringIO()
        rc = jobcli.main(list(argv), env=env, hub=self.hub, out=out)
        return rc, out.getvalue()

    def finding(self, fp="fp1", role="auditor"):
        return self.run_(role, "finding", "--kind", "cost", "--fingerprint", fp, "--summary", "prompt too long", **kw)


class FindingTest(Case):
    def test_finding_takes_auditor_from_job_and_target_from_env(self):
        rc, out = self.run_("auditor", "finding", "--kind", "cost", "--fingerprint", "fp1", "--summary", "s",
                            "--metric", "cost_usd", "--metric-agent", "ops-builder", "--baseline", "1.5")
        self.assertEqual(rc, 0, out)
        f = self.w.findings[0]
        self.assertEqual((f["auditor"], f["target"]), ("agent-audit", TARGET))
        self.assertEqual((f["metric"], f["baseline"]), ({"name": "cost_usd", "agent": "ops-builder"}, 1.5))
        self.assertIn(f["id"], out)

    def test_existing_open_finding_prints_its_id(self):
        self.finding()
        rc, out = self.finding()
        self.assertEqual(rc, 0)
        self.assertIn(self.w.findings[0]["id"], out)
        self.assertEqual(len(self.w.findings), 1)

    def test_duplicate_409_is_skipped_with_exit_0(self):
        self.finding()
        f = self.w.findings[0]
        self.hub.spawn_fix(f["id"], {"repo": "me/ops-controller", "title": "T", "prompt": "T", "handoff": "# H",
                                     "agent": "ops-builder", "tier": "sonnet"})
        rc, out = self.finding()
        self.assertEqual((rc, out.strip()), (0, "duplicate: skipped"))

    def test_no_target_in_env_is_refused(self):
        rc, out = self.run_("auditor", "finding", "--kind", "cost", "--fingerprint", "x", "--summary", "s",
                            target=None)
        self.assertEqual(rc, 2, out)
        self.assertEqual(self.w.findings, [])

    def test_builder_may_not_file_a_finding(self):
        rc, out = self.finding(role="builder")
        self.assertEqual(rc, 2)
        self.assertIn("may not run `finding`", out)
        self.assertEqual(self.w.findings, [])

    def test_auditor_may_not_merge_or_qualify(self):
        self.assertEqual(self.run_("auditor", "done", "--pr", "https://github.com/me/r/pull/1")[0], 2)


class SpawnFixTest(Case):
    def handoff(self, text="# Fix\nGoal: shorter prompt"):
        p = os.path.join(self.tmp.name, "h.md")
        with open(p, "w") as f:
            f.write(text)
        return p

    def spawn(self, *extra):
        return self.run_("auditor", "spawn-fix", "--finding", self.w.findings[0]["id"], "--handoff-file",
                         self.handoff(), "--agent", "ops-builder", "--tier", "sonnet", "--mode", "light",
                         "--title", "T", *extra)

    def test_spawn_fix_posts_the_handoff_and_the_jobs_repo(self):
        self.finding()
        rc, out = self.spawn()
        self.assertEqual(rc, 0, out)
        self.assertIn(("spawn_fix", self.w.findings[0]["id"]), self.hub.calls)
        fix = self.w.jobs[self.w.findings[0]["fix_job_id"]]
        self.assertEqual((fix["repo"], fix["handoff"], fix["state"]),
                         ("me/ops-controller", "# Fix\nGoal: shorter prompt", "approved"))
        self.assertEqual((fix["agent"], fix["tier"], fix["mode"]), ("ops-builder", "sonnet", "light"))
        self.assertIn(fix["id"], out)

    def test_spawn_fix_refuses_a_bad_agent_before_the_hub(self):
        self.finding()
        rc, out = self.run_("auditor", "spawn-fix", "--finding", self.w.findings[0]["id"], "--handoff-file",
                            self.handoff(), "--agent", "qa-kevin", "--tier", "sonnet", "--mode", "light",
                            "--title", "T")
        self.assertEqual(rc, 2, out)
        self.assertNotIn("spawn_fix", [c[0] for c in self.hub.calls])

    def test_a_second_spawn_fix_is_a_hub_error_without_traceback(self):
        self.finding()
        self.spawn()
        rc, out = self.spawn()
        self.assertEqual(rc, 1)
        self.assertIn("duplicate", out)
        self.assertNotIn("Traceback", out)


class TargetNoteTest(Case):
    def test_nothing_outcome_is_posted_and_written(self):
        rc, out = self.run_("auditor", "target-note", "--outcome", "nothing", "--text", "all fine")
        self.assertEqual(rc, 0, out)
        self.assertEqual([(n["target"], n["text"]) for n in self.w.target_notes], [(TARGET, "[nothing to do] all fine")])
        with open(self.outcome) as f:
            self.assertEqual(f.read(), "nothing")

    def test_fixed_outcome(self):
        self.run_("auditor", "target-note", "--outcome", "fixed", "--text", "fix job started")
        self.assertEqual(self.w.target_notes[0]["text"], "[fixed] fix job started")
        with open(self.outcome) as f:
            self.assertEqual(f.read(), "fixed")


if __name__ == "__main__":
    unittest.main()
