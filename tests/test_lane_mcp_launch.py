"""A Builder starts with the MCP servers attached to its lane; every other launch stays as it was."""
import json
import os
import re
import shutil
import unittest

from opsctl import agents, lane_mcp
from tests.test_lane_mcp import LaneCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SID = "0b2f6f0e-1111-4222-8333-444455556666"


class LaunchCase(LaneCase):
    def setUp(self):
        super().setUp()
        self.agents = os.path.join(self.envs["hub"]["HOME"], ".claude", "agents")
        os.makedirs(self.agents)
        for n in ("builder", "local-builder", "ui-tokens"):
            shutil.copy(os.path.join(ROOT, "agents", n + ".md"), os.path.join(self.agents, ("ops-" if n == "builder" else "") + n + ".md"))

    def attach(self, lane="hub"):
        self.assertEqual(self.job(lane, "attach", "fake", self.server("open").url)[0], 0)

    def argv(self, lane, role="builder", agent="ops-builder", resume=False, **kw):
        job = {"id": "j1", "agent": agent, "tier": "opus"}
        return agents.command(role, job, "/w", env=self.envs[lane], **({"resume": SID} if resume else {"session_id": SID}), **kw).argv

    def without_profile_rules(self, argv):
        """argv apart from the deny rules that keep every role out of a profile folder."""
        return [a for a in argv if not re.search(r"^(Read|Edit|Bash)\(.*/opsctl/mcp", a)]


class BuilderTest(LaunchCase):
    def test_start_and_resume_carry_the_config_and_the_tools(self):
        self.attach()
        for resume in (False, True):
            argv = self.argv("hub", resume=resume)
            at = argv.index("--mcp-config")
            self.assertEqual(argv[at + 1], lane_mcp.config_path(self.envs["hub"]))
            self.assertTrue(argv[at + 2].startswith("--"), "the flag takes several values")
            self.assertEqual(argv[argv.index("--agent") + 1], "ops-builder")
            self.assertIn("mcp__hub-fake__*", json.loads(argv[argv.index("--agents") + 1])["ops-builder"]["tools"])

    def test_the_agent_keeps_its_file_apart_from_the_new_tools(self):
        path = os.path.join(self.agents, "ops-builder.md")
        with open(path) as f:
            text = f.read().replace("\nskills:", "\nmodel: opus\ncolor: \"blue\"\nmaxTurns: 40\nbackground: false\ndisallowedTools: Bash(rm *), Edit\nskills:", 1)
        with open(path, "w") as f:
            f.write(text)
        self.attach()
        argv = self.argv("hub")
        got = json.loads(argv[argv.index("--agents") + 1])
        self.assertEqual(list(got), ["ops-builder"])
        got = got["ops-builder"]
        head, body = text.split("\n---\n", 1)
        fields = dict(line.split(": ", 1) for line in head.splitlines()[1:])
        self.assertEqual(set(got), (set(fields) - {"name"}) | {"prompt"})
        self.assertEqual(got["prompt"], body.strip())
        self.assertEqual(got["description"], fields["description"])
        self.assertEqual(got["tools"][-1], "mcp__hub-fake__*")
        self.assertEqual(", ".join(got["tools"][:-1]), fields["tools"])
        self.assertIn("Agent(kit-code:reviewer, kit-code:simplicity-reviewer, kit-code:verifier, kit-code:runner, Explore)", got["tools"])
        self.assertEqual(", ".join(got["skills"]), fields["skills"])
        self.assertEqual((got["model"], got["color"], got["maxTurns"], got["background"]), ("opus", "blue", 40, False))
        self.assertEqual(got["disallowedTools"], ["Bash(rm *)", "Edit"])

    def test_every_builder_agent_gets_its_own_definition(self):
        self.attach()
        for name in ("local-builder", "ui-tokens"):
            argv = self.argv("hub", agent=name)
            self.assertEqual(list(json.loads(argv[argv.index("--agents") + 1])), [name])

    def test_an_agent_file_without_a_tools_line_needs_no_definition(self):
        path = os.path.join(self.agents, "ops-builder.md")
        with open(path) as f:
            text = re.sub(r"\ntools:.*", "", f.read(), count=1)
        with open(path, "w") as f:
            f.write(text)
        self.attach()
        argv = self.argv("hub")
        self.assertIn("--mcp-config", argv)
        self.assertNotIn("--agents", argv)

    def test_a_definition_that_cannot_be_carried_over_stops_the_launch(self):
        self.attach()
        path = os.path.join(self.agents, "ops-builder.md")
        with open(path) as f:
            text = f.read()
        with open(path, "w") as f:
            f.write(text.replace("\nskills:", "\nhooks:\n  Stop: x\nskills:", 1))
        with self.assertRaisesRegex(ValueError, "ops-builder"):
            self.argv("hub")
        os.remove(path)
        with self.assertRaisesRegex(ValueError, "ops-builder"):
            self.argv("hub")

    def test_a_managed_builder_may_use_them_past_the_connector_hook(self):
        self.attach()
        argv = self.argv("hub", managed=True)
        self.assertIn("--mcp-config", argv)
        self.assertNotIn("--agents", argv)
        hook = json.loads(argv[argv.index("--settings") + 1])["hooks"]["PreToolUse"][-1]["matcher"]
        for tool, refused in (("mcp__hub-fake__hello", False), ("mcp__plugin_x__y", False), ("mcp__hub-fake2__hello", True),
                              ("mcp__personal-fake__hello", True), ("mcp__claude_ai_Gmail__send", True)):
            self.assertEqual(bool(re.search(hook, tool)), refused, tool)


class UnchangedTest(LaunchCase):
    CASES = [(lane, role, resume) for lane in ("hub", "personal") for role in ("builder", "qualifier", "steven", "devops", "qa-kevin", "taskmaster")
             for resume in (False, True)]

    def launches(self):
        return {c: self.without_profile_rules(self.argv(c[0], c[1], resume=c[2])) for c in self.CASES}

    def test_only_the_hub_lanes_builder_changes(self):
        before = self.launches()
        self.attach()
        after = self.launches()
        self.assertEqual({c for c in self.CASES if before[c] != after[c]}, {("hub", "builder", False), ("hub", "builder", True)})

    def test_after_the_last_remove_every_argv_is_the_old_one(self):
        before = {c: self.argv(c[0], c[1], resume=c[2]) for c in self.CASES}
        self.attach()
        self.assertEqual(self.job("hub", "remove", "fake")[0], 0)
        self.assertEqual({c: self.argv(c[0], c[1], resume=c[2]) for c in self.CASES}, before)

    def test_a_key_server_without_its_key_starts_nothing(self):
        before = self.launches()
        self.assertEqual(self.job("hub", "attach", "fake", self.server("key").url)[0], 0)
        self.assertEqual(self.launches(), before)


if __name__ == "__main__":
    unittest.main()
