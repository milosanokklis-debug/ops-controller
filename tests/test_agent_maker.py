"""agent-maker: the Builder that makes one agent per job by the make-agent skill and its templates."""
import os
import string
import tempfile
import unittest

from tests.test_agents import V2_AGENTS, frontmatter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL_DIR = os.path.join(ROOT, "skills", "make-agent")
SKILL = os.path.join(SKILL_DIR, "SKILL.md")
AGENT_TMPL = os.path.join(SKILL_DIR, "templates", "agent.md.tmpl")
TEST_TMPL = os.path.join(SKILL_DIR, "templates", "test_agent.py.tmpl")
SOURCES = ("https://code.claude.com/docs/en/sub-agents", "https://www.anthropic.com/engineering/building-effective-agents",
           "https://github.com/VoltAgent/awesome-claude-code-subagents", "https://github.com/wshobson/agents",
           "https://github.com/tobrun/agent-factory")
FIXTURE = {"name": "fixture-agent",
           "description": "Fixture Builder. Builds one approved hub job of the fixture kind. Started by the opsctl "
                          "listener; never asks the owner.",
           "tools": "Read, Glob, Grep, Edit, Write, Bash, Monitor, Skill, ToolSearch, SendMessage, " + V2_AGENTS,
           "model": "sonnet",
           "skills": "kit-code:ponytail, kit-code:dev-loop, kit-code:code-principles"}


def read(path):
    with open(path) as f:
        return f.read()


def render(path, values=FIXTURE):
    return string.Template(read(path)).substitute(values)


class SkillTest(unittest.TestCase):
    def setUp(self):
        for path in (SKILL, AGENT_TMPL, TEST_TMPL):
            self.assertTrue(os.path.isfile(path), path)

    def test_skill_frontmatter_says_when_and_by_whom(self):
        fm, _ = frontmatter(SKILL)
        self.assertEqual((fm or {}).get("name"), "make-agent")
        desc = fm.get("description") or ""
        self.assertIn("agent-maker", desc)
        self.assertIn("Use when", desc)

    def test_skill_is_short_and_names_the_registration_list(self):
        text = read(SKILL)
        self.assertLess(len(text.splitlines()), 150)
        flat = " ".join(text.split())
        for want in ("AC-02", "docs/agent-checklist.md", "opsctl/agents.py", "BUILDERS", "AGENTS",
                     "scripts/sync-agent-sections.py", "docs/contract.md", "src/lib/ops/agents.ts",
                     "docs/agent-research/", "templates/agent.md.tmpl", "templates/test_agent.py.tmpl"):
            self.assertIn(want, flat)

    def test_skill_steps_in_order(self):
        _, body = frontmatter(SKILL)
        heads = [ln for ln in body.splitlines() if ln.startswith("### ")]
        words = ("research", "kind", "definition", "register", "test", "checklist")
        self.assertEqual(len(heads), len(words), heads)
        for head, word in zip(heads, words):
            self.assertIn(word, head.lower())

    def test_skill_links_each_source_with_the_date_read(self):
        text = read(SKILL)
        for url in SOURCES:
            line = next((ln for ln in text.splitlines() if url in ln), "")
            self.assertTrue(line, url)
            self.assertRegex(line, r"read \d{4}-\d{2}-\d{2}", url)

    def test_agent_template_renders_a_builder_without_a_model_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "fixture-agent.md")
            with open(path, "w") as f:
                f.write(render(AGENT_TMPL))
            fm, body = frontmatter(path)
        self.assertEqual(fm.get("name"), "fixture-agent")
        self.assertEqual(fm.get("description"), FIXTURE["description"])
        self.assertIn(V2_AGENTS, fm.get("tools"))
        self.assertNotIn("model", fm)
        self.assertIn("`sonnet`", body)

    def test_test_template_renders_to_python(self):
        compile(render(TEST_TMPL), "test_fixture_agent.py", "exec")


if __name__ == "__main__":
    unittest.main()
