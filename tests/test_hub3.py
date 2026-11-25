"""Step 2: the v3 device calls of CliHub, and the in-memory v3 hub the listener tests run on."""
import json
import os
import unittest

from opsctl import hub as hubmod
from opsctl.hub import HubError, LeaseLost
from opsctl.outbox import Outbox
from tests.fakes import FakeHubCli, tmpdir
from tests.memhub3 import World

V3 = ("claim_stage", "qualify", "progress", "set_flag", "clear_flag", "answer", "jobs", "usage_get", "create_job")


class Cli3Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.fake = FakeHubCli(self.tmp.name)
        self.hub = hubmod.CliHub(cli="ops-hub", env=self.fake.env, outbox=Outbox(os.path.join(self.tmp.name, "ob")))
        missing = [m for m in V3 if not hasattr(self.hub, m)]
        self.assertEqual(missing, [], "CliHub lacks the v3 calls")

    def tearDown(self):
        self.tmp.cleanup()

    def sent(self):
        return [(c[1], c[2], json.loads(c[3]) if len(c) > 3 else None) for c in self.fake.calls()]


class CallsTest(Cli3Case):
    def test_AC_2_1_usage_put(self):
        self.fake.respond("PUT", "/usage", [200, {}])
        self.assertTrue(self.hub.set_usage("near_limit", 90))
        self.assertTrue(self.hub.set_usage("ok"))
        self.assertEqual(self.sent(), [("PUT", "/usage", {"state": "near_limit", "ttl_min": 90}),
                                       ("PUT", "/usage", {"state": "ok"})])

    def test_AC_2_1_v3_calls(self):
        job = {"id": "j1", "state": "building"}
        self.fake.respond("POST", "/queue/claim", [200, job])
        self.fake.respond("GET", "/jobs?flag=question&state=building", [200, [job]])
        self.fake.respond("GET", "/usage", [200, [{"lane": "personal", "state": "ok"}]])
        self.assertEqual(self.hub.claim_stage("approved"), job)
        self.assertTrue(self.hub.ask("j1", "Which lib?", audience="steven"))
        self.hub.qualify("j1", handoff="# H", brief="B", agent="builder", tier="sonnet", reasoning="small")
        self.hub.progress("j1", "step 1 done", step=1, of=3, session_ref="s-1", branch="ops/j1")
        self.hub.set_flag("j1", "devops", "gh auth failed")
        self.hub.clear_flag("j1", "stalled")
        self.hub.answer("q/7", "use stdlib")
        self.assertEqual(self.hub.jobs(flag="question", state="building"), [job])
        self.assertEqual(self.hub.usage_get(), [{"lane": "personal", "state": "ok"}])
        self.hub.create_job({"flow": "v3", "repo": "o/r", "title": "t", "prompt": "p", "idempotency_key": "k"})
        self.assertTrue(self.hub.report("j1", "PR open", state="review", pr_url="https://github.com/o/r/pull/2"))
        self.assertEqual(self.sent(), [
            ("POST", "/queue/claim", {"stage": "approved"}),
            ("POST", "/queue/j1/ask", {"text": "Which lib?", "audience": "steven"}),
            ("POST", "/queue/j1/qualify", {"handoff": "# H", "brief": "B", "agent": "builder", "tier": "sonnet",
                                           "reasoning": "small"}),
            ("POST", "/queue/j1/progress", {"text": "step 1 done", "step": 1, "of": 3, "session_ref": "s-1",
                                            "branch": "ops/j1"}),
            ("POST", "/jobs/j1/flags", {"kind": "devops", "reason": "gh auth failed"}),
            ("POST", "/jobs/j1/flags/stalled/clear", None),
            ("POST", "/questions/q%2F7/answer", {"answer": "use stdlib"}),
            ("GET", "/jobs?flag=question&state=building", None),
            ("GET", "/usage", None),
            ("POST", "/jobs", {"flow": "v3", "repo": "o/r", "title": "t", "prompt": "p", "idempotency_key": "k"}),
            ("POST", "/queue/j1/report", {"note": "PR open", "state": "review",
                                          "pr_url": "https://github.com/o/r/pull/2"}),
        ])

    def test_AC_2_1_jobs_without_filters(self):
        self.fake.respond("GET", "/jobs", [200, []])
        self.assertEqual(self.hub.jobs(), [])
        self.assertEqual(self.sent()[-1][:2], ("GET", "/jobs"))

    def test_AC_2_1_bad_flag_kind_refused_locally(self):
        with self.assertRaises(HubError):
            self.hub.set_flag("j1", "nope", "x")
        self.assertEqual(self.fake.calls(), [])


