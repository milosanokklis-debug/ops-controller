"""The critical gate: `opsctl job review --review --verdict --sha` records it, `done` and `finish` hold at it."""
import io
import json

from tests.test_jobcli import Case, jobcli

PR = "https://github.com/me/app/pull/4"
PR2 = "https://github.com/me/api/pull/9"
HEAD = "a" * 40
OTHER = "b" * 40


class GateCase(Case):
    """gh answers from self.prs: url -> {state, head, checks}; `gh pr merge` merges and is recorded."""

    def setUp(self):
        super().setUp()
        self.prs = {PR: {"state": "OPEN", "head": HEAD, "checks": "SUCCESS"}}
        self.merges = []

    def view(self, url):
        p = self.prs[url]
        check = {"__typename": "CheckRun", "name": "verify", "status": "COMPLETED", "conclusion": p["checks"]}
        if p["checks"] == "PENDING":
            check = {"__typename": "CheckRun", "name": "verify", "status": "IN_PROGRESS", "conclusion": None}
        merged = p["state"] == "MERGED"
        return {"state": p["state"], "mergedAt": "2026-12-01T00:00:00Z" if merged else None,
                "headRefName": "ops/%s" % self.jid, "headRefOid": p["head"], "baseRefName": "main",
                "isCrossRepository": False, "mergeable": "MERGEABLE", "statusCheckRollup": [check]}

    def run_(self, role, *argv, job=None):
        env = {"OPSCTL_STATE_DIR": self.sd, "OPSCTL_ROLE": role, "OPSCTL_JOB_ID": job or self.jid}
        out = io.StringIO()

        def gh(a):
            a = list(a)
            self.gh_calls.append(a)
            if a[:2] == ["pr", "view"] and a[2] in self.prs:
                if a[-2:] == ["-q", ".state"]:
                    return 0, self.prs[a[2]]["state"] + "\n"
                return 0, json.dumps(self.view(a[2]))
            if a[:2] == ["pr", "merge"] and a[2] in self.prs:
                self.merges.append(a)
                self.prs[a[2]]["state"] = "MERGED"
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
            for role in ("builder", "devops"):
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
