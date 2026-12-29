"""`opsctl concierge ...`: the Concierge's commands in every lane, through the v3.92 routes."""
import io
import json
import unittest
from unittest import mock

from tests.test_console_cli import TOKEN, FakeHub

try:
    from opsctl import concierge_cli
except ImportError:  # red
    concierge_cli = None


def view(state, last_seq, owner=False, messages=()):
    return 200, {"lane": "hub", "state": state, "last_seq": last_seq, "pending": {"owner": owner, "events": 0},
                 "messages": [{"seq": s, "role": "console", "kind": "text", "body": {"text": t}} for s, t in messages]}


class Case(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(concierge_cli, "opsctl.concierge_cli is missing")
        self.hub, self.slept, self.now = FakeHub(), [], 0

    def sleep(self, s):
        self.slept.append(s)
        self.now += s

    def run_cli(self, *argv, env=None, stdin=""):
        out = io.StringIO()
        env = {"PATH": "/bin", "OPS_CONSOLE_TOKEN": TOKEN} if env is None else env
        rc = concierge_cli.main(list(argv), env=env, out=out, hub=self.hub, stdin=io.StringIO(stdin),
                                sleep=self.sleep, clock=lambda: self.now)
        return rc, out.getvalue()


class TestCommands(Case):
    CASES = [
        (("jobs", "--state", "building"), "GET", "/jobs?state=building", None),
        (("job", "j-1"), "GET", "/jobs/j-1", None),
        (("submit", "j-1"), "POST", "/jobs/j-1/submit", {}),
        (("answer", "j-1", "q-9", "yes"), "POST", "/jobs/j-1/questions/q-9/answer", {"answer": "yes"}),
        (("approve", "j-1"), "POST", "/jobs/j-1/approve", {}),
        (("reject", "j-1", "--note", "no"), "POST", "/jobs/j-1/reject", {"note": "no"}),
        (("retry", "j-1"), "POST", "/jobs/j-1/retry", {}),
        (("cancel", "j-1", "--note", "dup"), "POST", "/jobs/j-1/cancel", {"note": "dup"}),
        (("relay", "--text", "status?"), "POST", "/console/messages", {"text": "status?"}),
    ]

    def test_each_command_calls_its_lane_route_with_the_token(self):
        for lane in ("personal", "work", "hub"):
            for argv, method, path, body in self.CASES:
                with self.subTest(lane=lane, argv=argv):
                    self.hub.calls.clear()
                    rc, _ = self.run_cli(*argv, "--lane", lane)
                    self.assertEqual(rc, 0)
                    self.assertEqual(self.hub.calls, [(TOKEN, method, "/concierge/lanes/%s%s" % (lane, path), body)])

    def test_create_drafts_in_the_named_lane(self):
        rc, _ = self.run_cli("create", "--lane", "work", "--repo", "o/r", "--title", "T", "--prompt", "P")
        self.assertEqual(rc, 0)
        _, method, path, body = self.hub.calls[0]
        self.assertEqual((method, path), ("POST", "/concierge/lanes/work/jobs"))
        self.assertEqual((body["lane"], body["repo"], body["title"], body["flow"]), ("work", "o/r", "T", "v3"))
        self.assertTrue(body["idempotency_key"])

    def test_refuses_an_unknown_or_missing_lane_and_sends_nothing(self):
        for argv in (("jobs", "--lane", "concierge"), ("jobs",), ("relay", "--lane", "all", "--text", "x")):
            with self.subTest(argv):
                self.assertEqual(self.run_cli(*argv)[0], 2)
        self.assertEqual(self.hub.calls, [])

    def test_has_no_owner_only_command(self):
        for cmd in ("infra-approve", "drive", "flag", "clear", "project", "allow-merge", "audit-run"):
            with self.subTest(cmd):
                self.assertEqual(self.run_cli(cmd, "j-1", "--lane", "work")[0], 2)
        self.assertEqual(self.run_cli("create", "--lane", "work", "--title", "T", "--prompt", "P", "--drive", "auto")[0], 2)
        self.assertEqual(self.hub.calls, [])

    def test_needs_the_turn_token_and_hides_it_from_the_hub_cli(self):
        self.assertEqual(self.run_cli("jobs", "--lane", "work", env={"PATH": "/bin"})[0], 2)
        self.run_cli("jobs", "--lane", "work")
        self.assertNotIn("OPS_CONSOLE_TOKEN", self.hub.made_with)

    def test_a_refusal_is_exit_1_with_its_reason(self):
        self.hub.replies = [(403, {"error": "wrong_lane", "detail": "other lane"})]
        rc, out = self.run_cli("approve", "j-1", "--lane", "work")
        self.assertEqual(rc, 1)
        self.assertIn("wrong_lane", out)


class TestReport(Case):
    """Job 8cbd278a: one status report across the lanes, each lane's text written by the hub (v3.120)."""

    def test_prints_the_report_of_every_lane(self):
        self.hub.replies = [(200, {"lane": x, "text": "%s report" % x}) for x in ("personal", "work", "hub")]
        rc, out = self.run_cli("report")
        self.assertEqual((rc, out), (0, "personal report\n\nwork report\n\nhub report\n"))
        self.assertEqual(self.hub.calls, [(TOKEN, "GET", "/concierge/lanes/%s/report" % x, None)
                                          for x in ("personal", "work", "hub")])

    def test_lane_prints_one(self):
        self.hub.replies = [(200, {"lane": "work", "text": "work report"})]
        self.assertEqual(self.run_cli("report", "--lane", "work"), (0, "work report\n"))
        self.assertEqual(self.hub.calls, [(TOKEN, "GET", "/concierge/lanes/work/report", None)])

    def test_a_lane_that_cannot_be_read_is_named_and_the_others_are_printed(self):
        self.hub.replies = [(200, {"lane": "personal", "text": "personal report"}),
                            (500, {"error": "internal", "detail": "database is busy"}),
                            (200, {"lane": "hub", "text": "hub report"})]
        rc, out = self.run_cli("report")
        self.assertEqual(rc, 1)
        first, failed, last = out.rstrip("\n").split("\n\n")
        self.assertEqual((first, last), ("personal report", "hub report"))
        self.assertIn("work lane could not be read", failed)
        self.assertIn("database is busy", failed)

    def test_at_moves_or_stops_the_concierges_own_daily_report(self):
        for at, sent in (("09:00", "09:00"), ("off", None)):
            with self.subTest(at=at):
                self.hub.calls.clear()
                self.assertEqual(self.run_cli("report", "--at", at)[0], 0)
                self.assertEqual(self.hub.calls, [(TOKEN, "POST", "/concierge/report-time", {"at": sent})])

    def test_at_with_a_lane_is_refused(self):
        rc, out = self.run_cli("report", "--lane", "work", "--at", "09:00")
        self.assertEqual((rc, self.hub.calls), (2, []))
        self.assertIn("all lanes", out)


class TestRelayWait(Case):
    def test_waits_every_5_seconds_and_prints_the_reply_as_data(self):
        self.hub.replies = [(201, {"seq": 10}), view("queued", 10, owner=True), view("running", 14),
                            view("idle", 30), view("idle", 30, messages=[(28, "Nothing is blocked.")])]
        rc, out = self.run_cli("relay", "--lane", "hub", "--text", "status?", "--wait")
        self.assertEqual(rc, 0)
        self.assertEqual(self.slept, [5, 5])
        self.assertIn("Nothing is blocked.", out)
        self.assertIn("<<<data:", out)
        at = "/concierge/lanes/hub/console"
        # The state is polled from the newest seq; the replies are read once, from the relayed message on.
        self.assertEqual([c[2] for c in self.hub.calls], [at + "/messages", at + "?after=10", at + "?after=10",
                                                          at + "?after=14", at + "?after=10"])

    def test_stops_after_ten_minutes_and_says_so(self):
        self.hub.replies = [(201, {"seq": 10})] + [view("running", 11)] * 500
        rc, out = self.run_cli("relay", "--lane", "hub", "--text", "status?", "--wait")
        self.assertEqual(rc, 0)
        self.assertLessEqual(self.now, 600)
        self.assertGreaterEqual(self.now, 570)
        self.assertIn('"replied": false', out)

    def test_a_lost_connection_while_waiting_is_retried(self):
        from opsctl.hub import Unreachable
        turn = mock.Mock()
        turn.call.side_effect = [(201, {"seq": 1}), Unreachable("down"), view("idle", 2), view("idle", 2, messages=[(2, "Hi")])]
        with mock.patch.object(self.hub, "turn", return_value=turn):
            rc, out = self.run_cli("relay", "--lane", "hub", "--text", "x", "--wait")
        self.assertEqual(rc, 0)
        self.assertIn("Hi", out)


class TestRouteCommand(Case):
    def test_prints_the_parts_as_json(self):
        rc, out = self.run_cli("route", "--text", "in work retry job abc and on hub add a test to ops-hub")
        self.assertEqual(rc, 0)
        self.assertEqual([p["lane"] for p in json.loads(out)], ["work", "hub"])


class TestEntry(unittest.TestCase):
    def test_opsctl_concierge_runs_it(self):
        self.assertIsNotNone(concierge_cli, "opsctl.concierge_cli is missing")
        from opsctl import cli
        with mock.patch.object(concierge_cli, "main", return_value=0) as m:
            self.assertEqual(cli.main(["concierge", "jobs", "--lane", "work"]), 0)
        m.assert_called_once_with(["jobs", "--lane", "work"])


if __name__ == "__main__":
    unittest.main()
