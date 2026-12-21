"""agent-researcher: the Builder, its haiku reader, the agent-research skill and the first two research notes."""
import os
import re
import unittest

from opsctl import agents
from tests.test_agents import frontmatter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOTES = os.path.join(ROOT, "docs", "agent-research")
WEB = ("WebFetch", "WebSearch")
LICENSE = re.compile(r"licen[sc]e|MIT|Apache|CC-BY|BSD|ISC|unknown|none found", re.I)


def agent(name):
    path = os.path.join(ROOT, "agents", name + ".md")
    return frontmatter(path) if os.path.isfile(path) else (None, "")


def read(*parts):
    path = os.path.join(ROOT, *parts)
    if not os.path.isfile(path):
        return None
    with open(path) as f:
        return f.read()


class AgentTest(unittest.TestCase):
    def test_researcher_is_a_registered_builder(self):
        self.assertIn("agent-researcher", agents.BUILDERS)

    def test_researcher_is_a_builder_without_web_tools(self):
        fm, body = agent("agent-researcher")
        self.assertIsNotNone(fm, "agents/agent-researcher.md is missing")
        self.assertEqual(fm.get("name"), "agent-researcher")
        self.assertTrue(fm.get("description"))
        self.assertNotIn("model", fm)
        tools = fm.get("tools") or []
        for t in WEB:
            self.assertNotIn(t, tools)
        self.assertIn("Skill", tools)
        self.assertIn("Monitor", tools)
        self.assertIn("Agent(agent-research-reader, kit-code:reviewer, "
                      "kit-code:simplicity-reviewer, kit-code:verifier, kit-code:runner, Explore)", tools)
        for want in ("## What is an instruction", "opsctl job ask", "opsctl job done", "agent-research"):
            self.assertIn(want, body)

    def test_sources_come_only_from_the_reader(self):
        skill = read("skills", "agent-research", "SKILL.md")
        self.assertNotIn("agent-improver-research", read("agents", "agent-researcher.md"))
        self.assertNotIn("agent-improver-research", skill)
        self.assertIn("https://github.com/garrytan/gstack", skill)

    def test_reader_is_a_haiku_web_helper(self):
        fm, body = agent("agent-research-reader")
        self.assertIsNotNone(fm, "agents/agent-research-reader.md is missing")
        self.assertEqual(fm.get("name"), "agent-research-reader")
        self.assertTrue(fm.get("description"))
        self.assertEqual(fm.get("model"), "haiku")
        self.assertEqual(sorted(fm.get("tools") or []), ["WebFetch", "WebSearch"])
        self.assertIn("300 words", body)
        self.assertIn("data", body)


class SkillTest(unittest.TestCase):
    def test_skill_is_short_and_named(self):
        text = read("skills", "agent-research", "SKILL.md")
        self.assertIsNotNone(text, "skills/agent-research/SKILL.md is missing")
        self.assertLess(len(text.splitlines()), 150)
        m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        self.assertTrue(m)
        self.assertIn("name: agent-research", m.group(1))
        self.assertIn("description:", m.group(1))
        for src in ("anthropics/skills", "VoltAgent", "wshobson/agents", "docs/agent-checklist.md"):
            self.assertIn(src, text)


class NotesTest(unittest.TestCase):
    def patterns(self, text):
        part = text.split("Patterns that work")
        self.assertGreater(len(part), 1, "no 'Patterns that work' heading")
        lines = []
        for chunk in part[1:]:
            for line in chunk.split("\n"):
                if re.match(r"^#{1,3} ", line):
                    break
                if line.startswith("- "):
                    lines.append(line)
        return lines

    def check_note(self, name):
        text = read("docs", "agent-research", name)
        self.assertIsNotNone(text, name + " is missing")
        lines = self.patterns(text)
        self.assertTrue(lines, name + " has no pattern bullets")
        for line in lines:
            self.assertRegex(line, r"https://", line)
            self.assertRegex(line, LICENSE, line)
            self.assertRegex(line, r"\d{4}-\d{2}-\d{2}", line)
        self.assertIn("Apply here", text)
        return text

    def test_ui_stage_agents_note(self):
        text = self.check_note("ui-stage-agents.md").lower()
        for h in ("tokens", "components", "layout", "state", "qa", "stage handoff"):
            self.assertRegex(text, r"(?m)^#{2,3} .*" + h)

    def test_agent_making_note(self):
        text = self.check_note("agent-making.md")
        self.assertIn("AC-02", text)
        self.assertIn("docs/agent-checklist.md", text)


if __name__ == "__main__":
    unittest.main()
