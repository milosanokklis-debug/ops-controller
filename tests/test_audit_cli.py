"""auditors-controller step 2: `opsctl job finding`, `spawn-fix` and `target-note`, for the `auditor` role only. The
auditor comes from the job and the target from the session env, never from a flag."""
import io
import json
import os
import unittest

from opsctl import hub as hubmod, jobcli
from tests.fakes import FakeHubCli, tmpdir
from tests.memhub3 import World
from tests.test_jobcli import GOOD_HANDOFF

TARGET = "agents/builder.md"
PROOF = [{"kind": "ref", "ref": "agents/builder.md:12", "excerpt": "a 900-line prompt"}]


def proof_file(d, items=PROOF, name="proof.json"):
    p = os.path.join(d, name)
    with open(p, "w") as f:
        json.dump(items, f)
    return p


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
        self.proof = proof_file(self.tmp.name)

    def run_(self, role, *argv, target=TARGET):
        if argv[:1] == ("finding",) and self.proof and "--proof-file" not in argv:
            argv += ("--proof-file", self.proof)
        env = {"OPSCTL_ROLE": role, "OPSCTL_JOB_ID": self.jid, "OPSCTL_AUDIT_OUTCOME": self.outcome}
        if target:
            env["OPSCTL_AUDIT_TARGET"] = target
        out = io.StringIO()
        rc = jobcli.main(list(argv), env=env, hub=self.hub, out=out)
        return rc, out.getvalue()

    def finding(self, fp="fp1", role="auditor"):
        return self.run_(role, "finding", "--kind", "cost", "--fingerprint", fp, "--summary", "prompt too long")

    def handoff(self, text=GOOD_HANDOFF):
        p = os.path.join(self.tmp.name, "h.md")
        with open(p, "w") as f:
            f.write(text)
        return p

    def spawn(self, *extra):
        return self.run_("auditor", "spawn-fix", "--finding", self.w.findings[0]["id"], "--handoff-file",
                         self.handoff(), "--agent", "ops-builder", "--tier", "sonnet", "--mode", "light",
                         "--title", "T", *extra)


class FindingTest(Case):
    def test_finding_takes_auditor_from_job_and_target_from_env(self):
        rc, out = self.run_("auditor", "finding", "--kind", "cost", "--fingerprint", "fp1", "--summary", "s",
                            "--metric", "cost_usd", "--metric-agent", "ops-builder", "--baseline", "1.5",
                            "--proof-file", proof_file(self.tmp.name, [{"kind": "metric", "name": "cost_usd",
                                                                        "before": 1.5}], "m.json"))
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
    def test_spawn_fix_posts_the_handoff_and_the_jobs_repo(self):
        self.finding()
        rc, out = self.spawn()
        self.assertEqual(rc, 0, out)
        self.assertIn(("spawn_fix", self.w.findings[0]["id"]), self.hub.calls)
        fix = self.w.jobs[self.w.findings[0]["fix_job_id"]]
        self.assertEqual((fix["repo"], fix["handoff"], fix["state"]),
                         ("me/ops-controller", GOOD_HANDOFF, "approved"))
        self.assertEqual((fix["agent"], fix["tier"], fix["mode"]), ("ops-builder", "sonnet", "light"))
        self.assertIn(fix["id"], out)

    def test_spawn_fix_refuses_a_handoff_without_done_when_before_the_hub(self):
        self.finding()
        rc, out = self.run_("auditor", "spawn-fix", "--finding", self.w.findings[0]["id"], "--handoff-file",
                            self.handoff(GOOD_HANDOFF.replace("## Done when", "## Finished")), "--agent",
                            "ops-builder", "--tier", "sonnet", "--mode", "light", "--title", "T")
        self.assertEqual(rc, 2, out)
        self.assertIn("section '## Done when' is missing", out)
        self.assertIn("run opsctl job spawn-fix again", out)
        self.assertNotIn("spawn_fix", [c[0] for c in self.hub.calls])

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



