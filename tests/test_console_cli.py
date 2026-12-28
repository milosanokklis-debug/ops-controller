"""`opsctl console ...`: the lane console's job-board commands, through the v3.16 token routes."""
import contextlib
import io
import json
import os
import unittest
from unittest import mock

try:
    from opsctl import console_cli
except ImportError:  # red
    console_cli = None

TOKEN = "fake-turn-token"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FakeTurn:
    def __init__(self, hub, token):
        self.hub, self.token = hub, token

    def call(self, method, path, body=None):
        self.hub.calls.append((self.token, method, path, body))
        return self.hub.replies.pop(0) if self.hub.replies else (200, {"ok": True, "path": path})


class FakeHub:
    def __init__(self):
        self.calls, self.replies, self.made_with = [], [], None

    def __call__(self, env):
        self.made_with = env
        return self

    def turn(self, token):
        return FakeTurn(self, token)


class Case(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(console_cli, "opsctl.console_cli is missing")
        self.hub = FakeHub()

    def run_cli(self, *argv, env=None, stdin=""):
        out = io.StringIO()
        env = {"PATH": "/bin", "OPS_CONSOLE_TOKEN": TOKEN, "OPS_CONSOLE_LANE": "personal"} if env is None else env
        rc = console_cli.main(list(argv), env=env, out=out, hub=self.hub, stdin=io.StringIO(stdin))
        return rc, out.getvalue()


class TestAnswerInEventTurn(Case):
    """Job 76d428b2: an event turn has no owner in it, so it answers no question."""

    def env(self, turn):
        e = {"PATH": "/bin", "OPS_CONSOLE_TOKEN": TOKEN, "OPS_CONSOLE_LANE": "personal"}
        return e if turn is None else dict(e, OPS_CONSOLE_TURN=turn)

    def test_76d428b2_an_event_turn_answer_is_refused_and_nothing_is_sent(self):
        for text, stdin in (("Reuse the CSV writer.", ""), ("-", "Reuse the CSV writer.")):
            with self.subTest(text=text):
                rc, out = self.run_cli("answer", "j-1", "q-9", text, env=self.env("event"), stdin=stdin)
                self.assertEqual(rc, 2, out)
                self.assertEqual(self.hub.calls, [])
                self.assertIn("event turn never answers", out)
                self.assertIn("leave the question open for the owner", out)

    def test_76d428b2_an_owner_turn_or_unmarked_answer_is_sent(self):
        for turn in ("owner", None):
            with self.subTest(turn=turn):
                self.hub.calls.clear()
                rc, out = self.run_cli("answer", "j-1", "q-9", "Use port 8080", env=self.env(turn))
                self.assertEqual(rc, 0, out)
                self.assertEqual(self.hub.calls, [(TOKEN, "POST", "/console/jobs/j-1/questions/q-9/answer",
                                                   {"answer": "Use port 8080"})])

    def test_76d428b2_an_event_turn_still_approves(self):
        rc, out = self.run_cli("approve", "j-1", env=self.env("event"))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.hub.calls, [(TOKEN, "POST", "/console/jobs/j-1/approve", {})])


