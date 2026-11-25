import json
import os
import unittest

from opsctl import hub as hubmod
from opsctl.outbox import Outbox
from tests.fakes import FakeHubCli, tmpdir


class HubCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.fake = FakeHubCli(self.tmp.name)
        self.box = Outbox(os.path.join(self.tmp.name, "outbox"))
        self.hub = hubmod.CliHub(cli="ops-hub", env=self.fake.env, outbox=self.box)

    def tearDown(self):
        self.tmp.cleanup()

    def bodies(self):
        return [(c[1], c[2], json.loads(c[3]) if len(c) > 3 else None) for c in self.fake.calls()]


class CallsTest(HubCase):
    def test_AC_6_1_contract_calls(self):
        job = {"id": "j/1", "prompt": "p", "questions": []}
        self.fake.respond("POST", "/queue/claim", [200, job])
        self.fake.respond("POST", "/queue/j%2F1/renew", [200, dict(job, questions=[{"id": "q1"}])])
        self.assertEqual(self.hub.claim(), job)
        self.assertEqual(self.hub.renew("j/1")["questions"], [{"id": "q1"}])
        self.assertTrue(self.hub.heartbeat(1, 12.5))
        self.assertTrue(self.hub.report("j/1", "started", "running"))
        self.assertTrue(self.hub.ask("j/1", "Which sentence?"))
        self.assertTrue(self.hub.complete("j/1", "done", pr_url="https://github.com/o/r/pull/1", note=None))
        self.assertEqual(self.bodies(), [
            ("POST", "/queue/claim", None),
            ("POST", "/queue/j%2F1/renew", None),
            ("POST", "/heartbeat", {"running_jobs": 1, "disk_free_gb": 12.5}),
            ("POST", "/queue/j%2F1/report", {"note": "started", "state": "running"}),
            ("POST", "/queue/j%2F1/ask", {"text": "Which sentence?"}),
            ("POST", "/queue/j%2F1/complete", {"result": "done", "pr_url": "https://github.com/o/r/pull/1"}),
        ])
        self.assertEqual(self.fake.calls()[0][0], "call")

    def test_AC_6_1_claim_204_is_none(self):
        self.fake.respond("POST", "/queue/claim", [204, None])
        self.assertIsNone(self.hub.claim())

    def test_AC_6_1_list_jobs(self):
        self.fake.respond("GET", "/jobs", [200, [{"id": "a"}]])
        self.assertEqual(self.hub.list_jobs(), [{"id": "a"}])


