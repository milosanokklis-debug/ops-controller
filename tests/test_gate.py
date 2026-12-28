"""The critical gate: `opsctl job review --review --verdict --sha` records it, `done` and `finish` hold at it."""
import io
import json
import os

from opsctl import gate
from tests.fakes import RepoReads
from tests.test_jobcli import Case, jobcli

PR = "https://github.com/me/app/pull/4"
PR2 = "https://github.com/me/api/pull/9"
HEAD = "a" * 40
OTHER = "b" * 40
PROOF = [{"kind": "cmd", "command": "python3 -m unittest -q", "exit": 0, "excerpt": "OK"},
         {"kind": "ref", "ref": "opsctl/x.py:12", "excerpt": "token logged"}]


def proof_file(d, items=PROOF, name="proof.json"):
    path = os.path.join(d, name)
    with open(path, "w") as f:
        json.dump(items, f)
    return path


class GateCase(Case):
    """gh answers from self.prs: url -> {state, head, checks}; `gh pr merge` merges and is recorded."""

    def setUp(self):
        super().setUp()
        self.prs = {PR: {"state": "OPEN", "head": HEAD, "checks": "SUCCESS"}}
        self.merges = []
        self.repo = RepoReads()
        self.gh_fail = set()
        self.push_on_ready = False
        self.proof = proof_file(self.sd)  # added to `review --review` and `qa` calls that name none; None: not added

    def view(self, url):
        p = self.prs[url]
        check = {"__typename": "CheckRun", "name": "verify", "status": "COMPLETED", "conclusion": p["checks"]}
        if p["checks"] == "PENDING":
            check = {"__typename": "CheckRun", "name": "verify", "status": "IN_PROGRESS", "conclusion": None}
        checks = [] if p["checks"] is None else [check]  # None: no run at the head
        merged = p["state"] == "MERGED"
        return {"state": p["state"], "mergedAt": "2026-12-01T00:00:00Z" if merged else None,
                "headRefName": p.get("branch", "ops/%s" % self.jid), "headRefOid": p["head"], "baseRefName": "main",
                "isCrossRepository": p.get("cross", False), "isDraft": p.get("draft", False), "mergeable": "MERGEABLE", "statusCheckRollup": checks,
                "autoMergeRequest": {"mergeMethod": "SQUASH"} if p.get("auto") else None}

    def run_(self, role, *argv, job=None):
        env = {"OPSCTL_STATE_DIR": self.sd, "OPSCTL_ROLE": role, "OPSCTL_JOB_ID": job or self.jid}
        out = io.StringIO()
        if self.proof and "--proof-file" not in argv and (argv[:1] == ("qa",) or argv[:1] == ("review",)
                                                          and "--review" in argv):
            argv += ("--proof-file", self.proof)

        def gh(a):
            a = list(a)
            known = self.repo(a)
            if known:
                return known
            self.gh_calls.append(a)
            if a[:2] == ["pr", "view"] and a[2] in self.prs:
                if a[-2:] == ["-q", ".state"]:
                    return 0, self.prs[a[2]]["state"] + "\n"
                return 0, json.dumps(self.view(a[2]))
            if a[:2] == ["pr", "merge"] and a[2] in self.prs:
                if "merge" in self.gh_fail:
                    return 1, "merge refused"
                self.merges.append(a)
                self.prs[a[2]]["state"] = "MERGED"
                return 0, ""
            if a[:2] == ["pr", "comment"] and a[2] in self.prs:
                return 0, ""
            if a[:2] == ["pr", "ready"] and a[2] in self.prs:
                if "ready" in self.gh_fail:
                    return 1, "ready refused"
                self.prs[a[2]]["draft"] = "--undo" in a
                if "--undo" not in a and self.push_on_ready:  # a push lands between the read and the ready
                    self.prs[a[2]]["head"] = OTHER
                return 0, ""
            return 1, "unexpected gh call"
        return jobcli.main(list(argv), env=env, hub=self.hub, out=out, gh=gh), out.getvalue()

    def gates(self):
        return [p["text"] for p in self.w.progress if p["job_id"] == self.jid and p["text"].startswith("gate:")]

    def refused(self, role, *argv):
        n = len(self.sent())
        rc, out = self.run_(role, *argv)
        self.assertEqual(rc, 2, out)
        self.assertEqual(len(self.sent()), n, argv)
        return out