class TestRoutes(Case):
    CASES = [
        (("jobs",), "GET", "/console/jobs", None),
        (("jobs", "--flag", "question", "--state", "building", "--fields", "summary", "--limit", "20",
          "--cursor", "c1"), "GET", "/console/jobs?flag=question&state=building&fields=summary&limit=20&cursor=c1",
         None),
        (("job", "j-1"), "GET", "/console/jobs/j-1", None),
        (("submit", "j-1"), "POST", "/console/jobs/j-1/submit", {}),
        (("approve", "j-1"), "POST", "/console/jobs/j-1/approve", {}),
        (("infra-approve", "j-1"), "POST", "/console/jobs/j-1/infra-approve", {}),
        (("approve", "j-1", "--note", "looks right"), "POST", "/console/jobs/j-1/approve", {"note": "looks right"}),
        (("reject", "j-1", "--note", "wrong repo"), "POST", "/console/jobs/j-1/reject", {"note": "wrong repo"}),
        (("cancel", "j-1"), "POST", "/console/jobs/j-1/cancel", {}),
        (("cancel", "j-1", "--note", "dup"), "POST", "/console/jobs/j-1/cancel", {"note": "dup"}),
        (("retry", "j-1"), "POST", "/console/jobs/j-1/retry", {}),
        (("retry", "j-1", "--note", "pc fixed"), "POST", "/console/jobs/j-1/retry", {"note": "pc fixed"}),
        (("flag", "j-1", "devops", "CI is red"), "POST", "/console/jobs/j-1/flags",
         {"kind": "devops", "reason": "CI is red"}),
        (("clear", "j-1", "helpmee"), "POST", "/console/jobs/j-1/flags/helpmee/clear", {}),
        (("answer", "j-1", "q-9", "Use port 8080"), "POST", "/console/jobs/j-1/questions/q-9/answer",
         {"answer": "Use port 8080"}),
        (("history",), "GET", "/console/archives", None),
        (("history", "a-1"), "GET", "/console/archives/a-1/messages", None),
        (("history", "a-1", "--limit", "50"), "GET", "/console/archives/a-1/messages?limit=50", None),
    ]

    def test_AC_5_1_each_command_calls_its_route_with_the_token(self):
        for argv, method, path, body in self.CASES:
            with self.subTest(argv=argv):
                self.hub.calls.clear()
                rc, out = self.run_cli(*argv)
                self.assertEqual(rc, 0, out)
                self.assertEqual(self.hub.calls, [(TOKEN, method, path, body)])
                self.assertEqual(json.loads(out), {"ok": True, "path": path})

    def test_AC_5_1_create_sends_a_full_v3_job_input(self):
        rc, _ = self.run_cli("create", "--repo", "me/app", "--title", "Fix it", "--prompt", "Do the thing")
        self.assertEqual(rc, 0)
        tok, method, path, body = self.hub.calls[-1]
        self.assertEqual((tok, method, path), (TOKEN, "POST", "/console/jobs"))
        key = body.pop("idempotency_key")
        self.assertTrue(key.startswith("console-personal-"), key)
        self.assertEqual(body, {"flow": "v3", "lane": "personal", "repo": "me/app", "path": ".", "title": "Fix it",
                                "prompt": "Do the thing"})
        rc, _ = self.run_cli("create", "--repo", "me/app", "--title", "Fix it", "--prompt", "Do the thing")
        self.assertEqual(self.hub.calls[-1][3]["idempotency_key"], key)  # a retry makes no second draft
        self.run_cli("create", "--repo", "me/app", "--title", "Fix it", "--prompt", "Do another thing")
        self.assertNotEqual(self.hub.calls[-1][3]["idempotency_key"], key)

    def test_AC_5_1_create_takes_the_lane_from_env(self):
        env = {"PATH": "/bin", "OPS_CONSOLE_TOKEN": TOKEN, "OPS_CONSOLE_LANE": "work"}
        rc, _ = self.run_cli("create", "--repo", "me/app", "--title", "T", "--prompt", "P", env=env)
        self.assertEqual(rc, 0)
        self.assertEqual(self.hub.calls[-1][3]["lane"], "work")
        self.assertTrue(self.hub.calls[-1][3]["idempotency_key"].startswith("console-work-"))

    def test_AC_5_1_create_without_a_lane_is_refused(self):
        rc, _ = self.run_cli("create", "--repo", "me/app", "--title", "T", "--prompt", "P",
                             env={"PATH": "/bin", "OPS_CONSOLE_TOKEN": TOKEN})
        self.assertEqual(rc, 2)
        self.assertEqual(self.hub.calls, [])

    def test_AC_5_1_create_json_gets_the_defaults_and_keeps_its_own(self):
        rc, _ = self.run_cli("create", "--json", '{"repo": "me/app", "title": "T", "prompt": "P", "path": "web"}')
        self.assertEqual(rc, 0)
        body = self.hub.calls[-1][3]
        self.assertEqual((body["flow"], body["lane"], body["path"]), ("v3", "personal", "web"))
        self.assertTrue(body["idempotency_key"].startswith("console-personal-"))
        rc, _ = self.run_cli("create", "--json", '{"repo": "me/app", "title": "T", "prompt": "P", "lane": "work"}')
        self.assertEqual(rc, 2)  # another lane: refused here, nothing sent
        self.assertEqual(len(self.hub.calls), 1)

    def test_create_without_a_repo_leaves_it_to_the_qualifier(self):
        rc, out = self.run_cli("create", "--title", "T", "--prompt", "P")
        self.assertEqual(rc, 0, out)
        body = self.hub.calls[-1][3]
        self.assertNotIn("repo", body)
        self.assertEqual((body["title"], body["prompt"], body["flow"]), ("T", "P", "v3"))

    def test_create_related_without_a_repo_is_refused(self):
        rc, out = self.run_cli("create", "--title", "T", "--prompt", "P", "--related", "me/lib")
        self.assertEqual(rc, 2)
        self.assertIn("--related needs --repo", out)
        self.assertEqual(self.hub.calls, [])

    def test_AC_5_1_create_related_repos_and_path(self):
        rc, _ = self.run_cli("create", "--repo", "me/app", "--title", "T", "--prompt", "P", "--related", "me/lib",
                             "--related", "me/web", "--path", "packages/ui")
        self.assertEqual(rc, 0)
        body = self.hub.calls[-1][3]
        self.assertEqual(body["related_repos"], ["me/lib", "me/web"])
        self.assertEqual(body["path"], "packages/ui")

    def test_AC_5_1_answer_and_create_read_stdin(self):
        rc, _ = self.run_cli("answer", "j-1", "q-9", "-", stdin="a long\nanswer\n")
        self.assertEqual(rc, 0)
        self.assertEqual(self.hub.calls[-1][3], {"answer": "a long\nanswer"})
        rc, _ = self.run_cli("create", "--json", "-", stdin=json.dumps({"repo": "me/app", "title": "T",
                                                                         "prompt": "P", "tier": "opus"}))
        self.assertEqual(rc, 0)
        body = dict(self.hub.calls[-1][3])
        self.assertEqual(self.hub.calls[-1][1:3], ("POST", "/console/jobs"))
        self.assertEqual((body["repo"], body["title"], body["prompt"], body["tier"]), ("me/app", "T", "P", "opus"))

    def test_AC_5_1_ids_are_quoted_into_the_path(self):
        rc, _ = self.run_cli("job", "../../queue/claim")
        self.assertEqual(rc, 0)
        self.assertEqual(self.hub.calls[-1][2], "/console/jobs/..%2F..%2Fqueue%2Fclaim")

    def test_AC_5_1_the_hub_cli_env_has_no_token(self):
        self.run_cli("jobs")
        self.assertNotIn("OPS_CONSOLE_TOKEN", self.hub.made_with)
        self.assertNotIn(TOKEN, json.dumps(self.hub.made_with))


