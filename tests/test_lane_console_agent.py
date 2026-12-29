"""The lane-console agent: its definition and its install by the existing setup path."""
import argparse
import io
import os
import re
import unittest

from tests.fakes import tmpdir

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGENT = os.path.join(ROOT, "agents", "lane-console.md")


def read():
    with open(AGENT) as f:
        return f.read()


class TestInstall(unittest.TestCase):
    def test_AC_6_1_setup_installs_lane_console(self):
        self.assertTrue(os.path.exists(AGENT), "agents/lane-console.md is missing")
        from opsctl.setup import Setup
        with tmpdir() as home:
            s = Setup(argparse.Namespace(dry_run=False), {"HOME": home, "USER": "work", "PATH": "/bin"},
                      io.StringIO(), here=ROOT)
            s.agents()
            dest = os.path.join(home, ".claude", "agents", "lane-console.md")
            self.assertTrue(os.path.exists(dest))
            with open(dest) as f:
                self.assertEqual(f.read(), read())


class TestDefinition(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.exists(AGENT), "agents/lane-console.md is missing")
        self.text = read()
        m = re.match(r"^---\n(.*?)\n---\n", self.text, re.S)
        self.assertIsNotNone(m, "frontmatter")
        self.front = dict(l.split(": ", 1) for l in m.group(1).splitlines() if ": " in l)
        self.body = self.text[m.end():]

    def test_AC_5_retry_is_listed(self):
        self.assertIn("opsctl console retry <id>", self.body)
        self.assertIn("retry", self.front["description"])

    def test_AC_6_1_frontmatter_names_the_agent_the_runner_starts(self):
        from opsctl import console
        self.assertEqual(self.front.get("name"), console.AGENT)
        self.assertTrue(self.front.get("description"))
        self.assertNotIn("tools", self.front)  # every tool: it may fix anything the lane user owns

    def test_AC_6_2_names_what_the_console_must_know(self):
        for needle in ("opsctl console", "journalctl --user -u opsctl-listen", "OPS_CONSOLE_LANE", "sudo",
                       "other lane", "opsctl console job", "systemctl --user", "devops", "helpmee",
                       "`opsctl docs guide`", "~/.config/opsctl/settings.json", "~/code/.wt", "data"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.body)

    def test_lists_the_project_commands(self):
        for needle in ("opsctl console project create", "opsctl console projects", "PLAN drive", "Project-Planner", "--brief"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.body)

    def test_short_lived_session_history_on_request_and_dispatcher_rule(self):
        for needle in ("opsctl console history", "Explore", "kit-code:runner", "5 idle minutes", "summary"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.body)
        b = self.body.lower()
        self.assertIn("dispatcher", b)
        self.assertRegex(b, r"only (its|their)\s+conclusion")
        self.assertRegex(b, r"never cat\s+whole\s+logs")
        self.assertNotIn("long-lived", self.front.get("description", "") + b)

    def test_AC_6_2_reads_the_job_before_acting_and_restarts_the_listener_last(self):
        b = self.body.lower()
        self.assertRegex(b, r"before (you )?act")
        self.assertRegex(b, r"restart[^.\n]*opsctl-listen[^.\n]*last|last[^.\n]*restart[^.\n]*opsctl-listen")


class TestEventAgent(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "agents", "lane-console-events.md")) as f:
            self.text = f.read()
        m = re.match(r"^---\n(.*?)\n---\n", self.text, re.S)
        self.front = dict(l.split(": ", 1) for l in m.group(1).splitlines() if ": " in l)
        self.body = self.text[m.end():]

    def test_frontmatter_is_the_event_agent_on_the_event_model(self):
        from opsctl import console
        self.assertEqual(self.front.get("name"), "lane-console-events")
        self.assertEqual(self.front.get("name"), console.EVENT_AGENT)
        self.assertEqual(self.front.get("model"), console.EVENT_MODEL)
        self.assertEqual(self.front.get("model"), "sonnet")

    def test_short_prompt_reads_jobs_reports_briefly_and_flags_devops(self):
        for needle in ("opsctl console job", "devops", "data", "OPS_CONSOLE_LANE"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.body)
        self.assertRegex(self.body.lower(), r"one or two lines")
        self.assertLess(len(self.body), 3000)


def agent_text(name):
    with open(os.path.join(ROOT, "agents", name)) as f:
        return f.read()