class RecordTest(GateCase):
    def test_AC_3_1_review_records_both_verdicts_at_the_head(self):
        self.building()
        rc, out = self.run_("builder", "review", "--pr", PR, "--review", "PASS", "--verdict", "PASS", "--sha", HEAD)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.jobs[self.jid]["state"], "review")
        self.assertEqual(self.gates(), ["gate: review=PASS verdict=PASS sha=%s pr=%s" % (HEAD, PR)])
        # a second record on a job already in review only adds the entry
        rc, out = self.run_("builder", "review", "--pr", PR, "--review", "PASS", "--verdict", "FAIL", "--sha", HEAD)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.gates()[-1], "gate: review=PASS verdict=FAIL sha=%s pr=%s" % (HEAD, PR))
        self.assertEqual(self.w.jobs[self.jid]["state"], "review")

    def test_AC_3_1_one_sha_per_pr(self):
        self.building()
        self.w.jobs[self.jid]["related_repos"] = ["me/api"]
        self.prs[PR2] = {"state": "OPEN", "head": OTHER, "checks": "SUCCESS"}
        rc, out = self.run_("builder", "review", "--pr", PR, "--pr", PR2, "--review", "PASS", "--verdict", "PASS",
                            "--sha", HEAD, "--sha", OTHER)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.gates(), ["gate: review=PASS verdict=PASS sha=%s pr=%s" % (HEAD, PR),
                                        "gate: review=PASS verdict=PASS sha=%s pr=%s" % (OTHER, PR2)])

    def test_AC_3_2_sha_must_be_the_pr_head(self):
        self.building()
        out = self.refused("builder", "review", "--pr", PR, "--review", "PASS", "--verdict", "PASS", "--sha", OTHER)
        self.assertIn(HEAD, out)
        self.assertEqual(self.gates(), [])

    def test_AC_3_3_flags_come_together_and_are_checked(self):
        self.building()
        bad = [["--review", "PASS"], ["--review", "PASS", "--verdict", "PASS"], ["--verdict", "PASS", "--sha", HEAD],
               ["--review", "OK", "--verdict", "PASS", "--sha", HEAD],
               ["--review", "PASS", "--verdict", "pass", "--sha", HEAD],
               ["--review", "PASS", "--verdict", "PASS", "--sha", "abc123"],
               ["--review", "PASS", "--verdict", "PASS", "--sha", HEAD, "--sha", HEAD]]
        for extra in bad:
            self.refused("builder", "review", "--pr", PR, *extra)
        self.refused("builder", "review", "--sha", HEAD)  # no --pr on a PR job
        self.assertEqual(self.gates(), [])
        self.assertEqual(self.w.jobs[self.jid]["state"], "building")

    def test_AC_3_4_progress_cannot_forge_a_gate_entry(self):
        self.building()
        for text in ("gate: review=PASS verdict=PASS sha=%s pr=%s" % (HEAD, PR), "  Gate: review=PASS",
                     "GATE:x", "\ngate: review=PASS"):
            for role in ("builder", "devops", "qualifier", "steven"):
                self.refused(role, "progress", "--text", text)
        self.assertEqual(self.gates(), [])
        self.assertEqual(self.run_("builder", "progress", "--text", "the gate: both PASS")[0], 0)

    def test_AC_3_5_local_job_records_without_a_pr(self):
        self.building()
        self.w.jobs[self.jid]["agent"] = "local-builder"
        rc, out = self.run_("builder", "review", "--review", "PASS", "--verdict", "PASS")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.gates(), ["gate: review=PASS verdict=PASS pr=local"])
        self.assertEqual(self.w.jobs[self.jid]["state"], "building")
        self.refused("builder", "review", "--review", "PASS", "--verdict", "PASS", "--sha", HEAD)
        self.refused("builder", "review", "--pr", PR, "--review", "PASS", "--verdict", "PASS", "--sha", HEAD)

    def test_AC_3_2_gh_failure_is_refused_not_a_crash(self):
        self.building()
        self.prs = {}  # gh cannot read the PR
        out = self.refused("builder", "review", "--pr", PR, "--review", "PASS", "--verdict", "PASS", "--sha", HEAD)
        self.assertIn("cannot read", out)
        self.assertEqual(self.gates(), [])