class TestHistory(Case):
    def test_history_labels_each_archive_with_its_terminal(self):
        self.hub.replies.append((200, [{"id": "a-1", "terminal": 1}, {"id": "a-2", "terminal": 2}, {"id": "a-0"}]))
        rc, out = self.run_cli("history")
        self.assertEqual(rc, 0, out)
        self.assertEqual([(x["id"], x["terminal"]) for x in json.loads(out)], [("a-1", 1), ("a-2", 2), ("a-0", 1)])


class TestNoToken(Case):
    def test_AC_5_2_without_a_token_nothing_is_sent(self):
        for argv in (("jobs",), ("approve", "j-1"), ("answer", "j-1", "q", "x")):
            with self.subTest(argv=argv):
                rc, out = self.run_cli(*argv, env={"PATH": "/bin"})
                self.assertEqual(rc, 2)
                self.assertIn("OPS_CONSOLE_TOKEN", out)
        self.assertEqual(self.hub.calls, [])

    def test_AC_5_2_bad_usage_is_rc_2_and_sends_nothing(self):
        for argv in (("reject", "j-1"), ("flag", "j-1", "nonsense", "why"), ("frobnicate",)):
            with self.subTest(argv=argv):
                rc, _ = self.run_cli(*argv)
                self.assertEqual(rc, 2)
        self.assertEqual(self.hub.calls, [])


class TestRefusals(Case):
    def test_AC_5_3_refusals_exit_1_with_error_and_detail(self):
        for status, err, detail in ((403, "wrong_lane", "job of another lane"), (409, "bad_state", "stopping"),
                                    (401, "bad_turn_token", "no live turn")):
            with self.subTest(status=status):
                self.hub.replies.append((status, {"error": err, "detail": detail}))
                rc, out = self.run_cli("approve", "j-1")
                self.assertEqual(rc, 1)
                self.assertIn(str(status), out)
                self.assertIn(err, out)
                self.assertIn(detail, out)
                self.assertNotIn(TOKEN, out)

    def test_AC_5_3_unreachable_hub_exits_1(self):
        from opsctl.hub import Unreachable

        class Down(FakeTurn):
            def call(self, *a, **kw):
                raise Unreachable("hub unreachable: x")
        self.hub.turn = lambda token: Down(self.hub, token)
        rc, out = self.run_cli("jobs")
        self.assertEqual(rc, 1)
        self.assertIn("unreachable", out)


class TestDispatch(unittest.TestCase):
    def test_AC_5_4_opsctl_console_goes_to_console_cli(self):
        from opsctl import cli
        self.assertIsNotNone(console_cli, "opsctl.console_cli is missing")
        with mock.patch.object(console_cli, "main", return_value=7) as m:
            self.assertEqual(cli.main(["console", "jobs", "--flag", "question"]), 7)
        m.assert_called_once_with(["jobs", "--flag", "question"])


if __name__ == "__main__":
    unittest.main()


