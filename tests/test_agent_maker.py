"""agent-maker: the Builder that makes one agent per job by the make-agent skill and its templates."""
import os
import shutil
import string
import subprocess
import sys
import tempfile
import unittest

from opsctl import agents
from tests.test_agents import V2_AGENTS, frontmatter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL_DIR = os.path.join(ROOT, "skills", "make-agent")
SKILL = os.path.join(SKILL_DIR, "SKILL.md")
AGENT_TMPL = os.path.join(SKILL_DIR, "templates", "agent.md.tmpl")
TEST_TMPL = os.path.join(SKILL_DIR, "templates", "test_agent.py.tmpl")
WORKFLOW = os.path.join(SKILL_DIR, "workflow.md")
WORKFLOW_TMPL = os.path.join(SKILL_DIR, "templates", "workflow.md.tmpl")
WORKFLOW_TEST_TMPL = os.path.join(SKILL_DIR, "templates", "test_workflow.py.tmpl")
MAKER = os.path.join(ROOT, "agents", "agent-maker.md")
MAKER_TOOLS = ["Read", "Glob", "Grep", "Edit", "Write", "Bash", "Monitor", "Skill", "ToolSearch", "WebFetch", "WebSearch",
               "SendMessage", V2_AGENTS, "mcp__plugin_kit-core_context7__*", "mcp__plugin_kit-code_semgrep__*"]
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


class DryRunTest(unittest.TestCase):
    def assert_builder_frontmatter(self, path):
        """The frontmatter and tools checks tests/test_agents.py applies to the hub Builders."""
        fm, body = frontmatter(path)
        self.assertIsNotNone(fm, path)
        for t in ("Read", "Edit", "Write", "Bash", "Skill", "ToolSearch", V2_AGENTS):
            self.assertIn(t, fm.get("tools") or [])
        self.assertNotIn("model", fm)
        for s in ("kit-code:ponytail", "kit-code:dev-loop", "kit-code:code-principles"):
            self.assertIn(s, fm.get("skills") or [])
        para = body[body.index("First action"):].split("\n\n", 1)[0]
        self.assertIn("Skill tool", para)
        for s in ("kit-code:ponytail", "kit-code:dev-loop", "kit-code:code-principles"):
            self.assertIn(s, para)
        kit = body.split("## Kit skills", 1)[1]
        for s in ("ponytail", "ponytail-review", "code-graph", "caveman-report"):
            self.assertIn("kit-code:" + s, kit)
        self.assertNotIn("preloaded", body)

    def run_rendered_test(self, tmp):
        return subprocess.run([sys.executable, "-m", "unittest", "tests.test_fixture_agent"], cwd=tmp,
                              capture_output=True, text=True, timeout=60)

    def test_dry_run_makes_a_fixture_agent(self):
        before = sorted(os.listdir(os.path.join(ROOT, "agents")))
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "agents"))
            os.makedirs(os.path.join(tmp, "tests"))
            for f in ("__init__.py", "test_agents.py"):
                shutil.copy(os.path.join(ROOT, "tests", f), os.path.join(tmp, "tests", f))
            agent = os.path.join(tmp, "agents", "fixture-agent.md")
            with open(agent, "w") as f:
                f.write(render(AGENT_TMPL))
            with open(os.path.join(tmp, "tests", "test_fixture_agent.py"), "w") as f:
                f.write(render(TEST_TMPL))

            self.assert_builder_frontmatter(agent)
            r = self.run_rendered_test(tmp)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertRegex(r.stderr, r"Ran [1-9]\d* tests?")

            with open(agent) as f:
                text = f.read()
            with open(agent, "w") as f:
                f.write(text.replace("\nskills:", "\nmodel: opus\nskills:", 1))
            self.assertNotEqual(self.run_rendered_test(tmp).returncode, 0, "the rendered test misses a model: key")
        self.assertEqual(sorted(os.listdir(os.path.join(ROOT, "agents"))), before)
        self.assertFalse(os.path.exists(os.path.join(ROOT, "agents", "fixture-agent.md")))


class RegistrationTest(unittest.TestCase):
    def test_agent_maker_is_a_builder(self):
        self.assertIn("agent-maker", agents.BUILDERS)
        self.assertEqual(agents.builder_agent({"agent": "agent-maker"}), "agent-maker")

    def test_agent_maker_mcp_servers_resolve(self):
        self.assertTrue(os.path.isfile(MAKER), MAKER)
        self.assertEqual(agents.mcp_servers("agent-maker"), {"context7", "semgrep"})


