"""Job 90eed52a: a local job whose steps could not run ends as not achieved, after BigBossSteven approved it, and
never as done. Fake launcher and an in-memory hub; no live services."""
import json
import os
import unittest
from unittest import mock

from opsctl import hub as hubmod
from opsctl.listen.common import ESCALATED
from tests.agentsim import ScriptLauncher
from tests.test_builders import BuildersCase
from tests.test_gate import GateCase
from tests.test_proof_gate import HANDOFF, p

WHY = "job 7d40d92a has no live result yet"


class FinishCase(GateCase):
    def setUp(self):
        super().setUp()
        self.building()
        self.job = self.w.jobs[self.jid]
        self.job.update(agent="local-builder", mode="critical", handoff=HANDOFF)
        self.report = os.path.join(self.sd, "report.md")
        with open(self.report, "w") as f:
            f.write("# Report\nOnly step 1 ran.")
        self.prove("1")

    def prove(self, step, kind="command", exit_code=0):
        self.w.proofs.append(dict(p(step, kind, sha=None, repo=None, exit_code=exit_code), job_id=self.jid))

    def end(self, reason=WHY):
        return self.run_("builder", "finish", "--not-achieved", "--reason", reason, "--report-file", self.report)

    def asked(self):
        return [q for q in self.w.questions if q["job_id"] == self.jid]

    def answer(self, text):
        self.w.person_answer(self.asked()[-1]["id"], text)

    def reports(self):
        return [x["text"] for x in self.w.progress if x["job_id"] == self.jid and "NOT ACHIEVED" in x["text"]]


class FinishTest(FinishCase):
    def test_the_first_call_asks_steven_once_with_each_item_and_leaves_the_job_building(self):
        self.prove("2", "test-green", exit_code=1)
        self.prove("3", "test-red", exit_code=1)
        rc, out = self.end()
        self.assertEqual(rc, 0, out)
        self.assertIn("end your turn", out)
        [q] = self.asked()
        self.assertEqual(q["audience"], "steven")
        lines = q["text"].splitlines()
        self.assertEqual(lines[0], "NOT ACHIEVED: " + WHY)
        self.assertEqual([x.split(" (")[0] for x in lines[1:]],
                         ["step 1: proven", "step 2: failed", "step 3: not run", "done:1: not run", "done:2: not run"])
        self.assertIn("One", lines[1])
        rc, out = self.end()
        self.assertIn("end your turn", out)
        self.end("another reason")
        self.assertEqual(len(self.asked()), 1)
        self.assertEqual((self.job["state"], self.reports()), ("building", []))

    def test_after_approved_the_job_is_failed_and_the_report_shows_what_did_not_run(self):
        self.end()
        self.answer("APPROVED: that job waits on the owner")
        rc, out = self.end()
        self.assertEqual(rc, 0, out)
        self.assertIn("not achieved", out)
        self.assertEqual((self.job["state"], self.job["note"]), ("failed", "not achieved: " + WHY))
        [text] = self.reports()
        self.assertTrue(text.startswith("report:\nNOT ACHIEVED: " + WHY), text)
        self.assertIn("step 1: proven", text)
        self.assertIn("step 2: not run", text)
        self.assertIn("done:2: not run", text)
        self.assertIn("Only step 1 ran.", text)

    def test_any_other_answer_refuses_prints_it_and_a_new_reason_asks_again(self):
        self.end()
        self.answer("No: step 2 can run on a copy. Not APPROVED.")
        rc, out = self.end()
        self.assertEqual(rc, 2, out)
        self.assertIn("step 2 can run on a copy", out)
        self.assertEqual((self.job["state"], self.reports(), len(self.asked())), ("building", [], 1))
        self.assertEqual(self.end("the copy is not reachable either")[0], 0)
        self.assertEqual(len(self.asked()), 2)

    def test_a_question_the_hub_closed_unanswered_is_asked_again(self):
        self.end()
        self.answer("(closed: the job left this run unanswered)")
        rc, out = self.end()
        self.assertEqual((rc, len(self.asked())), (0, 2), out)

    def test_an_approval_covers_its_own_reason_only(self):
        self.end()
        self.answer("APPROVED")
        self.assertEqual(self.end("a different reason")[0], 0)
        self.assertEqual((self.job["state"], len(self.asked())), ("building", 2))

    def test_plain_finish_still_refuses_missing_proofs(self):
        self.job["mode"] = "light"
        self.end()
        self.answer("APPROVED")
        rc, out = self.run_("builder", "finish", "--report-file", self.report)
        self.assertEqual(rc, 2)
        self.assertIn("proofs missing", out)
        self.assertEqual(self.job["state"], "building")

    def test_with_every_item_proven_it_points_to_plain_finish(self):
        for step in ("2", "3", "done:1", "done:2"):
            self.prove(step)
        rc, out = self.end()
        self.assertEqual(rc, 2)
        self.assertIn("opsctl job finish --report-file", out)
        self.assertEqual(self.asked(), [])

    def test_an_older_hub_leaves_the_job_open(self):
        self.w.not_achieved = False
        self.end()
        self.answer("APPROVED")
        rc, out = self.end()
        self.assertEqual(rc, 2)
        self.assertIn("update the hub", out)
        self.assertEqual(self.job["state"], "building")

    def test_the_report_is_posted_once_for_one_approval(self):
        self.w.not_achieved = False
        self.end()
        self.answer("APPROVED")
        self.end()
        self.w.now += 60
        self.end()
        self.assertEqual(len(self.reports()), 1)

    def test_the_end_says_when_an_earlier_posted_report_was_kept(self):
        self.end()
        self.answer("APPROVED")
        self.w.not_achieved = False
        self.end()
        self.w.not_achieved = True
        self.assertIn("the report posted earlier was kept", self.end()[1])
        self.assertEqual((self.job["state"], len(self.reports())), ("failed", 1))

    def test_a_report_cut_off_halfway_is_posted_again(self):
        self.end()
        self.answer("APPROVED")
        self.hub.progress(self.jid, "report (1/2):\nNOT ACHIEVED: " + WHY)
        self.assertEqual(self.end()[0], 0)
        self.assertEqual(len(self.reports()), 2)

    def test_a_retried_job_posts_no_report_before_its_new_approval(self):
        self.end()
        self.answer("APPROVED")
        self.end()
        self.w.now += 60
        self.job["state"] = "approved"
        self.hub.claim_stage("approved")
        self.end()
        self.assertEqual((len(self.reports()), len(self.asked())), (1, 2))
        self.w.now += 60
        self.answer("APPROVED")
        self.assertEqual(self.end()[0], 0)
        self.assertEqual((len(self.reports()), self.job["state"]), (2, "failed"))

    def test_an_escalated_question_waits_for_the_owner_and_is_then_asked_again(self):
        self.end()
        self.hub.ask(self.jid, "HELPMEE: may this job end?", audience="owner")
        self.w.person_answer(self.asked()[0]["id"], ESCALATED % "BigBossSteven could not answer it in 2 tries")
        rc, out = self.end()
        self.assertEqual((rc, len(self.asked())), (0, 2), out)
        self.assertIn("end your turn", out)
        self.answer("It may end.")
        self.assertEqual(self.end()[0], 0)
        self.assertEqual((self.asked()[-1]["audience"], len(self.asked())), ("steven", 3))

    def test_a_retried_job_asks_for_a_new_approval(self):
        self.end()
        self.answer("APPROVED")
        self.assertEqual(self.end()[0], 0)
        self.w.now += 60
        self.job["state"] = "approved"
        self.hub.claim_stage("approved")
        rc, out = self.end()
        self.assertEqual(rc, 0, out)
        self.assertEqual((self.job["state"], len(self.asked())), ("building", 2))

    def test_the_reason_goes_with_not_achieved_and_only_a_local_job_has_it(self):
        for argv in (["--not-achieved"], ["--not-achieved", "--reason", "  "], ["--reason", WHY],
                     ["--not-achieved", "--reason", "x" * 1001]):
            self.assertEqual(self.run_("builder", "finish", "--report-file", self.report, *argv)[0], 2, argv)
        self.job["agent"] = "ops-builder"
        self.assertEqual(self.end()[0], 2)
        self.assertEqual(self.asked(), [])