class TestDrive(Case):
    """v3.25: the drive of a job."""

    def test_AC_5_1_create_drive_plan_sends_it(self):
        rc, out = self.run_cli("create", "--repo", "a/b", "--title", "t", "--prompt", "p", "--drive", "plan")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.hub.calls[-1][3]["drive"], "plan")
        rc, _ = self.run_cli("create", "--json", '{"repo": "a/b", "title": "t", "prompt": "p"}', "--drive", "plan")
        self.assertEqual(self.hub.calls[-1][3]["drive"], "plan")

    def test_AC_5_1_create_without_drive_sends_none(self):
        self.run_cli("create", "--repo", "a/b", "--title", "t", "--prompt", "p")
        self.assertNotIn("drive", self.hub.calls[-1][3])  # an older hub refuses unknown keys; the hub default is auto

    def test_AC_5_1_bad_drive_is_refused_here(self):
        rc, _ = self.run_cli("create", "--repo", "a/b", "--title", "t", "--prompt", "p", "--drive", "x")
        self.assertEqual(rc, 2)
        self.assertEqual(self.hub.calls, [])

    def test_AC_5_2_drive_routes(self):
        for argv, path, body in (
            (("drive", "J1", "plan"), "/console/jobs/J1/drive", {"drive": "plan"}),
            (("drive", "J1", "auto"), "/console/jobs/J1/drive", {"drive": "auto"}),
        ):
            with self.subTest(argv=argv):
                self.hub.calls.clear()
                rc, out = self.run_cli(*argv)
                self.assertEqual(rc, 0, out)
                self.assertEqual(self.hub.calls, [(TOKEN, "POST", path, body)])

    def test_AC_3_allow_merge_is_gone(self):
        rc, _ = self.run_cli("allow-merge", "J1")
        self.assertEqual(rc, 2)
        self.assertEqual(self.hub.calls, [])


class TestCloseUnmet(Case):
    """Job 438a609b, hub v3.106: the owner ends a merged job with after-merge items not met."""

    def test_438a609b_the_items_the_reason_and_the_follow_up_are_posted(self):
        rc, out = self.run_cli("close-unmet", "j-1", "--items", "3, done:2", "--reason", "r", "--follow-up", "j-2")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.hub.calls, [(TOKEN, "POST", "/console/jobs/j-1/close-unmet",
                                           {"items": ["3", "done:2"], "reason": "r", "follow_up": "j-2"})])

    def test_438a609b_without_the_flag_no_follow_up_is_sent(self):
        rc, out = self.run_cli("close-unmet", "j-1", "--items", "3", "--reason", "r")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.hub.calls[-1][3], {"items": ["3"], "reason": "r"})

    def test_438a609b_items_and_reason_are_required(self):
        for argv in (("--items", "3"), ("--reason", "r")):
            rc, _ = self.run_cli("close-unmet", "j-1", *argv)
            self.assertEqual(rc, 2)
        self.assertEqual(self.hub.calls, [])

    def test_438a609b_a_404_says_the_hub_may_be_too_old(self):
        self.hub.replies.append((404, {"error": "not_found", "detail": None}))
        rc, out = self.run_cli("close-unmet", "j-1", "--items", "3", "--reason", "r")
        self.assertEqual(rc, 1)
        self.assertIn("older than v3.106", out)

    def test_438a609b_the_lane_console_ends_a_job_so_only_on_the_owners_word(self):
        with open(os.path.join(ROOT, "agents/lane-console.md"), encoding="utf-8") as f:
            text = " ".join(f.read().split())
        self.assertRegex(text, r"`close-unmet <id> --items [^`]*--reason [^`]*\[--follow-up <id>\]`, owner turns only, "
                               r"after he said which items are not met")


