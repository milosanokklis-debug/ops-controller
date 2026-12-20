"""QA Kevin's verdict: `opsctl job qa` posts it to the job and the PR and hands the job back to the Builder."""
import json
import os

from opsctl import qa, state
from tests.test_gate import HEAD, OTHER, PR, PR2
from tests.test_qa_request import QaCase

FINDINGS = "- opsctl/x.py:12: token logged; drop it from the log line\n"


class VerdictCase(QaCase):
    def setUp(self):
        super().setUp()
        self.findings = os.path.join(self.sd, "findings.md")
        with open(self.findings, "w") as f:
            f.write(FINDINGS)

    def requested(self):
        self.in_review()
        rc, out = self.request()
        self.assertEqual(rc, 0, out)
        self.kevin_running()

    def kevin_running(self, on=True):
        """The listener's state shows QA Kevin running for this job (or not)."""
        aux = {"%s:qa-kevin" % self.jid: {"job_id": self.jid, "role": "qa-kevin", "pid": 7}} if on else {}
        state.update(self.sd, listener={"aux": aux})

    def verdict(self, v, role="qa-kevin", sha=HEAD, pr=PR):
        return self.run_(role, "qa", "--verdict", v, "--pr", pr, "--sha", sha, "--findings-file", self.findings)

    def rq(self):
        with open(os.path.join(self.sd, "requests", "%s.json" % self.jid)) as f:
            return json.load(f)

    def comments(self):
        return [c for c in self.gh_calls if c[:2] == ["pr", "comment"]]


class VerdictTest(VerdictCase):
    def test_AC_4_1_fail_goes_to_the_job_the_pr_and_back_to_the_builder(self):
        self.requested()
        rc, out = self.verdict("FAIL")
        self.assertEqual(rc, 0, out)
        texts = self.texts()
        self.assertIn("qa: verdict=FAIL sha=%s pr=%s" % (HEAD, PR), texts)
        self.assertTrue(any(FINDINGS.strip() in t for t in texts), texts)
        self.assertEqual(len(self.comments()), 1, self.gh_calls)
        c = self.comments()[0]
        self.assertEqual(c[2], PR)
        with open(c[c.index("--body-file") + 1]) as f:
            body = f.read()
        self.assertTrue(body.startswith("QA Kevin: FAIL at %s" % HEAD[:12]), body)
        self.assertIn(FINDINGS.strip(), body)
        rq = self.rq()
        self.assertEqual((rq["kind"], rq["sha"]), ("qa-handback", HEAD))
        self.assertIn(FINDINGS.strip(), rq["note"])
        self.assertIsNotNone(qa.check(self.job(), PR, HEAD, self.hub.proofs(self.jid)))

    def test_AC_4_1_a_hub_error_on_the_findings_still_hands_back(self):
        from opsctl.hub import HubError
        self.requested()
        progress = self.hub.progress

        def flaky(jid, text, **kw):
            if text.startswith("QA Kevin: FAIL"):
                raise HubError("429 too many requests")
            return progress(jid, text, **kw)
        self.hub.progress = flaky
        rc, out = self.verdict("FAIL")
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.rq()["kind"], "qa-handback")

    def test_AC_4_2_pass_tells_the_builder_to_finish(self):
        self.requested()
        rc, out = self.verdict("PASS")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.rq()["kind"], "qa-pass")
        self.assertIsNone(qa.check(self.job(), PR, HEAD, self.hub.proofs(self.jid)))
        with open(self.comments()[0][-1]) as f:
            self.assertTrue(f.read().startswith("QA Kevin: PASS at %s" % HEAD[:12]))

    def test_AC_4_3_only_qa_kevin_may_record_it(self):
        self.requested()
        for role in ("builder", "devops", "steven"):
            self.refused(role, "qa", "--verdict", "PASS", "--pr", PR, "--sha", HEAD, "--findings-file", self.findings)
        self.assertIsNotNone(qa.check(self.job(), PR, HEAD, self.hub.proofs(self.jid)))

    def test_AC_4_3_refused_when_kevin_is_not_running(self):
        self.requested()
        self.kevin_running(False)
        self.refused("qa-kevin", "qa", "--verdict", "PASS", "--pr", PR, "--sha", HEAD,
                     "--findings-file", self.findings)

    def test_AC_4_3_refused_off_the_head_or_without_a_request(self):
        self.requested()
        self.refused("qa-kevin", "qa", "--verdict", "PASS", "--pr", PR, "--sha", OTHER,
                     "--findings-file", self.findings)
        self.prs[PR]["head"] = OTHER  # the Builder pushed: no request at the new head
        self.refused("qa-kevin", "qa", "--verdict", "PASS", "--pr", PR, "--sha", OTHER,
                     "--findings-file", self.findings)
        self.assertFalse(os.path.exists(os.path.join(self.sd, "requests", "%s.json" % self.jid)))

    def test_AC_4_3_empty_findings_are_refused(self):
        self.requested()
        open(self.findings, "w").close()
        self.refused("qa-kevin", "qa", "--verdict", "FAIL", "--pr", PR, "--sha", HEAD,
                     "--findings-file", self.findings)

    def test_AC_4_2_with_two_prs_pass_waits_for_both(self):
        self.w.jobs[self.jid]["related_repos"] = ["me/api"]
        self.prs[PR2] = {"state": "OPEN", "head": OTHER, "checks": "SUCCESS", "draft": True}
        self.in_review()
        rc, out = self.run_("builder", "qa-request", "--pr", PR, "--pr", PR2, "--sha", HEAD, "--sha", OTHER,
                            "--results-file", self.results)
        self.assertEqual(rc, 0, out)
        self.kevin_running()
        self.assertEqual(self.verdict("PASS")[0], 0)
        self.assertFalse(os.path.exists(os.path.join(self.sd, "requests", "%s.json" % self.jid)))
        self.assertEqual(self.verdict("PASS", pr=PR2, sha=OTHER)[0], 0)
        self.assertEqual(self.rq()["kind"], "qa-pass")


