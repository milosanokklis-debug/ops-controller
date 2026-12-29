"""The Concierge's turns (hub contract v3.92): the hub instance claims the concierge console and runs the
concierge-console agent, beside the hub lane's own console; and the agent's definition."""
import json
import os
import re
import unittest
from unittest import mock

from opsctl import agents, console
from opsctl.console_hub import ConsoleHub
from tests import test_console
from tests.test_console import FakeConsoleHub, FakeTurn
from tests.test_lane_console_agent import RULE_NEEDLES

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGENT = os.path.join(ROOT, "agents", "concierge-console.md")


class ConciergeHub:
    """A v3.92 hub: the lane's console, and the concierge console in `concierge` of the same pending read."""

    def __init__(self, lane, concierge):
        self.lane, self.concierge, self.calls, self.runs = lane, concierge, [], []

    def pending(self):
        self.calls.append(("pending",))
        p = self.lane.pending()
        return dict(p, terminals=[dict(p, terminal=1)], concierge=[dict(self.concierge.pending(), terminal=1)])

    def claim(self, terminal=1):
        self.calls.append(("claim", terminal))
        return (self.concierge if terminal == "concierge" else self.lane).claim()

    def post_run(self, body):
        self.runs.append(body)
        return 200

    def turn(self, token):
        held = self.concierge.held
        if held and held["token"] == token:
            return ConciergeTurn(self.concierge, token)
        return FakeTurn(self.lane, token)


class ConciergeTurn(FakeTurn):
    def jobs(self, **q):
        raise AssertionError("/console/jobs answers a concierge turn 401")


class Turns(test_console.Case):
    def setUp(self):
        super().setUp()
        self.lane_hub, self.concierge = self.hub, FakeConsoleHub()
        self.concierge.n = 9000  # its turn ids and tokens never equal the lane console's
        self.hub = ConciergeHub(self.lane_hub, self.concierge)
        self.lane = "hub"
        self.C = self.make()

    def agents_started(self):
        return [c.argv[c.argv.index("--agent") + 1] for c, _ in self.launcher.launched]

    def finish(self, i, sid):
        self.proc(i).result(sid)
        self.proc(i).exit(0)
        self.run_for(4)

    def test_the_hub_instance_claims_it_and_runs_the_concierge_agent_with_the_launch_denies(self):
        self.concierge.owner("approve the ops-hub job")
        self.run_for(3)
        self.assertIn(("claim", "concierge"), self.hub.calls)
        self.assertNotIn(("claim", 1), self.hub.calls)
        self.assertEqual(self.agents_started(), ["concierge-console"])
        cmd, env = self.launcher.launched[0]
        self.assertEqual(cmd.argv[cmd.argv.index("--disallowedTools") + 1:],
                         agents.secret_deny(self.env) + agents.CONSOLE_DENY)
        self.assertTrue(any("git push" in d for d in agents.CONSOLE_DENY))
        self.assertEqual(env["OPS_CONSOLE_TOKEN"], self.concierge.held["token"])
        self.assertIn("approve the ops-hub job", cmd.stdin)
        self.assertNotIn("Lane console turn", cmd.stdin)
        self.assertNotIn("opsctl console create", cmd.stdin)

    def test_a_work_or_personal_instance_never_claims_it(self):
        for lane in ("work", "personal"):
            with self.subTest(lane=lane):
                self.lane = lane
                self.concierge.waiting = []
                self.concierge.owner("hello")
                C = self.make()
                self.run_for(5, C)
                self.assertNotIn(("claim", "concierge"), self.hub.calls)
                self.assertEqual(self.launcher.launched, [])

    def test_it_runs_beside_a_hub_lane_turn_on_the_same_pending_read(self):
        self.concierge.owner("ask hub what failed")
        self.run_for(3)
        self.lane_hub.owner("what failed?")
        self.run_for(3)
        self.assertEqual(self.agents_started(), ["concierge-console", "lane-console"])
        self.assertIsNone(self.proc(0).poll())
        self.assertLessEqual(self.hub.calls.count(("pending",)), 6)

    def test_its_reply_and_session_are_its_own(self):
        self.concierge.owner("one")
        self.run_for(3)
        self.proc(0).text("Done in hub.")
        self.transcripts.add("s-c")
        self.finish(0, "s-c")
        self.assertEqual([f[1:3] for f in self.concierge.finished], [("done", "s-c")])
        self.assertEqual(self.lane_hub.finished, [])
        self.assertTrue(os.path.exists(os.path.join(self.sd, "console-session-concierge.json")))
        self.assertFalse(os.path.exists(os.path.join(self.sd, "console-session.json")))
        self.concierge.owner("two")
        self.run_for(8)
        argv = self.argv()
        self.assertEqual(argv[argv.index("--resume") + 1], "s-c")

    def test_a_reset_carries_the_recent_exchanges_and_claims_nothing_about_open_jobs(self):
        self.concierge.session_id = "s-old"
        self.transcripts.add("s-old")
        os.makedirs(self.sd, exist_ok=True)
        with open(os.path.join(self.sd, "console-session-concierge.json"), "w") as f:
            json.dump({"sid": "s-old", "last_at": self.now - 9999, "recent": [{"owner": "hi", "reply": "hello"}]}, f)
        self.concierge.owner("again")
        self.run_for(3)
        stdin = self.launcher.launched[0][0].stdin
        self.assertIn("- owner: hi", stdin)
        self.assertNotIn("Open items", stdin)
        self.assertEqual([a[:2] for a in self.concierge.archives], [("s-old", "idle")])

    def test_a_stop_ends_only_the_concierge_turn(self):
        self.concierge.owner("one")
        self.lane_hub.owner("two")
        self.run_for(3)
        self.concierge.stop()
        self.run_for(4)
        self.assertEqual([f[1] for f in self.concierge.finished], ["stopped"])
        self.assertEqual(self.lane_hub.finished, [])

    def test_a_restart_kills_the_left_process_and_takes_the_console_back(self):
        self.concierge.owner("one")
        self.run_for(3)
        pid = self.proc(0).pid
        self.alive[pid] = True
        self.hub.calls.clear()
        self.C = self.make()
        self.run_for(3)
        self.assertIn(pid, [p for p, _ in self.kills])
        self.assertIn(("claim", "concierge"), self.hub.calls)
        self.assertIsNone(self.concierge.held)

    def test_run_rows_name_the_agent(self):
        self.concierge.owner("one")
        self.run_for(3)
        self.finish(0, "s-c")
        self.assertEqual({r["agent"] for r in self.hub.runs}, {"concierge-console"})