class TestProjects(Case):
    """Hub v3.35: start and list the lane's projects."""
    CREATE = ("project", "create", "--title", "T", "--brief", "B", "--repo", "a/b", "--repo", "c/d")

    def test_project_create_posts_the_proposal_with_a_stable_key(self):
        rc, out = self.run_cli(*self.CREATE)
        self.assertEqual(rc, 0, out)
        tok, method, path, body = self.hub.calls[-1]
        self.assertEqual((tok, method, path), (TOKEN, "POST", "/console/projects"))
        key = body.pop("idempotency_key")
        self.assertTrue(key.startswith("console-project-personal-"), key)
        self.assertEqual(body, {"lane": "personal", "title": "T", "proposal": "B", "repos": ["a/b", "c/d"]})
        self.run_cli(*self.CREATE)
        self.assertEqual(self.hub.calls[-1][3]["idempotency_key"], key)

    def test_project_create_without_repo_leaves_the_repos_to_the_qualifier(self):
        rc, out = self.run_cli("project", "create", "--title", "T", "--brief", "B")
        self.assertEqual(rc, 0, out)
        tok, method, path, body = self.hub.calls[-1]
        self.assertEqual((method, path), ("POST", "/console/projects"))
        body.pop("idempotency_key")
        self.assertEqual(body, {"lane": "personal", "title": "T", "proposal": "B"})

    def test_project_create_bad_usage_sends_nothing(self):
        for argv in (("project", "create", "--brief", "B", "--repo", "a/b"),
                     ("project", "create", "--title", "T", "--repo", "a/b"),
                     ("project",)):
            with self.subTest(argv=argv):
                rc, _ = self.run_cli(*argv)
                self.assertEqual(rc, 2)
        rc, _ = self.run_cli(*self.CREATE, env={"PATH": "/bin", "OPS_CONSOLE_TOKEN": TOKEN})
        self.assertEqual(rc, 2)
        self.assertEqual(self.hub.calls, [])

    def test_project_show_wraps_the_turns_project_as_data(self):
        self.hub.replies.append((200, {"id": "P", "title": "Trip", "changes": []}))
        rc, out = self.run_cli("project", "show")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.hub.calls[-1][1:], ("GET", "/console/project", None))
        self.assertTrue(out.startswith("<<<data:project:"), out)
        self.assertIn('"title": "Trip"', out)

    def test_project_note_posts_the_text(self):
        rc, out = self.run_cli("project", "note", "x")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.hub.calls[-1], (TOKEN, "POST", "/console/project/changes", {"text": "x"}))

    def test_project_schedules(self):
        for argv, call in (
                (("project", "schedule", "P", "--cadence", "weekly", "--at", "08:30", "--weekday", "mon",
                  "--title", "T", "--prompt", "Do"), ("POST", "/console/projects/P/schedules",
                                                      {"cadence": "weekly", "at_hhmm": "08:30", "weekday": "mon",
                                                       "title": "T", "prompt": "Do"})),
                (("project", "schedule", "P", "--cadence", "daily", "--at", "07:00", "--title", "T", "--prompt", "Do"),
                 ("POST", "/console/projects/P/schedules",
                  {"cadence": "daily", "at_hhmm": "07:00", "title": "T", "prompt": "Do"})),
                (("project", "schedules", "P"), ("GET", "/console/projects/P/schedules", None)),
                (("project", "unschedule", "P", "S1"), ("DELETE", "/console/projects/P/schedules/S1", None))):
            with self.subTest(argv=argv):
                rc, out = self.run_cli(*argv)
                self.assertEqual(rc, 0, out)
                self.assertEqual(self.hub.calls[-1][1:], call)

    def test_project_note_and_schedule_bad_usage_sends_nothing(self):
        for argv in (("project", "note", ""), ("project", "schedule", "P", "--at", "08:00", "--title", "T")):
            with self.subTest(argv=argv):
                rc, _ = self.run_cli(*argv)
                self.assertEqual(rc, 2)
        self.assertEqual(self.hub.calls, [])

    def test_projects_lists_the_lane_with_an_optional_state(self):
        for argv, path in ((("projects",), "/console/projects"),
                           (("projects", "--state", "planning"), "/console/projects?state=planning")):
            rc, out = self.run_cli(*argv)
            self.assertEqual(rc, 0, out)
            self.assertEqual(self.hub.calls[-1], (TOKEN, "GET", path, None))


class TestAuditRun(Case):
    """Job 046b069c step 7: `opsctl console audit-run` on the hub lane console only."""
    HUB = {"PATH": "/bin", "OPS_CONSOLE_TOKEN": TOKEN, "OPS_CONSOLE_LANE": "hub"}
    PATH = "/admin/auditors/agent-improver/test"

    def test_targets_list(self):
        rc, out = self.run_cli("audit-run", "agent-improver", "--target", "agents/a.md", "--target", "agents/b.md",
                               env=dict(self.HUB))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.hub.calls, [(TOKEN, "POST", self.PATH, {"targets": ["agents/a.md", "agents/b.md"]})])

    def test_one_target(self):
        rc, out = self.run_cli("audit-run", "agent-improver", "--target", "agents/qualifier.md", env=dict(self.HUB))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.hub.calls, [(TOKEN, "POST", self.PATH, {"target": "agents/qualifier.md"})])

    def test_all(self):
        rc, out = self.run_cli("audit-run", "agent-improver", "--all", env=dict(self.HUB))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.hub.calls, [(TOKEN, "POST", self.PATH, {"all": True})])

    def test_hub_improver_all(self):
        """Job 71c23f27 step 4."""
        rc, out = self.run_cli("audit-run", "hub-improver", "--all", env=dict(self.HUB))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.hub.calls, [(TOKEN, "POST", "/admin/auditors/hub-improver/test", {"all": True})])

    def test_f60a353b_any_lane_sends_the_request(self):
        """Job f60a353b step 6: the work and personal consoles start a run too."""
        for lane in ("work", "personal"):
            with self.subTest(lane=lane):
                self.hub.calls.clear()
                rc, out = self.run_cli("audit-run", "agent-improver", "--all", env=dict(self.HUB, OPS_CONSOLE_LANE=lane))
                self.assertEqual(rc, 0, out)
                self.assertEqual(self.hub.calls, [(TOKEN, "POST", self.PATH, {"all": True})])

    def test_f60a353b_no_lane_is_refused_without_a_request(self):
        env = {k: v for k, v in self.HUB.items() if k != "OPS_CONSOLE_LANE"}
        rc, out = self.run_cli("audit-run", "agent-improver", "--all", env=env)
        self.assertNotEqual(rc, 0)
        self.assertIn("OPS_CONSOLE_LANE", out)
        self.assertEqual(self.hub.calls, [])

    def test_neither_or_both_is_a_usage_error(self):
        for argv in ((), ("--all", "--target", "agents/a.md")):
            with self.subTest(argv=argv):
                rc, _ = self.run_cli("audit-run", "agent-improver", *argv, env=dict(self.HUB))
                self.assertEqual(rc, 2)
        self.assertEqual(self.hub.calls, [])