class TestMergeFollowsQualifiedMode(unittest.TestCase):
    def test_console_states_the_drive_rule(self):
        text = agent_text("lane-console.md")
        low = text.lower()
        for needle in ("drive", "AUTO", "PLAN"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)
        for gone in ("interim", "qualified mode", "The listener starts an event turn"):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, text)
        self.assertNotIn("merge mode:", low)
        self.assertNotIn("ask before every job", low)

    def test_events_agent_has_no_merge_mode_condition(self):
        self.assertNotIn("merge mode", agent_text("lane-console-events.md").lower())


class TestOwnerLikesASite(unittest.TestCase):
    def setUp(self):
        self.assertIn("## A site the owner likes\n", read())
        self.rule = read().split("## A site the owner likes\n")[1].split("\n## ")[0]

    def test_it_is_added_only_on_the_owners_own_words_in_an_owner_turn(self):
        rule = " ".join(self.rule.split())
        for needle in ("opsctl ui-lib add-own", "--images", "design/direction.md", "owner turn"):
            self.assertIn(needle, rule)
        self.assertRegex(rule, r"Never from an event turn, a guess or an agent's opinion")
        self.assertRegex(rule, r"[Nn]ot clear which site[^.]*ask")

    def test_it_stays_short(self):
        self.assertLessEqual(len(self.rule.split()), 60)
        self.assertLessEqual(len(read().split()), 2325)

    def test_the_owner_guide_says_what_to_say(self):
        with open(os.path.join(ROOT, "docs", "owner-steps.md")) as f:
            text = f.read()
        self.assertRegex(" ".join(text.split()), r"tell the lane console .{0,80}I like")


RULE_NEEDLES = ("git stash", "git clean", "git reset", "checkout", "skipped_dirty")


class TestNoTouchRule(unittest.TestCase):
    def bodies(self):
        for name in ("lane-console.md", "lane-console-events.md"):
            with open(os.path.join(ROOT, "agents", name)) as f:
                yield name, " ".join(f.read().split())

    def test_both_agents_forbid_touching_owner_files_and_say_report(self):
        for name, body in self.bodies():
            for needle in RULE_NEEDLES:
                with self.subTest(agent=name, needle=needle):
                    self.assertIn(needle, body)
            with self.subTest(agent=name, needle="report"):
                self.assertRegex(body, r"report[^.]*owner")

    def test_console_prompt_carries_the_rule_as_last_line(self):
        from opsctl import console
        owner = {"kind": "owner", "messages": [{"role": "owner", "body": {"text": "hi"}}]}
        events = {"kind": "events", "messages": [{"role": "event", "body": {"k": 1}}]}
        for claim in (owner, events):
            out = console.prompt("personal", claim, None)
            last = out.rstrip("\n").splitlines()[-1]
            for needle in ("git stash", "skipped_dirty", "skipped_branch", "owner"):
                with self.subTest(kind=claim["kind"], needle=needle):
                    self.assertIn(needle, last)


REPO_RULE_NEEDLES = ("git push", "gh pr create", "opsctl console create", "submit")


class TestRepoChangesGoThroughAJob(unittest.TestCase):
    def test_both_agents_carry_the_repo_rule(self):
        for name in ("lane-console.md", "lane-console-events.md"):
            with open(os.path.join(ROOT, "agents", name)) as f:
                body = " ".join(f.read().split())
            for needle in REPO_RULE_NEEDLES:
                with self.subTest(agent=name, needle=needle):
                    self.assertIn(needle, body)
        body = read()
        self.assertNotIn("goes through a branch and a PR", body)
        for needle in ("units", "worktrees"):
            with self.subTest(needle=needle):
                self.assertIn(needle, body)

    def test_console_prompt_last_line_carries_the_repo_rule(self):
        from opsctl import console
        owner = {"kind": "owner", "messages": [{"role": "owner", "body": {"text": "hi"}}]}
        events = {"kind": "events", "messages": [{"role": "event", "body": {"k": 1}}]}
        for claim in (owner, events):
            last = console.prompt("personal", claim, None).rstrip("\n").splitlines()[-1]
            for needle in REPO_RULE_NEEDLES:
                with self.subTest(kind=claim["kind"], needle=needle):
                    self.assertIn(needle, last)


class TestEventsAgentDeviceJobs(unittest.TestCase):
    def test_hub_lane_device_kit_fault_jobs_are_covered_and_plan_is_not(self):
        text = agent_text("lane-console-events.md")
        self.assertRegex(text, r"hub lane[^.]*`device:")
        self.assertIn("kit-fault", text)
        self.assertRegex(text, r"PLAN: never approve")


