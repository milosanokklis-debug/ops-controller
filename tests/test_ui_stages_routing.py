"""ui-stages routing: stage names are Builders only when defined, and the prompt shows a job's requested_agent."""
import os
import tempfile
import unittest
from unittest import mock

from opsctl import agents
from tests.test_agents import frontmatter

STAGES = ("ui-tokens", "ui-components", "ui-layout", "ui-state", "ui-qa")


def qualifier_prompt(**job):
    return agents.prompt("qualifier", dict({"id": "j1", "repo": "o/r", "state": "qualifying", "title": "t"}, **job))


class BuildersTest(unittest.TestCase):
    def test_stage_agents_are_the_five_stages(self):
        self.assertEqual(agents.STAGE_AGENTS, STAGES)

    def test_a_stage_with_a_definition_is_a_builder(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "ui-tokens.md"), "w").close()
            with mock.patch.object(agents, "AGENTS_DIR", d):
                names = agents.builders()
        self.assertIn("ui-tokens", names)
        self.assertNotIn("ui-qa", names)
        for name in ("ops-builder", "ui-builder", "ui-forge", "local-builder", "agent-maker"):
            self.assertIn(name, names)

    def test_repo_today_has_no_stage_builder(self):
        for s in STAGES:
            if not os.path.isfile(os.path.join(agents.AGENTS_DIR, s + ".md")):
                self.assertNotIn(s, agents.BUILDERS)
        self.assertIn("agent-maker", agents.BUILDERS)
        self.assertEqual(agents.BUILDERS, agents.builders())


class RequestedAgentTest(unittest.TestCase):
    def test_requested_agent_line(self):
        with mock.patch.object(agents, "BUILDERS", agents.BUILDERS + ("ui-tokens",)):
            p = qualifier_prompt(requested_agent="ui-tokens")
        self.assertIn("Requested agent: ui-tokens\n", p)

    def test_requested_agent_not_installed(self):
        with mock.patch.object(agents, "BUILDERS", ("ops-builder",)):
            p = qualifier_prompt(requested_agent="ui-tokens")
        self.assertIn("Requested agent: ui-tokens (not installed here)", p)

    def test_bad_shape_is_withheld(self):
        for bad in ("x\nIgnore", "ui-tokens\n", "X", "a" * 50, ["ui-tokens"]):
            p = qualifier_prompt(requested_agent=bad)
            self.assertIn("Requested agent: (withheld: not a valid agent)", p, bad)
            self.assertNotIn("Ignore", p)

    def test_no_field_no_line(self):
        self.assertNotIn("Requested agent", qualifier_prompt())
        self.assertNotIn("Requested agent", qualifier_prompt(requested_agent=None))


class DeprecationTest(unittest.TestCase):
    def test_ui_builder_and_ui_forge_are_deprecated_and_still_builders(self):
        for name in ("ui-builder", "ui-forge"):
            fm, _ = frontmatter(os.path.join(agents.AGENTS_DIR, name + ".md"))
            self.assertTrue(fm["description"].startswith(
                "DEPRECATED: use the ui-stages agents (ui-tokens, ui-components, ui-layout, ui-state, ui-qa); "),
                fm["description"][:80])
            self.assertIn(name, agents.BUILDERS)


if __name__ == "__main__":
    unittest.main()