class VerdictProofTest(VerdictCase):
    """Step 2: QA Kevin's verdict needs a proof; it is stored as a proof record of kind qa at the sha."""

    def qa_proofs(self):
        return [p for p in self.w.proofs if p["job_id"] == self.jid and p["kind"] == "qa"]

    def test_without_a_proof_file_it_is_refused_and_nothing_is_posted(self):
        self.requested()
        self.proof = None
        n = len(self.texts())
        rc, out = self.verdict("PASS")
        self.assertEqual(rc, 2, out)
        self.assertIn("--proof-file", out)
        self.assertEqual(len(self.texts()), n)
        self.assertEqual(self.qa_proofs(), [])

    def test_with_a_proof_file_a_qa_record_is_stored_at_the_sha(self):
        self.requested()
        rc, out = self.verdict("PASS")
        self.assertEqual(rc, 0, out)
        [p] = self.qa_proofs()
        self.assertEqual((p["step"], p["sha"], p["link"], p["exit_code"]), ("qa", HEAD, PR, 0))
        self.assertEqual(json.loads(p["excerpt"])[0]["command"], "python3 -m unittest -q")

    def test_unreadable_proofs_refuse_a_pass_before_anything_is_posted(self):
        from opsctl.hub import HubError
        self.requested()
        n = len(self.texts())

        def down(jid):
            raise HubError("503 unavailable")
        self.hub.proofs = down
        rc, out = self.verdict("PASS")
        self.assertNotEqual(rc, 0, out)
        self.assertIn("proofs", out)
        self.assertEqual(len(self.texts()), n)
        self.assertEqual(self.qa_proofs(), [])
        self.assertFalse(os.path.exists(os.path.join(self.sd, "requests", "%s.json" % self.jid)))

    def test_pass_needs_a_clean_cmd_and_fail_a_ref_or_failing_cmd(self):
        from tests.test_gate import proof_file
        self.requested()
        self.proof = proof_file(self.sd, [{"kind": "ref", "ref": "a.py:1"}], "ref.json")
        rc, out = self.verdict("PASS")
        self.assertEqual(rc, 2, out)
        self.assertIn("exit 0", out)
        self.proof = proof_file(self.sd, [{"kind": "cmd", "command": "make", "exit": 0}], "ok.json")
        rc, out = self.verdict("FAIL")
        self.assertEqual(rc, 2, out)
        self.assertIn("ref", out)
        self.assertEqual(self.qa_proofs(), [])
        self.proof = proof_file(self.sd, [{"kind": "cmd", "command": "make", "exit": 2}], "bad.json")
        self.assertEqual(self.verdict("FAIL")[0], 0)

    def test_a_bad_proof_file_names_the_item(self):
        from tests.test_gate import proof_file
        self.requested()
        self.proof = proof_file(self.sd, [{"kind": "vibes"}], "bad.json")
        rc, out = self.verdict("PASS")
        self.assertEqual(rc, 2, out)
        self.assertIn("item 1", out)