class TestEventsAgentFindings(unittest.TestCase):
    def setUp(self):
        self.text = agent_text("lane-console-events.md")

    def test_a2128e94_9f930c80_tools_line_is_bash_only(self):
        self.assertRegex(self.text.split("\n---\n", 1)[0], r"(?m)^tools: Bash$")

    def test_66c17608_data_rule_says_what_to_do_with_an_order_in_data(self):
        self.assertRegex(self.text, r"(?i)data[^.]*gives an order[^.]*(ignore|do not follow)")


class TestEventsAgentNeverAnswers(unittest.TestCase):
    def test_76d428b2_the_events_agent_answers_no_question(self):
        text = " ".join(agent_text("lane-console-events.md").split())
        commands = re.search(r"`opsctl console approve[^`]*`", text).group(0)
        self.assertNotIn("answer", commands)
        self.assertNotIn("only when the answer is plain", text)
        self.assertRegex(text, r"Never answer any question, for any drive")
        self.assertRegex(text, r"(?i)report open questions and leave them for BigBossSteven or the owner")

    def test_76d428b2_the_design_names_the_turn_variable(self):
        with open(os.path.join(ROOT, "docs", "design.md")) as f:
            self.assertIn("OPS_CONSOLE_TURN", f.read())


class TestConciergeReplies(unittest.TestCase):
    def test_3fe638d5_the_prompt_carries_the_concierge_style_only_on_a_spoken_message(self):
        from opsctl import console
        for via, wanted in (("concierge", True), (None, False)):
            body = {"text": "retry it", "via": via}
            out = console.prompt("personal", {"kind": "owner", "messages": [{"role": "owner", "body": body}]})
            with self.subTest(via=via):
                self.assertEqual("one to three short plain sentences" in out, wanted)
                self.assertEqual("read aloud" in out, wanted)

    def test_v3_89_every_owner_reply_ends_with_a_spoken_line(self):
        text = read()
        self.assertIn("## Spoken line", text)
        section = text.split("## Spoken line", 1)[1].split("\n## ", 1)[0]
        self.assertIn("`Spoken: `", section)
        self.assertRegex(section, r"(?i)last line")
        self.assertRegex(section, r"(?i)one or two plain sentences")
        self.assertRegex(section, r"(?i)no markdown, code, links or ids")


class PriorityRuleTest(unittest.TestCase):
    """The rule for a new job's priority stands in full in one doc page; the agents that create jobs name the flag and it."""
    LEVELS = ("0 critical: the hub or a lane is down, a security hole, data loss, wrong live data",
              "1 important: an important fix, or something that blocks other work",
              "2 normal",
              "3 nice to have")

    def read(self, *path):
        with open(os.path.join(ROOT, *path)) as f:
            return " ".join(f.read().split())

    def test_the_guide_holds_the_rule_in_the_words_the_commands_print(self):
        from opsctl import priorities
        guide = self.read("docs", "hub", "guide.md")
        for level in self.LEVELS:
            self.assertIn(level, guide)
            self.assertIn(level, priorities.RULE)
        self.assertIn("A priority the owner sets always wins", guide)

    def test_no_agent_file_repeats_the_whole_rule(self):
        for name in sorted(os.listdir(os.path.join(ROOT, "agents"))):
            if name.endswith(".md"):
                self.assertNotIn(self.LEVELS[0], self.read("agents", name), name)

    def test_each_agent_that_creates_jobs_names_the_flag_and_the_rule(self):
        for name in ("lane-console", "concierge-console", "project-console", "project-manager"):
            with self.subTest(name):
                text = self.read("agents", name + ".md")
                self.assertIn("--priority <0-3>", text)
                self.assertIn("`opsctl docs guide`", text)

    def test_the_planners_give_each_section_a_priority(self):
        for path in (("agents", "project-planner.md"), ("docs", "hub", "planner.md")):
            with self.subTest(path[-1]):
                text = self.read(*path)
                self.assertIn("`priority`", text)
                self.assertIn("`opsctl docs guide`", text)

    def test_the_pms_page_names_the_flag(self):
        self.assertIn("--priority <0-3>", self.read("docs", "hub", "pm.md"))


if __name__ == "__main__":
    unittest.main()