class OwnerApprovalTest(Case):
    """agent-improver: every fix goes to the owner as a PLAN job that waits for approval (hub v3.61)."""
    def setUp(self):
        super().setUp()
        self.w.jobs[self.jid]["auditor"] = "agent-improver"
        self.finding()

    def test_improver_without_owner_approval_is_refused_before_the_hub(self):
        rc, out = self.spawn()
        self.assertNotEqual(rc, 0, out)
        self.assertIn("--owner-approval", out)
        self.assertNotIn("spawn_fix", [c[0] for c in self.hub.calls])

    def test_owner_approval_sends_approval_owner_and_says_so(self):
        rc, out = self.spawn("--owner-approval")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.fix_bodies[-1]["approval"], "owner")
        fix = self.w.jobs[self.w.findings[0]["fix_job_id"]]
        self.assertEqual((fix["state"], fix["drive"]), ("awaiting_approval", "plan"))
        self.assertEqual(out.strip(), "handoff sent for owner approval: %s" % fix["id"])

    def test_a_hub_without_approval_is_a_clear_error(self):
        self.w.fix_approval = False
        rc, out = self.spawn("--owner-approval")
        self.assertEqual(rc, 1, out)
        self.assertIn("v3.61", out)
        self.assertIsNone(self.w.findings[0]["fix_job_id"])

    def test_agent_audit_still_starts_an_approved_job_without_the_flag(self):
        self.w.jobs[self.jid]["auditor"] = "agent-audit"
        rc, out = self.spawn()
        self.assertEqual(rc, 0, out)
        self.assertNotIn("approval", self.w.fix_bodies[-1])
        self.assertEqual(self.w.jobs[self.w.findings[0]["fix_job_id"]]["state"], "approved")

class ProposeProjectTest(Case):
    """hub-improver (job 71c23f27 step 3): its findings document becomes one hub project, the owner approves it."""
    def setUp(self):
        super().setUp()
        self.w.jobs[self.jid].update(auditor="hub-improver", agent="hub-improver", related_repos=["me/ops-hub"])

    def propose(self, role="auditor", text="# Hub Improver\n## 1. Trim prompts\nProof: agents/builder.md:12"):
        return self.run_(role, "propose-project", "--title", "Hub Improver: December", "--proposal-file",
                         self.handoff(text), target="system")

    def test_posts_once_with_the_job_key_and_its_repos(self):
        rc, out = self.propose()
        self.assertEqual(rc, 0, out)
        self.assertEqual([c for c in self.hub.calls if c[0] == "propose_project"], [("propose_project", self.jid)])
        self.assertEqual(self.w.proposals, [(self.jid, {
            "title": "Hub Improver: December", "proposal": "# Hub Improver\n## 1. Trim prompts\nProof: agents/builder.md:12",
            "repos": ["me/ops-controller", "me/ops-hub"], "idempotency_key": "hub-improver:%s" % self.jid})])
        self.assertIn("project P", out)

    def test_other_auditors_are_refused_without_posting(self):
        for auditor in ("agent-improver", "agent-audit", "hub-audit"):
            with self.subTest(auditor=auditor):
                self.w.jobs[self.jid]["auditor"] = auditor
                rc, out = self.propose()
                self.assertNotEqual(rc, 0, out)
                self.assertIn("hub-improver", out)
        self.assertNotIn("propose_project", [c[0] for c in self.hub.calls])
        self.assertEqual(self.w.proposals, [])

    def test_another_auditors_session_is_refused_without_calling_the_hub(self):
        for target in ("agents/builder.md", None):
            with self.subTest(target=target):
                rc, out = self.run_("auditor", "propose-project", "--title", "T", "--proposal-file", self.handoff(),
                                    target=target)
                self.assertNotEqual(rc, 0, out)
        self.assertEqual([c for c in self.hub.calls if c[0] != "claim"], [])

    def test_other_roles_are_refused_without_calling_the_hub(self):
        for role in ("builder", "qualifier", "steven", "devops"):
            with self.subTest(role=role):
                rc, out = self.propose(role=role)
                self.assertNotEqual(rc, 0, out)
        self.assertEqual([c for c in self.hub.calls if c[0] != "claim"], [])

    def test_an_empty_proposal_is_refused_before_the_hub(self):
        rc, out = self.propose(text="  \n")
        self.assertNotEqual(rc, 0, out)
        self.assertEqual(self.w.proposals, [])

    def test_spawn_fix_is_refused_before_the_hub(self):
        self.finding()
        for extra in ((), ("--owner-approval",)):
            with self.subTest(extra=extra):
                rc, out = self.spawn(*extra)
                self.assertNotEqual(rc, 0, out)
                self.assertIn("propose-project", out)
        self.assertNotIn("spawn_fix", [c[0] for c in self.hub.calls])

    def test_a_hub_without_the_route_is_a_clear_error(self):
        self.w.propose_route = False
        rc, out = self.propose()
        self.assertEqual(rc, 1, out)
        self.assertIn("v3.65", out)


class ProposeProjectHubTest(unittest.TestCase):
    def test_propose_project_posts_to_the_holder_route(self):
        tmp = tmpdir()
        self.addCleanup(tmp.cleanup)
        fake = FakeHubCli(tmp.name)
        fake.respond("POST", "/queue/J1/project", [201, {"id": "P1"}])
        body = {"title": "T", "proposal": "P", "repos": ["me/a"], "idempotency_key": "hub-improver:J1"}
        self.assertEqual(hubmod.CliHub(cli="ops-hub", env=fake.env).propose_project("J1", body), {"id": "P1"})
        self.assertEqual([(c[1], c[2], json.loads(c[3])) for c in fake.calls()], [("POST", "/queue/J1/project", body)])


