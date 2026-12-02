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
        self.assertIsNotNone(qa.check(self.job(), PR, HEAD))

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
        self.assertIsNone(qa.check(self.job(), PR, HEAD))
        with open(self.comments()[0][-1]) as f:
            self.assertTrue(f.read().startswith("QA Kevin: PASS at %s" % HEAD[:12]))

    def test_AC_4_3_only_qa_kevin_may_record_it(self):
        self.requested()
        for role in ("builder", "devops", "steven"):
            self.refused(role, "qa", "--verdict", "PASS", "--pr", PR, "--sha", HEAD, "--findings-file", self.findings)
        self.assertIsNotNone(qa.check(self.job(), PR, HEAD))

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
