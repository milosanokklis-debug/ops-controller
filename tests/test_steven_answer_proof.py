"""proof-first step 5: Steven's answer that claims something (works, fixed, passes...) carries a proof; the proof is
stored as an `answer` proof record of the job (step answer:<question id>). A plain choice needs none."""
import io
import json
import os
import unittest

from opsctl import jobcli
from tests.fakes import tmpdir
from tests.memhub3 import World

PROOF = [{"kind": "link", "url": "https://github.com/me/app/pull/12"}]


class AnswerProofTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.w = World()
        self.hub = self.w.device("d1", "personal")
        self.jid = self.w.create_job("personal", "me/app", "t", "p")
        self.w.jobs[self.jid]["state"] = "approved"
        self.hub.claim_stage("approved")
        self.hub.ask(self.jid, "which way?")
        self.qid = self.w.open_questions(self.jid)[0]["id"]

    def answer(self, text, *extra):
        out = io.StringIO()
        env = {"OPSCTL_ROLE": "steven", "OPSCTL_JOB_ID": self.jid}
        rc = jobcli.main(["answer", "--question", self.qid, "--text", text, *extra], env=env, hub=self.hub, out=out)
        return rc, out.getvalue()

    def proof_file(self, items=PROOF):
        p = os.path.join(self.tmp.name, "proof.json")
        with open(p, "w") as f:
            json.dump(items, f)
        return p

    def test_a_claim_without_a_proof_is_refused_naming_the_flag(self):
        rc, out = self.answer("fixed in PR #12")
        self.assertNotEqual(rc, 0)
        self.assertIn("--proof-file", out)
        self.assertIn("fixed", out)
        self.assertIsNone(self.w.questions[-1]["answer"])
        self.assertNotIn("answer", [c[0] for c in self.hub.calls])

    def test_a_plain_choice_needs_no_proof(self):
        rc, out = self.answer("go with the default")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.questions[-1]["answer"], "go with the default")
        self.assertEqual(self.w.proofs, [])

    def test_a_claim_with_a_proof_is_answered_and_the_proof_stored(self):
        rc, out = self.answer("fixed in PR #12", "--proof-file", self.proof_file())
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.questions[-1]["answer"], "fixed in PR #12")
        [p] = self.w.proofs
        self.assertEqual((p["job_id"], p["kind"], p["step"]), (self.jid, "answer", "answer:%s" % self.qid))
        self.assertEqual(json.loads(p["excerpt"]), PROOF)

    def test_a_bad_proof_is_refused_before_the_answer(self):
        rc, out = self.answer("it works", "--proof-file", self.proof_file([{"kind": "link", "url": "ftp://x"}]))
        self.assertNotEqual(rc, 0)
        self.assertIn("--proof-file", out)
        self.assertIsNone(self.w.questions[-1]["answer"])


if __name__ == "__main__":
    unittest.main()
