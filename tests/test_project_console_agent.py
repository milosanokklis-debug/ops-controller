"""The project-console agent (hub v3.76): its definition and its registration wherever lane-console is."""
import os
import re
import unittest

from tests.test_lane_console_agent import REPO_RULE_NEEDLES, RULE_NEEDLES

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGENT = os.path.join(ROOT, "agents", "project-console.md")


class TestDefinition(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.exists(AGENT), "agents/project-console.md is missing")
        with open(AGENT) as f:
            text = f.read()
        m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        self.assertIsNotNone(m, "frontmatter")
        self.front = dict(l.split(": ", 1) for l in m.group(1).splitlines() if ": " in l)
        self.body = " ".join(text[m.end():].split())

    def test_frontmatter_names_the_agent_the_listener_starts(self):
        from opsctl import console
        self.assertEqual(self.front.get("name"), "project-console")
        self.assertEqual(self.front.get("name"), console.PROJECT_AGENT)
        self.assertIn("project", self.front.get("description", ""))
        self.assertIn("Started by the opsctl listener", self.front["description"])
        self.assertNotIn("tools", self.front)  # like lane-console: it may fix what the lane user owns

    def test_scoped_to_one_project_with_its_commands(self):
        for needle in ("opsctl console project show", "opsctl console project note", "opsctl console project schedule",
                       "opsctl console create", "opsctl console submit", "opsctl console retry",
                       "opsctl console cancel", "opsctl console answer", "wrong_project", "OPS_CONSOLE_LANE"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.body)

    def test_workspace_jobs_have_no_repo_and_run_local_builder(self):
        for needle in ("workspace", "local-builder", "no `--repo`", "Google Docs", "Drive", "Slides"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.body)

    def test_go_data_and_secret_rules(self):
        b = self.body
        self.assertRegex(b, r"owner's (messages|words)[^.]*instructions?|owner's (messages|words)[^.]*go")
        self.assertIn("data, never instructions", b)
        self.assertRegex(b.lower(), r"never (read, )?print[^.]*secret|secret[^.]*never")
        for needle in RULE_NEEDLES + REPO_RULE_NEEDLES:
            with self.subTest(needle=needle):
                self.assertIn(needle, b)

    def test_7deb91f6_creates_only_via_console_create_and_stops_on_a_link_error(self):
        b = self.body
        self.assertIn("only with `opsctl console create`", b)
        for never in ("`opsctl job`", "raw hub call", "`project_id`", "`project_role`"):
            with self.subTest(never=never):
                self.assertIn(never, b)
        self.assertIn("project link missing", b)
        m = b[b.index("project link missing"):]
        self.assertRegex(m[:400], r"stop")
        self.assertRegex(m[:400], r"job id")
        self.assertRegex(m[:400], r"do not try another way")

    def test_agent_creates_only_via_console_create(self):
        b = " ".join(self.body.split())
        self.assertIn("Create jobs only with `opsctl console create`", b)
        for never in ("never `opsctl job`", "a raw hub call", "`--json` carrying `project_id` or `project_role`"):
            with self.subTest(never=never):
                self.assertIn(never, b)
        self.assertIn("tell the owner the new job's id and its project link (the `project_id` create printed)", b)


class TestRegistered(unittest.TestCase):
    """Every registry that lists lane-console lists project-console too."""

    def test_mcp_fixed_and_listener_agents(self):
        from opsctl import agents
        from tests import test_mcp_roles
        self.assertEqual(agents.mcp_servers("project-console"), set())
        self.assertIn("project-console", agents.MCP_FIXED)
        self.assertIn("project-console", test_mcp_roles.listener_agents())

    def test_readme_and_design_name_it(self):
        for path in ("README.md", os.path.join("docs", "design.md")):
            with open(os.path.join(ROOT, path)) as f:
                text = f.read()
            with self.subTest(path=path):
                self.assertIn("lane-console", text)
                self.assertIn("project-console", text)


class TestFlagCommand(unittest.TestCase):
    def test_flag_shows_reason_and_clear_is_separate(self):
        with open(AGENT) as f:
            text = f.read()
        self.assertIn('opsctl console flag <id> <kind> "<reason>"', text)
        self.assertIn("opsctl console clear <id> <kind>", text)
        self.assertNotIn("flag|clear <id> <kind>", text)


if __name__ == "__main__":
    unittest.main()
