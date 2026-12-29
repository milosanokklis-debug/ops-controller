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
        for cmd in ("infra-approve", "drive", "flag", "clear", "start-project", "allow-merge", "audit-run"):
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


class TestProjects(Case):
    """Hub v3.120: read a lane's projects, create one, and create a job in one."""
    LANES = ("personal", "work", "hub")
    JOB = ("create", "--title", "T", "--prompt", "P", "--project", "p-1")
    NEW = ("project", "create", "--title", "T", "--brief", "B", "--goal", "G", "--repo", "a/b")

    def test_reads_call_the_lane_route_and_print_data(self):
        for argv, path in ((("projects",), "/projects"), (("projects", "--state", "running"), "/projects?state=running"),
                           (("project", "show", "p-1"), "/projects/p-1")):
            for lane in self.LANES:
                with self.subTest(lane=lane, argv=argv):
                    self.hub.calls.clear()
                    self.hub.replies = [(200, {"title": "Trip"})]
                    rc, out = self.run_cli(*argv, "--lane", lane)
                    self.assertEqual(rc, 0, out)
                    self.assertEqual(self.hub.calls, [(TOKEN, "GET", "/concierge/lanes/%s%s" % (lane, path), None)])
                    self.assertTrue(out.startswith("<<<data:"), out)
                    self.assertIn('"title": "Trip"', out)

    def test_writes_post_only_what_the_hub_takes_with_a_stable_key(self):
        project = {"title": "T", "proposal": "B", "goal": "G", "mode": "managed", "repos": ["a/b"]}
        for argv, path, body in (
                (self.JOB, "/projects/p-1/jobs", {"title": "T", "prompt": "P"}),
                ((*self.JOB, "--repo", "a/b", "--related", "c/d"), "/projects/p-1/jobs",
                 {"title": "T", "prompt": "P", "repo": "a/b", "related_repos": ["c/d"]}),
                (self.NEW, "/projects", project)):
            keys = set()
            for lane in self.LANES:
                with self.subTest(lane=lane, argv=argv):
                    self.hub.calls.clear()
                    (rc, out), (rc_again, _) = (self.run_cli(*argv, "--lane", lane) for _ in range(2))
                    self.assertEqual((rc, rc_again), (0, 0))
                    first, again = self.hub.calls
                    self.assertEqual(first, again)
                    self.assertEqual(out.startswith("<<<data:"), path == "/projects", out)
                    self.assertEqual(first[:3], (TOKEN, "POST", "/concierge/lanes/%s%s" % (lane, path)))
                    keys.add(first[3].pop("idempotency_key"))
                    self.assertEqual(first[3], dict(body, lane=lane) if path == "/projects" else body)
            self.assertEqual(len(keys), 3)

    def test_the_same_job_in_two_projects_has_two_keys(self):
        for project in ("p-1", "p-2"):
            self.run_cli(*self.JOB[:-1], project, "--lane", "work")
        self.assertNotEqual(*[c[3]["idempotency_key"] for c in self.hub.calls])

    def test_bad_usage_sends_nothing(self):
        for argv in (("projects",), ("projects", "--lane", "all"), ("project", "--lane", "work"),
                     ("project", "show", "--lane", "work"), (*self.JOB, "--lane", "all"), (*self.NEW, "--lane", "all"),
                     (*self.JOB, "--lane", "work", "--path", "src"), (*self.JOB, "--lane", "work", "--related", "c/d"),
                     (*self.JOB[:-1], "", "--lane", "work"), (*self.JOB, "--lane", "work", "--drive", "auto"),
                     ("project", "create", "--lane", "work", "--title", "T", "--brief", "B"),
                     ("project", "create", "--lane", "work", "--title", "T", "--brief", "B", "--goal", " "),
                     (*self.NEW, "--lane", "work", "--drive", "auto"), ("project", "start", "p-1", "--lane", "work")):
            with self.subTest(argv):
                self.assertEqual(self.run_cli(*argv)[0], 2)
        self.assertEqual(self.hub.calls, [])

    def test_a_hub_without_the_routes_is_a_clear_refusal(self):
        for argv in (("projects",), ("project", "show", "p-1"), self.NEW, self.JOB):
            with self.subTest(argv):
                self.hub.replies = [(404, {"error": "not_found", "detail": "no route"})]
                rc, out = self.run_cli(*argv, "--lane", "work")
                self.assertEqual(rc, 1)
                self.assertIn("older than v3.120", out)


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