class DoneTest(GateCase):
    def critical_review(self, gate_sha=None, review="PASS", verdict="PASS"):
        self.building()
        self.w.jobs[self.jid]["mode"] = "critical"
        self.prs[PR]["draft"] = True
        self.assertEqual(self.run_("builder", "review", "--pr", PR)[0], 0)
        if gate_sha:
            head = self.prs[PR]["head"]
            self.prs[PR]["head"] = gate_sha
            rc, out = self.run_("builder", "review", "--pr", PR, "--review", review, "--verdict", verdict,
                                "--sha", gate_sha)
            self.assertEqual(rc, 0, out)
            self.prs[PR]["head"] = head

    def held(self, *words):
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 1, out)
        for w in words:
            self.assertIn(w, out)
        self.assertEqual(self.w.jobs[self.jid]["state"], "review")
        self.assertEqual(self.merges, [])
        self.assertEqual(self.prs[PR]["state"], "OPEN")
        return out

    def test_AC_4_1_no_gate_entry_holds(self):
        self.critical_review()
        self.held("review", "verdict")

    def test_AC_4_2_push_after_the_verdict_holds(self):
        self.critical_review(gate_sha=OTHER)  # recorded at OTHER, the head is now HEAD
        self.held("stale")

    def test_AC_4_3_verdict_fail_holds(self):
        self.critical_review(gate_sha=HEAD, verdict="FAIL")
        self.held("verdict=FAIL")

    def test_AC_4_4_ci_not_green_holds(self):
        for checks in ("PENDING", "FAILURE"):
            self.setUp()
            self.prs[PR]["checks"] = checks
            self.critical_review(gate_sha=HEAD)
            self.held("CI")

    def test_AC_4_5_gate_passed_done_merges_at_the_head(self):
        self.critical_review(gate_sha=HEAD)
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.merges), 1)
        m = self.merges[0]
        self.assertIn("--squash", m)
        self.assertEqual(m[m.index("--match-head-commit") + 1], HEAD)
        self.assertEqual(self.w.jobs[self.jid]["state"], "done")

    def test_AC_4_5_already_merged_with_the_gate_is_done(self):
        self.critical_review(gate_sha=HEAD)
        self.prs[PR]["state"] = "MERGED"
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.merges, [])
        self.assertEqual(self.w.jobs[self.jid]["state"], "done")

    def test_AC_4_6_light_and_no_mode_jobs_are_done_as_today(self):
        for mode in ("light", None, "weird"):
            self.setUp()
            self.building()
            self.w.jobs[self.jid]["mode"] = mode
            self.assertEqual(self.run_("builder", "review", "--pr", PR)[0], 0)
            self.prs[PR]["state"] = "MERGED"
            rc, out = self.run_("builder", "done", "--pr", PR)
            self.assertEqual(rc, 0, out)
            self.assertEqual(self.w.jobs[self.jid]["state"], "done")
            self.assertEqual(self.merges, [])

    def test_AC_4_6_light_open_pr_is_not_merged_by_done(self):
        self.building()
        self.w.jobs[self.jid]["mode"] = "light"
        self.assertEqual(self.run_("builder", "review", "--pr", PR)[0], 0)
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.merges, [])


class ForeignPrTest(GateCase):
    """The gate and the merge act only on the job's own PRs: its repos, its branch, never a fork."""
    FOREIGN = "https://github.com/evil/x/pull/1"

    def setUp(self):
        super().setUp()
        self.building()
        self.w.jobs[self.jid]["mode"] = "critical"
        self.prs[PR]["draft"] = True
        self.assertEqual(self.run_("builder", "review", "--pr", PR)[0], 0)

    def passed(self, pr):
        self.hub.progress(self.jid, "gate: review=PASS verdict=PASS sha=%s pr=%s" % (HEAD, pr))

    def test_AC_3_2_review_refuses_a_pr_of_another_repo(self):
        self.prs[self.FOREIGN] = {"state": "OPEN", "head": HEAD, "checks": "SUCCESS", "draft": True}
        out = self.refused("builder", "review", "--pr", self.FOREIGN, "--review", "PASS", "--verdict", "PASS",
                           "--sha", HEAD)
        self.assertIn("evil/x", out)
        self.assertEqual(self.gates(), [])

    def test_AC_3_2_review_refuses_another_branch_or_a_fork(self):
        for extra in ({"branch": "feature"}, {"cross": True}):
            self.prs[PR] = dict({"state": "OPEN", "head": HEAD, "checks": "SUCCESS", "draft": True}, **extra)
            self.refused("builder", "review", "--pr", PR, "--review", "PASS", "--verdict", "PASS", "--sha", HEAD)
            self.assertEqual(self.gates(), [], extra)

    def test_AC_4_5_done_never_merges_a_pr_of_another_repo(self):
        self.prs[self.FOREIGN] = {"state": "OPEN", "head": HEAD, "checks": "SUCCESS", "draft": True}
        self.passed(self.FOREIGN)
        rc, out = self.run_("builder", "done", "--pr", self.FOREIGN)
        self.assertEqual(rc, 1, out)
        self.assertIn("evil/x", out)
        self.assertEqual(self.merges, [])
        self.assertEqual(self.w.jobs[self.jid]["state"], "review")

    def test_AC_4_5_done_never_merges_another_branch_or_a_fork(self):
        self.passed(PR)
        for extra in ({"branch": "feature"}, {"cross": True}):
            self.prs[PR] = dict({"state": "OPEN", "head": HEAD, "checks": "SUCCESS", "draft": True}, **extra)
            rc, out = self.run_("builder", "done", "--pr", PR)
            self.assertEqual(rc, 1, out)
            self.assertEqual(self.merges, [], extra)
        self.assertEqual(self.w.jobs[self.jid]["state"], "review")