class OutboxTest(HubCase):
    def test_AC_6_2_unreachable_calls_wait_in_fifo_order(self):
        self.fake.down()
        # queued, not refused: None, so a run keeps waiting for the answer
        self.assertIsNone(self.hub.report("j1", "a"))
        self.assertIsNone(self.hub.ask("j1", "q?"))
        self.assertIsNone(self.hub.complete("j1", "failed", note="boom"))
        self.assertEqual(self.box.count(), 3)
        stored = [(e["method"], e["path"], e["body"]) for e in self.box.entries()]
        self.assertEqual(stored, [("POST", "/queue/j1/report", {"note": "a"}),
                                  ("POST", "/queue/j1/ask", {"text": "q?"}),
                                  ("POST", "/queue/j1/complete", {"result": "failed", "note": "boom"})])
        self.fake.down(False)
        n_before = len(self.fake.calls())
        self.assertEqual(self.hub.flush(), 3)
        self.assertEqual(self.box.count(), 0)
        sent = [(c[2]) for c in self.fake.calls()[n_before:]]
        self.assertEqual(sent, ["/queue/j1/report", "/queue/j1/ask", "/queue/j1/complete"])

    def test_AC_6_2_new_call_queues_behind_waiting_ones(self):
        self.fake.down()
        self.hub.report("j1", "first")
        self.fake.down(False)
        self.assertTrue(self.hub.report("j1", "second"))
        paths = [json.loads(c[3])["note"] for c in self.fake.calls() if len(c) > 3]
        self.assertEqual(paths[-2:], ["first", "second"])
        self.assertEqual(self.box.count(), 0)

    def test_AC_6_3_4xx_dropped_5xx_kept_in_order(self):
        self.fake.down()
        self.hub.report("j1", "bad")
        self.hub.report("j2", "later")
        self.hub.report("j3", "last")
        self.fake.down(False)
        self.fake.respond("POST", "/queue/j1/report", [422, {"error": "bad body", "detail": "x"}])
        self.fake.respond("POST", "/queue/j2/report", [503, {"error": "busy"}], [200, {}])
        self.assertEqual(self.hub.flush(), 0)
        self.assertEqual(self.box.count(), 2)
        with open(os.path.join(self.box.dir, "dropped.log")) as f:
            self.assertIn("/queue/j1/report", f.read())
        self.assertNotIn("/queue/j3/report", [c[2] for c in self.fake.calls()])
        self.assertEqual(self.hub.flush(), 2)
        self.assertEqual(self.box.count(), 0)


    def test_AC_6_3_network_failure_mid_flush_keeps_order(self):
        self.fake.down()
        for n in ("a", "b", "c"):
            self.hub.report("j1", n)
        self.fake.down(False)
        # first entry lands, then the hub goes away: the fake takes itself down after one call
        self.fake.respond("POST", "/queue/j1/report", [200, {}])
        orig = self.hub._send_status
        sent = []

        def send_then_down(m, p, b):
            if sent:
                self.fake.down()
            sent.append(b["note"])
            return orig(m, p, b)
        self.hub._send_status = send_then_down
        self.assertEqual(self.hub.flush(), 1)
        self.assertEqual(self.box.count(), 2)
        self.assertEqual([e["body"]["note"] for e in self.box.entries()], ["b", "c"])
        self.assertEqual(sent, ["a", "b"], "flush went on after a network failure")

    def test_AC_6_3_auth_timeout_and_rate_limit_are_kept(self):
        self.fake.down()
        self.hub.complete("j1", "done", pr_url="https://github.com/o/r/pull/1")
        self.fake.down(False)
        for code in (401, 408, 429):
            self.fake.respond("POST", "/queue/j1/complete", [code, {"error": "x"}])
            self.assertEqual(self.hub.flush(), 0)
            self.assertEqual(self.box.count(), 1, "a %d must not drop the result" % code)

    def test_AC_6_3_refused_call_reports_not_delivered(self):
        self.fake.respond("POST", "/queue/j1/complete", [422, {"error": "bad body"}])
        self.assertIs(self.hub.complete("j1", "done", pr_url="https://github.com/o/r/pull/1"), False)
        self.assertEqual(self.box.count(), 0)

    def test_AC_6_2_huge_text_is_capped(self):
        self.assertTrue(self.hub.report("j1", "x" * 500000))
        note = json.loads(self.fake.calls()[-1][3])["note"]
        self.assertLessEqual(len(note), 4000)


class CallTest(HubCase):
    def test_AC_6_1_call_parses_status_and_body(self):
        self.fake.respond("GET", "/jobs", [200, [{"id": "a"}]])
        self.assertEqual(self.hub.call("GET", "/jobs"), (200, [{"id": "a"}]))
        self.fake.respond("POST", "/queue/claim", [204, None])
        self.assertEqual(self.hub.call("POST", "/queue/claim"), (204, None))
        self.fake.respond("POST", "/heartbeat", [500, {"error": "db"}])
        self.assertEqual(self.hub.call("POST", "/heartbeat", {}), (500, {"error": "db"}))

    def test_AC_6_1_dot_job_ids_refused(self):
        for bad in (".", ".."):
            with self.assertRaises(hubmod.HubError):
                self.hub.renew(bad)
        self.assertEqual(self.fake.calls(), [])


class RenewTest(HubCase):
    def test_AC_6_4_renew_409_is_lease_lost(self):
        self.fake.respond("POST", "/queue/j1/renew", [409, {"error": "lease lost", "detail": "expired"}])
        with self.assertRaises(hubmod.LeaseLost):
            self.hub.renew("j1")
        self.assertEqual(self.box.count(), 0)

    def test_AC_6_4_renew_unreachable_not_stored(self):
        self.fake.down()
        with self.assertRaises(hubmod.Unreachable):
            self.hub.renew("j1")
        self.assertFalse(self.hub.heartbeat(0, 1.0))
        self.assertEqual(self.box.count(), 0)


if __name__ == "__main__":
    unittest.main()