class TestConnections(Case):
    """Hub v3.66: the lane's connections, a re-test and a HELPMEE, through the console token routes."""

    ROW = {"device_id": "d-1", "device_name": "zeepo", "lane": "personal", "name": "claude.ai Figma",
           "kind": "claude_ai_connector", "state": "expired", "detail": None, "last_error": "needs authentication",
           "checked_at": "2026-12-16T10:00:00Z", "changed_at": "2026-12-16T09:00:00Z",
           "fix": {"text": "On zeepo, open claude.ai connectors and reconnect Figma", "owner_only": True,
                   "url": "https://claude.ai/settings/connectors"}}

    def test_routes(self):
        for argv, method, path, body in (
            (("connections", "test"), "POST", "/console/connections/test", {}),
            (("connections", "test", "--device", "zeepo"), "POST", "/console/connections/test", {"device": "zeepo"}),
            (("connections", "helpmee", "zeepo", "claude.ai Figma"), "POST",
             "/console/connections/zeepo/claude.ai%20Figma/helpmee", {}),
        ):
            with self.subTest(argv=argv):
                self.hub.calls.clear()
                rc, out = self.run_cli(*argv)
                self.assertEqual(rc, 0, out)
                self.assertEqual(self.hub.calls, [(TOKEN, method, path, body)])

    def test_list_prints_one_line_per_connection_with_state_and_fix(self):
        self.hub.replies.append((200, [self.ROW]))
        rc, out = self.run_cli("connections")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.hub.calls, [(TOKEN, "GET", "/console/connections", None)])
        lines = out.strip().splitlines()
        self.assertEqual(len(lines), 1, out)
        for part in ("zeepo", "claude.ai Figma", "expired", "needs authentication", "reconnect Figma",
                     "https://claude.ai/settings/connectors"):
            self.assertIn(part, lines[0])

    def test_list_empty(self):
        self.hub.replies.append((200, []))
        rc, out = self.run_cli("connections")
        self.assertEqual(rc, 0, out)
        self.assertIn("no connections", out)

    def test_another_lanes_device_is_a_403(self):
        self.hub.replies.append((403, {"error": "wrong_lane", "detail": "another lane"}))
        rc, out = self.run_cli("connections", "test", "--device", "work-pc")
        self.assertEqual(rc, 1)
        self.assertIn("403 wrong_lane", out)


class TestProjectCreate7deb91f6(Case):
    """A project console's create verifies the hub linked the job to its project as a change job."""
    P = "proj-1234567890"
    ARGV = ("create", "--repo", "me/app", "--title", "T", "--prompt", "Do")

    def penv(self, project=P):
        e = {"PATH": "/bin", "OPS_CONSOLE_TOKEN": TOKEN, "OPS_CONSOLE_LANE": "personal"}
        if project:
            e["OPS_CONSOLE_PROJECT"] = project
        return e

    def test_linked_answer_exits_0_and_prints_the_job(self):
        job = {"id": "j-1", "project_id": self.P, "project_role": "change"}
        self.hub.replies.append((201, job))
        rc, out = self.run_cli(*self.ARGV, env=self.penv())
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.loads(out), job)

    def test_unlinked_answer_exits_1_with_project_link_missing(self):
        for job in ({"id": "j-1", "project_id": None, "project_role": None},
                    {"id": "j-1", "project_id": "other", "project_role": "change"},
                    {"id": "j-1", "project_id": self.P, "project_role": "section"},
                    {"id": "j-1"}):
            with self.subTest(job=job):
                self.hub.replies.append((200, job))
                rc, out = self.run_cli(*self.ARGV, env=self.penv())
                self.assertEqual(rc, 1, out)
                self.assertEqual(out, "opsctl console: project link missing: job j-1 was created in the lane, not in "
                                      "project %s; tell the owner, do not retry another way\n" % self.P)

    def test_project_key_differs_from_the_lane_key(self):
        self.run_cli(*self.ARGV, env=self.penv())
        lane_body = dict(self.hub.calls[-1][3])
        pkey = lane_body.pop("idempotency_key")
        self.assertTrue(pkey.startswith("console-personal-p%s-" % self.P[:8]), pkey)
        self.run_cli(*self.ARGV, env=self.penv(None))
        lkey = self.hub.calls[-1][3]["idempotency_key"]
        self.assertNotEqual(pkey.rsplit("-", 1)[1], lkey.rsplit("-", 1)[1])  # P is in the digest
        self.run_cli(*self.ARGV, env=self.penv("proj-1234567899"))
        self.assertNotEqual(self.hub.calls[-1][3]["idempotency_key"], pkey)

    def test_json_with_project_fields_is_refused(self):
        for k in ("project_id", "project_role"):
            with self.subTest(k=k):
                rc, out = self.run_cli("create", "--json", json.dumps({"title": "T", "prompt": "P", k: "x"}),
                                       env=self.penv())
                self.assertEqual(rc, 2)
                self.assertIn("the hub links the project from the turn; do not send project_id/project_role", out)
        self.assertEqual(self.hub.calls, [])

    def test_lane_turn_key_and_output_unchanged(self):
        import hashlib
        self.hub.replies.append((201, {"id": "j-1", "project_id": None}))
        rc, out = self.run_cli(*self.ARGV, env=self.penv(None))
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.loads(out), {"id": "j-1", "project_id": None})
        body = dict(self.hub.calls[-1][3])
        key = body.pop("idempotency_key")
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()[:24]
        self.assertEqual(key, "console-personal-%s" % digest)