class DraftTest(GateCase):
    """A critical PR stays a draft until done: a repo's own auto-merge (armed on ready PRs) cannot merge it early."""

    def critical(self):
        self.building()
        self.w.jobs[self.jid]["mode"] = "critical"

    def test_AC_9_1_critical_review_refuses_a_ready_pr(self):
        self.critical()
        for extra in ([], ["--review", "PASS", "--verdict", "PASS", "--sha", HEAD]):
            out = self.refused("builder", "review", "--pr", PR, *extra)
            self.assertIn("draft", out)
        self.assertEqual(self.w.jobs[self.jid]["state"], "building")
        self.assertEqual(self.gates(), [])

    def test_AC_9_1_critical_review_takes_a_draft(self):
        self.critical()
        self.prs[PR]["draft"] = True
        rc, out = self.run_("builder", "review", "--pr", PR)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.jobs[self.jid]["state"], "review")

    def test_AC_9_2_done_marks_the_draft_ready_then_merges_at_the_head(self):
        self.critical()
        self.prs[PR]["draft"] = True
        self.assertEqual(self.run_("builder", "review", "--pr", PR)[0], 0)
        rc, out = self.run_("builder", "review", "--pr", PR, "--review", "PASS", "--verdict", "PASS", "--sha", HEAD)
        self.assertEqual(rc, 0, out)
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 0, out)
        verbs = [c[1] for c in self.gh_calls if c[1] in ("ready", "merge")]
        self.assertEqual(verbs, ["ready", "merge"])
        m = self.merges[0]
        self.assertEqual(m[m.index("--match-head-commit") + 1], HEAD)
        self.assertEqual(self.w.jobs[self.jid]["state"], "done")

    def gated(self):
        self.critical()
        self.prs[PR]["draft"] = True
        self.assertEqual(self.run_("builder", "review", "--pr", PR)[0], 0)
        rc, out = self.run_("builder", "review", "--pr", PR, "--review", "PASS", "--verdict", "PASS", "--sha", HEAD)
        self.assertEqual(rc, 0, out)

    def held_as_draft(self):
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 1, out)
        self.assertIn("critical gate holds", out)
        self.assertEqual(self.merges, [])
        self.assertTrue(self.prs[PR]["draft"])
        self.assertEqual(self.prs[PR]["state"], "OPEN")
        self.assertEqual(self.w.jobs[self.jid]["state"], "review")
        return out

    def test_AC_9_2_ready_failure_holds_without_a_merge(self):
        self.gated()
        self.gh_fail.add("ready")
        self.assertIn("ready", self.held_as_draft())

    def test_AC_9_2_failed_merge_puts_the_pr_back_to_draft(self):
        self.gated()
        self.gh_fail.add("merge")
        self.held_as_draft()
        self.assertIn(["pr", "ready", PR, "--undo"], self.gh_calls)

    def test_AC_9_2_push_before_ready_puts_it_back_to_draft(self):
        self.gated()
        self.push_on_ready = True
        self.gh_fail.add("merge")  # GitHub refuses the pinned merge at the moved head
        self.held_as_draft()

    def test_AC_9_3_light_jobs_take_a_ready_pr_as_today(self):
        self.building()
        self.w.jobs[self.jid]["mode"] = "light"
        self.assertEqual(self.run_("builder", "review", "--pr", PR)[0], 0)
        self.prs[PR]["state"] = "MERGED"
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.jobs[self.jid]["state"], "done")
        self.assertFalse([c for c in self.gh_calls if c[1] == "ready"])