class FindingProofTest(Case):
    """proof-first step 4: a finding carries its proof; refusals come before any hub call and name the flag."""
    def test_a_finding_without_proof_file_is_refused_before_the_hub(self):
        self.proof = None
        rc, out = self.finding()
        self.assertNotEqual(rc, 0)
        self.assertIn("--proof-file", out)
        self.assertEqual([c for c in self.hub.calls if c[0] == "post_finding"], [])

    def test_the_posted_body_holds_the_proof(self):
        rc, out = self.finding()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.findings[0]["proof"], PROOF)

    def test_a_bad_proof_file_is_refused_naming_the_flag(self):
        rc, out = self.run_("auditor", "finding", "--kind", "cost", "--fingerprint", "x", "--summary", "s",
                            "--proof-file", proof_file(self.tmp.name, [{"kind": "ref", "ref": "no-line"}], "bad.json"))
        self.assertNotEqual(rc, 0)
        self.assertIn("--proof-file", out)
        self.assertEqual(self.w.findings, [])

    def test_a_baseline_without_a_metric_item_is_refused(self):
        rc, out = self.run_("auditor", "finding", "--kind", "cost", "--fingerprint", "x", "--summary", "s",
                            "--metric", "cost_usd", "--baseline", "1.5")
        self.assertNotEqual(rc, 0)
        self.assertIn("--baseline", out)
        self.assertIn("metric", out)
        self.assertEqual(self.w.findings, [])

    def test_a_baseline_with_a_metric_item_is_filed(self):
        items = [{"kind": "metric", "name": "cost_usd", "before": 1.5}]
        rc, out = self.run_("auditor", "finding", "--kind", "cost", "--fingerprint", "x", "--summary", "s",
                            "--metric", "cost_usd", "--baseline", "1.5",
                            "--proof-file", proof_file(self.tmp.name, items, "m.json"))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.findings[0]["proof"], items)

    def test_spawn_fix_for_an_unproven_finding_says_to_file_it_again(self):
        self.finding()
        self.w.findings[0]["proof"] = None
        rc, out = self.spawn()
        self.assertNotEqual(rc, 0)
        self.assertIn("unproven", out)
        self.assertIn("--proof-file", out)
        self.assertIsNone(self.w.findings[0]["fix_job_id"])


class ProposalProofTest(Case):
    def setUp(self):
        super().setUp()
        self.w.jobs[self.jid].update(auditor="hub-improver", agent="hub-improver", related_repos=["me/ops-hub"])

    def test_a_section_without_a_proof_line_is_refused_naming_it(self):
        text = "# Hub Improver\n## 1. Trim prompts\nProof: a.md:3\n## 2. Cache stats\nno proof here"
        rc, out = self.run_("auditor", "propose-project", "--title", "T", "--proposal-file", self.handoff(text),
                            target="system")
        self.assertNotEqual(rc, 0)
        self.assertIn("## 2. Cache stats", out)
        self.assertIn("Proof:", out)
        self.assertEqual(self.w.proposals, [])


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