class HubCallTest(unittest.TestCase):
    def test_complete_sends_the_question_id(self):
        h = hubmod.CliHub(env={})
        with mock.patch.object(h, "call", return_value=(200, {})) as call:
            h.complete("j1", "not_achieved", note=WHY, question_id="q1")
        call.assert_called_once_with("POST", "/queue/j1/complete",
                                     {"result": "not_achieved", "note": WHY, "question_id": "q1"})


class ListenerTest(BuildersCase):
    def test_the_builder_asks_ends_and_its_slot_is_gone_with_no_flag(self):
        jid = self.approved(agent="local-builder")
        self.w.jobs[jid]["handoff"] = HANDOFF
        report = os.path.join(self.tmp.name, "report.md")
        with open(report, "w") as f:
            f.write("# Report\nNothing could run.\n")

        def finishes(a):
            a.job("finish", "--not-achieved", "--reason", WHY, "--report-file", report)

        def approves(a):
            q = [q for q in json.loads(a.job("show"))["questions"] if q["answer"] is None][0]
            a.job("answer", "--question", q["id"], "--text", "APPROVED: it cannot run now. Why: the other job waits.")

        self.launcher = ScriptLauncher(self.hub, [("local-builder", finishes, 3), ("bigbosssteven", approves, 3),
                                                  ("local-builder", finishes, 3)])
        L = self.make(launcher=self.launcher, gh=self.gh)
        self.run_for(900, L=L)
        self.assertEqual(self.w.jobs[jid]["state"], "failed")
        self.assertEqual(L.slots, {})
        self.assertEqual([f["kind"] for f in self.w.flags if f["cleared_at"] is None], [])
        self.assertEqual(len(self.launcher.launched), 3)

    def test_the_slot_of_a_failed_or_cancelled_job_is_dropped_when_its_run_ends(self):
        for state in ("failed", "cancelled"):
            with self.subTest(state=state):
                self.setUp()
                jid = self.approved(agent="local-builder")
                self.w.jobs[jid]["state"] = state
                slot = {"role": "builder", "state": "running", "agent": "local-builder"}
                self.L.slots[jid] = slot
                self.L._ended(jid, slot, 0, self.w.now)
                self.assertEqual(self.L.slots, {})


if __name__ == "__main__":
    unittest.main()