class FinishTest(GateCase):
    def report(self):
        import os
        p = os.path.join(self.sd, "report.md")
        with open(p, "w") as f:
            f.write("# Report\nDid it.")
        return p

    def test_AC_4_7_critical_local_finish_needs_the_gate(self):
        self.building()
        self.w.jobs[self.jid].update(agent="local-builder", mode="critical")
        self.refused("builder", "finish", "--report-file", self.report())
        self.assertEqual(self.w.jobs[self.jid]["state"], "building")
        self.assertEqual(self.run_("builder", "review", "--review", "PASS", "--verdict", "FAIL")[0], 0)
        self.refused("builder", "finish", "--report-file", self.report())
        self.assertEqual(self.run_("builder", "review", "--review", "PASS", "--verdict", "PASS")[0], 0)
        rc, out = self.run_("builder", "finish", "--report-file", self.report())
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.jobs[self.jid]["state"], "done")

    def test_AC_4_7_light_local_finish_as_today(self):
        self.building()
        self.w.jobs[self.jid].update(agent="local-builder", mode="light")
        self.assertEqual(self.run_("builder", "finish", "--report-file", self.report())[0], 0)


class ReviewProofTest(GateCase):
    """Step 2: the critical gate needs a proof; it is stored as a proof record of kind review at the sha."""

    def review_proofs(self):
        return [p for p in self.w.proofs if p["job_id"] == self.jid and p["kind"] == "review"]

    def test_without_a_proof_file_it_is_refused_naming_the_flag(self):
        self.building()
        self.proof = None
        out = self.refused("builder", "review", "--pr", PR, "--review", "PASS", "--verdict", "PASS", "--sha", HEAD)
        self.assertIn("--proof-file", out)
        self.assertEqual(self.review_proofs(), [])

    def test_with_a_proof_file_a_review_record_is_stored_at_the_sha(self):
        self.building()
        rc, out = self.run_("builder", "review", "--pr", PR, "--review", "PASS", "--verdict", "PASS", "--sha", HEAD)
        self.assertEqual(rc, 0, out)
        [p] = self.review_proofs()
        self.assertEqual((p["step"], p["sha"], p["repo"], p["link"]), ("review", HEAD, "me/app", PR))
        self.assertIsNone(gate.check(self.hub.job(self.jid), PR, HEAD, self.hub.proofs(self.jid)))

    def test_a_pass_without_a_clean_command_is_refused(self):
        self.building()
        self.proof = proof_file(self.sd, [{"kind": "link", "url": "https://x.io/ci"}], "link.json")
        out = self.refused("builder", "review", "--pr", PR, "--review", "PASS", "--verdict", "PASS", "--sha", HEAD)
        self.assertIn("exit 0", out)

    def test_gate_entry_without_a_review_record_at_its_sha_is_unproven(self):
        j = {"progress": [{"text": gate.entry("PASS", "PASS", PR, HEAD)}]}
        self.assertTrue(gate.check(j, PR, HEAD, []).startswith("proof: "))
        self.assertIn("unproven", gate.check(j, PR, HEAD, []))
        self.assertIn("unproven", gate.check(j, PR, HEAD, [{"kind": "review", "sha": OTHER}]))
        self.assertIsNone(gate.check(j, PR, HEAD, [{"kind": "review", "sha": HEAD}]))
        local = {"progress": [{"text": gate.entry("PASS", "PASS", gate.LOCAL)}]}
        self.assertIn("unproven", gate.check(local, gate.LOCAL, None, []))
        self.assertIsNone(gate.check(local, gate.LOCAL, None, [{"kind": "review", "sha": None}]))

    def test_done_holds_on_an_unproven_gate(self):
        self.building()
        self.w.jobs[self.jid]["mode"] = "critical"
        self.hub.report(self.jid, "PR open", state="review", pr_url=PR)
        self.hub.progress(self.jid, gate.entry("PASS", "PASS", PR, HEAD))
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 1, out)
        self.assertIn("unproven", out)
        self.assertEqual(self.merges, [])