class ErrorsTest(Cli3Case):
    def test_AC_2_2_stage_claim_204(self):
        self.fake.respond("POST", "/queue/claim", [204, None])
        self.assertIsNone(self.hub.claim_stage("qualifying"))

    def test_AC_2_2_progress_409_is_lease_lost(self):
        self.fake.respond("POST", "/queue/j1/progress", [409, {"error": "lease_lost"}])
        with self.assertRaises(LeaseLost):
            self.hub.progress("j1", "x")

    def test_AC_2_2_403_has_status(self):
        self.fake.respond("POST", "/questions/q1/answer", [403, {"error": "forbidden"}])
        with self.assertRaises(HubError) as c:
            self.hub.answer("q1", "x")
        self.assertEqual(c.exception.status, 403)


class MemHub3Test(unittest.TestCase):
    """The fake must hold the rules, or the listener tests prove nothing."""

    def setUp(self):
        self.w = World()
        self.p = self.w.device("dp", "personal")
        self.k = self.w.device("dw", "work")

    def approved(self, lane="personal"):
        jid = self.w.create_job(lane, "o/r", "t", "p")
        self.w.jobs[jid]["state"] = "approved"
        return jid

    def test_AC_2_3_lane_isolation(self):
        jid = self.approved("personal")
        self.assertIsNone(self.k.claim_stage("approved"))
        self.assertEqual(self.k.jobs(), [])
        with self.assertRaises(HubError) as c:
            self.k.set_flag(jid, "stalled", "x")
        self.assertEqual(c.exception.status, 403)
        self.assertEqual(self.p.claim_stage("approved")["id"], jid)

    def test_AC_2_3_non_holder_progress_409(self):
        jid = self.approved()
        self.p.claim_stage("approved")
        other = self.w.device("dp2", "personal")
        with self.assertRaises(LeaseLost):
            other.progress(jid, "x")

    def test_AC_2_3_device_cannot_clear_helpmee(self):
        jid = self.approved()
        self.p.claim_stage("approved")
        self.p.ask(jid, "pay $20?", audience="owner")
        self.assertTrue(self.w.active_flag(jid, "helpmee"))
        with self.assertRaises(HubError) as c:
            self.p.clear_flag(jid, "helpmee")
        self.assertEqual(c.exception.status, 403)

    def test_AC_2_3_lease_expiry_retries_then_dead(self):
        jid = self.approved()
        for n in (1, 2):
            self.p.claim_stage("approved")
            self.w.tick(self.w.now + 601)
            self.assertEqual((self.w.jobs[jid]["state"], self.w.jobs[jid]["attempts"]), ("approved", n))
        self.p.claim_stage("approved")
        self.w.tick(self.w.now + 601)
        self.assertEqual(self.w.jobs[jid]["state"], "dead")

    def test_AC_2_3_steven_answer_clears_question_flag(self):
        jid = self.approved()
        self.p.claim_stage("approved")
        self.p.ask(jid, "stdlib or dep?")
        q = self.w.open_questions(jid)[0]
        self.assertEqual(q["audience"], "steven")
        self.assertTrue(self.w.active_flag(jid, "question"))
        self.p.answer(q["id"], "stdlib")
        self.assertIsNone(self.w.active_flag(jid, "question"))
        self.assertEqual(q["answered_by"], "device:dp")


if __name__ == "__main__":
    unittest.main()