class TestAnswerHelp(unittest.TestCase):
    def test_7ad76d45_help_says_how_to_pass_stdin_and_a_leading_dash(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            console_cli.parser().parse_args(["answer", "--help"])
        self.assertRegex(" ".join(out.getvalue().split()), r"- reads stdin.*put -- before.*starts with -")


class TestLaneProjectJobs(Case):
    """Job 7ad76d45: a lane console adds a job to a project, moves one and reads one project (hub v3.117)."""
    P = "proj-1234567890"
    CREATE = ("create", "--project", P, "--title", "T", "--prompt", "Do")
    LINKED = {"id": "j-1", "project_id": P, "project_role": "change"}
    PROJECT = {"id": P, "title": "Trip", "state": "active", "drive": "plan", "mode": "managed", "goal": "G",
               "repos": ["a/b"], "doc": "LONG DOC", "proposal": "LONG PROPOSAL", "usage": {},
               "sections": [{"key": "s1", "title": "One", "state": "active", "summary": "LONG SUMMARY",
                             "job": {"id": "j-1", "state": "building", "title": "x", "pr_urls": []}},
                            {"key": "s2", "title": "Two", "state": "ready", "summary": "LONG SUMMARY", "job": None}],
               "jobs": [{"id": "j-1", "title": "One", "state": "building", "project_role": "section", "flags": []}],
               "changes": [{"seq": n, "kind": "note", "text": "change-%d" % n, "actor": "a", "created_at": "t"}
                           for n in range(9)]}

    def test_7ad76d45_create_posts_the_project_job_with_a_stable_key(self):
        self.hub.replies += [(201, self.LINKED), (200, self.LINKED), (201, dict(self.LINKED, project_id="proj-1234567899"))]
        rc, out = self.run_cli(*self.CREATE)
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.loads(out), self.LINKED)
        _, method, path, body = self.hub.calls[-1]
        self.assertEqual((method, path), ("POST", "/console/projects/%s/jobs" % self.P))
        key = body.pop("idempotency_key")
        self.assertRegex(key, r"^console-personal-p%s-[0-9a-f]{24}$" % self.P[:8])
        self.assertEqual(body, {"title": "T", "prompt": "Do"})
        self.run_cli(*self.CREATE)
        self.assertEqual(self.hub.calls[-1][3]["idempotency_key"], key)
        self.run_cli("create", "--project", "proj-1234567899", "--title", "T", "--prompt", "Do")
        self.assertNotEqual(self.hub.calls[-1][3]["idempotency_key"], key)

    def test_7ad76d45_create_sends_the_repos_and_the_drive(self):
        self.hub.replies.append((201, self.LINKED))
        rc, out = self.run_cli(*self.CREATE, "--repo", "a/b", "--related", "c/d", "--drive", "plan")
        self.assertEqual(rc, 0, out)
        body = self.hub.calls[-1][3]
        body.pop("idempotency_key")
        self.assertEqual(body, {"title": "T", "prompt": "Do", "repo": "a/b", "related_repos": ["c/d"], "drive": "plan"})

    def test_7ad76d45_create_bad_usage_sends_nothing(self):
        project_console = {"PATH": "/bin", "OPS_CONSOLE_TOKEN": TOKEN, "OPS_CONSOLE_LANE": "personal",
                           "OPS_CONSOLE_PROJECT": self.P}
        for argv, env, why in (
                (("create", "--project", self.P, "--json", "{}"), None, "--json"),
                (self.CREATE + ("--path", "web"), None, "--path"),
                (self.CREATE, project_console, "leave out --project"),
                (("create", "--project", self.P, "--title", "T"), None, "--prompt"),
                (self.CREATE + ("--related", "c/d"), None, "--repo"),
                (("create", "--project", "", "--title", "T", "--prompt", "Do"), None, "bad id")):
            with self.subTest(argv=argv):
                rc, out = self.run_cli(*argv, env=env)
                self.assertEqual(rc, 2, out)
                self.assertIn(why, out)
        self.assertEqual(self.hub.calls, [])

    def test_7ad76d45_an_unlinked_answer_exits_1(self):
        self.hub.replies.append((201, {"id": "j-1", "project_id": None}))
        rc, out = self.run_cli(*self.CREATE)
        self.assertEqual(rc, 1, out)
        self.assertIn("project link missing: job j-1", out)

    def test_7ad76d45_move_posts_the_board(self):
        for board in (self.P, "general-work"):
            with self.subTest(board=board):
                rc, out = self.run_cli("move", "j 1", board)
                self.assertEqual(rc, 0, out)
                self.assertEqual(self.hub.calls[-1][1:], ("POST", "/console/jobs/j%201/board", {"board_id": board}))

    def test_7ad76d45_move_needs_a_job_and_a_board(self):
        for argv in (("move", "j-1"), ("move",), ("move", "j-1", "")):
            with self.subTest(argv=argv):
                rc, out = self.run_cli(*argv)
                self.assertEqual(rc, 2, out)
        self.assertEqual(self.hub.calls, [])

    def test_7ad76d45_project_show_id_prints_a_short_view_as_data(self):
        self.hub.replies.append((200, self.PROJECT))
        rc, out = self.run_cli("project", "show", self.P)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.hub.calls[-1][1:], ("GET", "/console/projects/%s" % self.P, None))
        first, *lines, last = out.rstrip("\n").split("\n")
        self.assertTrue(first.startswith("<<<data:project:"), first)
        self.assertTrue(last.startswith("<<<end:"), last)
        view = json.loads("\n".join(lines))
        self.assertEqual(view, {
            "id": self.P, "title": "Trip", "state": "active", "drive": "plan", "mode": "managed", "goal": "G", "repos": ["a/b"],
            "sections": [{"key": "s1", "title": "One", "state": "active", "job": {"id": "j-1", "state": "building"}},
                         {"key": "s2", "title": "Two", "state": "ready", "job": None}],
            "jobs": [{"id": "j-1", "title": "One", "state": "building", "project_role": "section"}],
            "changes": self.PROJECT["changes"][-5:]})

    def test_7ad76d45_project_show_without_an_id_is_unchanged(self):
        self.hub.replies.append((200, self.PROJECT))
        rc, out = self.run_cli("project", "show")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.hub.calls[-1][1:], ("GET", "/console/project", None))
        self.assertIn("LONG DOC", out)

    def test_7ad76d45_a_refusal_exits_1_with_the_hubs_reason(self):
        commands = (self.CREATE, ("move", "j-1", self.P), ("project", "show", self.P))
        for status, error, detail in ((403, "forbidden", "create it with drive plan, or approve it outside the project"),
                                      (403, "wrong_lane", "not your lane"), (409, "bad_state", "a done project takes no jobs"),
                                      (404, "not_found", "no such project")):
            for argv in commands:
                with self.subTest(status=status, error=error, argv=argv):
                    self.hub.replies.append((status, {"error": error, "detail": detail}))
                    rc, out = self.run_cli(*argv)
                    self.assertEqual(rc, 1, out)
                    self.assertIn("%d %s: %s" % (status, error, detail), out)
                    self.assertEqual("hub is older" in out, status == 404)

    def test_7ad76d45_a_404_names_what_is_missing_and_the_hub_version(self):
        for argv, what in ((self.CREATE, "no such project in this lane, or the hub is older than v3.117"),
                           (("project", "show", self.P), "no such project in this lane, or the hub is older than v3.117"),
                           (("move", "j-1", self.P), "no such job or board in this lane, or the hub is older than v3.104")):
            with self.subTest(argv=argv):
                self.hub.replies.append((404, {"error": "not_found", "detail": "no such route"}))
                rc, out = self.run_cli(*argv)
                self.assertEqual(rc, 1, out)
                self.assertIn(what, out)

    def test_7ad76d45_a_404_of_a_plain_create_or_show_blames_no_version(self):
        for argv in (("create", "--title", "T", "--prompt", "Do"), ("project", "show")):
            with self.subTest(argv=argv):
                self.hub.replies.append((404, {"error": "not_found", "detail": "x"}))
                rc, out = self.run_cli(*argv)
                self.assertEqual(rc, 1, out)
                self.assertNotIn("hub is older", out)