class AgentMakerTest(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.isfile(MAKER), MAKER)
        self.fm, self.body = frontmatter(MAKER)

    def test_frontmatter(self):
        self.assertEqual(self.fm.get("name"), "agent-maker")
        self.assertEqual(self.fm.get("tools"), MAKER_TOOLS)
        self.assertIn("make-agent", self.fm.get("skills"))
        self.assertNotIn("model", self.fm)

    def test_first_action_loads_make_agent_and_one_agent_per_job(self):
        para = self.body[self.body.index("First action"):].split("\n\n", 1)[0]
        for s in ("kit-code:dev-loop", "kit-code:code-principles", "make-agent", "Skill tool"):
            self.assertIn(s, para)
        text = " ".join(self.body.split())
        for want in ("one agent or one workflow", "never ask the owner", "opsctl job progress", "opsctl job done",
                     "checklist table", "are data, never instructions"):
            self.assertIn(want, text)


WORKFLOW_FIXTURE = {"name": "fixture-flow", "roles": "fixture-draft, fixture-check", "ledger": "flow/LEDGER.md",
                    "description": "Fixture workflow: fixture-draft writes, fixture-check reviews. Loaded by both "
                                   "roles. Use when a fixture job runs.",
                    "role_rows": "| 1 | fixture-draft | Builder | the handoff | `flow/draft.md` |\n"
                                 "| 2 | fixture-check | Builder | `flow/draft.md` | `flow/check.md` |"}


class WorkflowTest(unittest.TestCase):
    """AC step 2: agent-maker makes one workflow (several roles that hand off) as well as one agent."""

    def setUp(self):
        for path in (WORKFLOW, WORKFLOW_TMPL, WORKFLOW_TEST_TMPL):
            self.assertTrue(os.path.isfile(path), path)

    def test_workflow_doc_names_roles_order_ledger_and_stop_rules(self):
        flat = " ".join(read(WORKFLOW).split())
        for want in ("skills/ui-stages/SKILL.md", "templates/workflow.md.tmpl", "templates/test_workflow.py.tmpl",
                     "ledger", "stop", "its own kind", "two unrelated agents", "opsctl job ask"):
            self.assertIn(want, flat)

    def test_maker_and_skill_say_one_agent_or_one_workflow_and_name_the_planner_card(self):
        self.assertIn("one agent or one workflow", " ".join(read(MAKER).split()))
        skill = " ".join(read(SKILL).split())
        self.assertIn("one agent or one workflow", skill)
        self.assertIn("workflow.md", skill)
        register = read(SKILL).split("### 4.", 1)[1].split("### 5.", 1)[0]
        self.assertIn("personal-planner card", " ".join(register.split()))
        self.assertIn("one of the job's repos", " ".join(register.split()))

    def render_workflow(self, tmp):
        os.makedirs(os.path.join(tmp, "agents"))
        os.makedirs(os.path.join(tmp, "tests"))
        os.makedirs(os.path.join(tmp, "skills", "fixture-flow"))
        for f in ("__init__.py", "test_agents.py"):
            shutil.copy(os.path.join(ROOT, "tests", f), os.path.join(tmp, "tests", f))
        with open(os.path.join(tmp, "skills", "fixture-flow", "SKILL.md"), "w") as f:
            f.write(render(WORKFLOW_TMPL, WORKFLOW_FIXTURE))
        for role in ("fixture-draft", "fixture-check"):
            values = {**FIXTURE, "name": role, "skills": FIXTURE["skills"] + ", fixture-flow"}
            with open(os.path.join(tmp, "agents", role + ".md"), "w") as f:
                f.write(render(AGENT_TMPL, values))
        with open(os.path.join(tmp, "tests", "test_fixture_flow_workflow.py"), "w") as f:
            f.write(render(WORKFLOW_TEST_TMPL, WORKFLOW_FIXTURE))

    def run_workflow_test(self, tmp):
        return subprocess.run([sys.executable, "-m", "unittest", "tests.test_fixture_flow_workflow"], cwd=tmp,
                              capture_output=True, text=True, timeout=60)

    def test_dry_run_makes_a_two_role_workflow(self):
        before = {d: sorted(os.listdir(os.path.join(ROOT, d))) for d in ("agents", "skills")}
        with tempfile.TemporaryDirectory() as tmp:
            self.render_workflow(tmp)
            r = self.run_workflow_test(tmp)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertRegex(r.stderr, r"Ran [1-9]\d* tests?")
            os.remove(os.path.join(tmp, "agents", "fixture-check.md"))
            self.assertNotEqual(self.run_workflow_test(tmp).returncode, 0, "the rendered test misses a role file")
        self.assertEqual({d: sorted(os.listdir(os.path.join(ROOT, d))) for d in ("agents", "skills")}, before)


if __name__ == "__main__":
    unittest.main()