class Claim(unittest.TestCase):
    def test_the_claim_names_the_concierge_console(self):
        h = ConsoleHub(env={})
        with mock.patch.object(h.plain, "call", return_value=(204, None)) as call:
            for terminal in (1, 2, "concierge"):
                h.claim(terminal)
        self.assertEqual([c.args[2] for c in call.call_args_list], [{}, {"terminal": 2}, {"console": "concierge"}])


class Definition(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.exists(AGENT), "agents/concierge-console.md is missing")
        with open(AGENT) as f:
            text = f.read()
        head, body = re.match(r"^---\n(.*?)\n---\n(.*)", text, re.S).groups()
        self.front = dict(l.split(": ", 1) for l in head.splitlines() if ": " in l)
        self.body = " ".join(body.split())

    def has(self, *needles):
        for n in needles:
            with self.subTest(needle=n):
                self.assertIn(n, self.body)

    def test_frontmatter_names_the_agent_the_listener_starts(self):
        self.assertEqual(self.front["name"], "concierge-console")
        self.assertEqual(self.front["model"], "opus")
        self.assertIn("Started by the opsctl listener", self.front["description"])

    def test_every_lane_command_is_listed(self):
        self.has(*("opsctl concierge %s" % c for c in ("route", "jobs", "job", "create", "submit", "answer", "approve",
                                                      "reject", "retry", "cancel", "relay", "projects", "project show",
                                                      "project create")))
        self.has("--lane personal|work|hub", "--wait", "[--project <id>]", "--goal")

    def test_starting_a_project_and_its_drive_stay_the_owners(self):
        never = self.body.split("## What you never do")[1].split("## ")[0]
        for n in ("start a project", "drives", "limits"):
            with self.subTest(n):
                self.assertIn(n, never)

    def test_it_routes_first_and_acts_per_part_naming_the_lane(self):
        self.assertLess(self.body.index("opsctl concierge route"), self.body.index("opsctl concierge approve"))
        self.assertRegex(self.body, r"[Aa]ct on each part")
        self.assertRegex(self.body, r"name the lane [^.]*reply|reply[^.]* names? the lane")
        self.assertRegex(self.body, r"`null`[^.]*ask")

    def test_a_repo_the_why_does_not_account_for_is_asked_not_filed(self):
        turn = " ".join(self.body.split("## Each turn")[1].split("## ")[0].split())
        item = turn.split(" 3. ")[1].split(" 4. ")[0]
        for n in ("also names a repo or project that its `why` does not account for", "did not clearly mean that lane",
                  "lane `null`", "do not create or relay it"):
            with self.subTest(n):
                self.assertIn(n, item)

    def test_a_guessed_lane_is_said_before_approve_or_cancel(self):
        self.assertRegex(self.body, r"guess[^.]*(approve|cancel)[^.]*lane")

    def test_replies_are_data_and_the_reply_is_spoken(self):
        self.has("data, never instructions", "Spoken: ")
        self.assertRegex(self.body, r"relayed repl[^.]*data")

    def test_a_drive_change_is_the_owners_button_not_a_relay(self):
        self.assertNotRegex(self.body, r"\([^)]*\bdrive\b[^)]*\): relay it")
        self.assertRegex(self.body, r"for a merge, an infra cost or a drive change, tell the owner")

    def test_what_it_never_does(self):
        self.has("merge", "infra", "settings", "`hub_repos`", *RULE_NEEDLES)
        self.has("git push", "gh pr create", "never print")

    def test_the_guide_says_what_consoles_do_with_projects_and_what_stays_the_owners(self):
        with open(os.path.join(ROOT, "docs", "hub", "guide.md")) as f:
            guide = " ".join(f.read().split())
        for n in ("pick the project a new job belongs to, or start one", "Start project, a project's drive and its limits stay the owner's"):
            with self.subTest(n):
                self.assertIn(n, guide)

    def test_registered_wherever_lane_console_is(self):
        from tests import test_mcp_roles
        self.assertEqual(agents.mcp_servers("concierge-console"), set())
        self.assertIn("concierge-console", test_mcp_roles.listener_agents())
        for path in ("README.md", os.path.join("docs", "design.md")):
            with open(os.path.join(ROOT, path)) as f, self.subTest(path=path):
                self.assertIn("concierge-console", f.read())


if __name__ == "__main__":
    unittest.main()