class SelftestModeTest(unittest.TestCase):
    """auditors-selftest step 3: with OPSCTL_SELFTEST_DIR the session's commands write local files; the hub sees
    only the dry-run fix."""

    def setUp(self):
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.w = World()
        self.hub = self.w.device("d1", "hub")
        self.dir = self.tmp.name
        self.outcome = os.path.join(self.dir, "outcome")
        self.handoff = os.path.join(self.dir, "h.md")
        with open(self.handoff, "w") as f:
            f.write(GOOD_HANDOFF)
        self.proof = proof_file(self.dir)

    def run_(self, *argv):
        if argv[:1] == ("finding",) and "--proof-file" not in argv:
            argv += ("--proof-file", self.proof)
        env = {"OPSCTL_ROLE": "auditor", "OPSCTL_JOB_ID": "selftest", "OPSCTL_SELFTEST_DIR": self.dir,
               "OPSCTL_SELFTEST_AUDITOR": "agent-audit", "OPSCTL_AUDIT_TARGET": "agents/selftest-fixture.md",
               "OPSCTL_AUDIT_OUTCOME": self.outcome}
        out = io.StringIO()
        return jobcli.main(list(argv), env=env, hub=self.hub, out=out), out.getvalue()

    def lines(self, name):
        with open(os.path.join(self.dir, name)) as f:
            return [json.loads(l) for l in f]

    def test_finding_spawn_fix_and_target_note_stay_local_but_the_dry_run_fix(self):
        rc, out = self.run_("finding", "--kind", "cost", "--fingerprint", "model-switch", "--summary", "breaks cache")
        self.assertEqual((rc, out.strip()), (0, "finding selftest-1 filed"))
        rc, out = self.run_("finding", "--kind", "duplicate", "--fingerprint", "dup", "--summary", "repeated")
        self.assertIn("selftest-2", out)
        rc, out = self.run_("spawn-fix", "--finding", "selftest-1", "--handoff-file", self.handoff, "--agent",
                            "ops-builder", "--tier", "sonnet", "--mode", "light", "--title", "T")
        self.assertEqual(rc, 0, out)
        rc, out = self.run_("target-note", "--outcome", "fixed", "--text", "fix validated")
        self.assertEqual(rc, 0, out)
        got = self.lines("findings.jsonl")
        self.assertEqual([(f["kind"], f["fingerprint"], f["summary"]) for f in got],
                         [("cost", "model-switch", "breaks cache"), ("duplicate", "dup", "repeated")])
        self.assertEqual(got[0]["target"], "agents/selftest-fixture.md")
        self.assertEqual(got[0]["proof"], PROOF)
        fixes = self.lines("fixes.jsonl")
        self.assertEqual((len(fixes), fixes[0]["ok"], fixes[0]["job"]["repo"]),
                         (1, True, "milosanokklis-debug/ops-controller"))
        with open(self.outcome) as f:
            self.assertEqual(f.read(), "fixed")
        self.assertEqual([c for c in self.hub.calls if c[0] != "view"], [("spawn_fix", "selftest", "dry_run")])
        self.assertEqual((self.w.findings, self.w.target_notes, self.w.jobs), ([], [], {}))

    def test_progress_is_refused_in_self_test_mode(self):
        rc, out = self.run_("progress", "--text", "working")
        self.assertEqual(rc, 2, out)
        self.assertEqual(self.hub.calls, [])

    def test_a_refused_dry_run_fix_is_recorded_not_raised(self):
        self.w.auditors_on.clear()
        self.hub.lane = "work"  # the hub answers 403 forbidden
        rc, out = self.run_("spawn-fix", "--finding", "selftest-1", "--handoff-file", self.handoff, "--agent",
                            "ops-builder", "--tier", "sonnet", "--mode", "light", "--title", "T")
        self.assertEqual(rc, 1, out)
        fixes = self.lines("fixes.jsonl")
        self.assertEqual(fixes[0]["ok"], False)
        self.assertIn("403", fixes[0]["error"])


if __name__ == "__main__":
    unittest.main()


class LongTargetNoteTest(unittest.TestCase):
    """Job 046b069c step 5: `target-note --text-file`, and target notes capped at 10,000 characters."""

    def setUp(self):
        from opsctl.hub import CliHub
        from tests.fakes import FakeHubCli
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.fake = FakeHubCli(self.tmp.name)
        self.fake.respond("GET", "/jobs/j1", [200, {"id": "j1", "auditor": "agent-improver"}])
        self.hub = CliHub(cli="ops-hub", env=self.fake.env)
        self.env = {"OPSCTL_ROLE": "auditor", "OPSCTL_JOB_ID": "j1", "OPSCTL_AUDIT_TARGET": TARGET,
                    "OPSCTL_AUDIT_OUTCOME": os.path.join(self.tmp.name, "outcome")}

    def note(self, *argv):
        out = io.StringIO()
        rc = jobcli.main(["target-note", "--outcome", "nothing", *argv], env=self.env, hub=self.hub, out=out)
        posts = [json.loads(c[3]) for c in self.fake.calls() if c[1] == "POST" and c[2] == "/admin/target-notes"]
        return rc, posts

    def file(self, n):
        p = os.path.join(self.tmp.name, "note.md")
        with open(p, "w") as f:
            f.write("x" * n)
        return p

    def test_a_9000_character_file_is_sent_whole(self):
        rc, posts = self.note("--text-file", self.file(9000))
        self.assertEqual(rc, 0)
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["text"], "[nothing to do] " + "x" * 9000)

    def test_a_12000_character_file_is_cut_to_10000(self):
        rc, posts = self.note("--text-file", self.file(12000))
        self.assertEqual(rc, 0)
        self.assertEqual(len(posts[0]["text"]), 10000)

    def test_text_and_text_file_are_exclusive(self):
        self.assertEqual(self.note("--text", "a", "--text-file", self.file(5)), (2, []))
        self.assertEqual(self.note(), (2, []))

    def test_text_still_works(self):
        rc, posts = self.note("--text", "fine")
        self.assertEqual(posts[0]["text"], "[nothing to do] fine")
