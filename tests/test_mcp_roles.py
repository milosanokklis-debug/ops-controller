"""Each listener role starts only the plugin MCP servers its agent definition (and the subagents it may spawn) names
in tools:. The servers are gated by OPS_MCP_SERVERS (unset = all, comma list = only those, "" = none)."""
import glob
import os
import re
import unittest

from opsctl import agents

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = re.compile(r"mcp__plugin_[a-z0-9-]+_([a-z0-9-]+)__")


def definitions():
    """agent name -> its raw tools: line (None when it has none), read straight from agents/*.md."""
    out = {}
    for path in glob.glob(os.path.join(ROOT, "agents", "*.md")):
        head = open(path).read().split("\n---\n", 1)[0]
        name = re.search(r"^name:\s*(\S+)", head, re.M).group(1)
        tools = re.search(r"^tools:(.*)$", head, re.M)
        out[name] = tools.group(1) if tools else None
    return out


def listener_agents():
    return sorted(set([n for n, _ in agents.ROLES.values()] + list(agents.PROJECT_QUALIFIERS.values())
                      + list(agents.BUILDERS) + [n for n in definitions() if n.startswith("ui-forge-")]
                      + ["lane-console", "lane-console-events"]))


class McpServersTest(unittest.TestCase):
    def test_every_listener_agent_has_a_definition(self):
        defs = definitions()
        for name in listener_agents():
            self.assertIn(name, defs)

    def test_expected_sets(self):
        for name in ("qualifier", "bigbosssteven", "project-scribe", "project-planner", "project-qualifier",
                     "lane-console", "lane-console-events"):
            with self.subTest(name=name):
                self.assertEqual(agents.mcp_servers(name), set())
        self.assertEqual(agents.mcp_servers("ops-builder"), {"context7", "semgrep"})
        self.assertEqual(agents.mcp_servers("local-builder"), {"context7", "semgrep"})
        self.assertEqual(agents.mcp_servers("qa-kevin"), {"semgrep"})
        for name in ("ui-builder", "ui-forge"):
            with self.subTest(name=name):
                self.assertTrue({"context7", "semgrep", "playwright", "chrome-devtools"} <= agents.mcp_servers(name))

    def test_devops_is_not_gated(self):
        self.assertIsNone(agents.mcp_servers("devops"))

    def test_no_server_a_definition_names_is_left_out(self):
        defs = definitions()
        for name in listener_agents():
            with self.subTest(name=name):
                got = agents.mcp_servers(name)
                if got is None:
                    continue
                tools = defs[name] or ""
                self.assertLessEqual(set(SERVER.findall(tools)), got)
                sub = re.search(r"Agent\(([^)]*)\)", tools)
                for s in [x.strip() for x in sub.group(1).split(",")] if sub else []:
                    if s in defs:  # a local subagent's servers reach its parent's set
                        self.assertLessEqual(set(SERVER.findall(defs[s] or "")), got, s)
                    else:
                        self.assertLessEqual(agents.mcp_servers(s), got, s)

    def test_plugin_subagents(self):
        self.assertEqual(agents.mcp_servers("kit-code:reviewer"), {"context7", "semgrep"})
        self.assertEqual(agents.mcp_servers("kit-design:design-auditor"), {"playwright", "chrome-devtools"})
        self.assertEqual(agents.mcp_servers("Explore"), set())

    def test_an_agent_with_no_tools_line_needs_an_explicit_entry(self):
        for name, tools in definitions().items():
            if tools is None:
                with self.subTest(name=name):
                    self.assertIn(name, agents.MCP_FIXED)

    def test_subagent_servers_reach_the_parent(self):
        lines = {"p": " Read, Agent(kit-code:reviewer, c), mcp__plugin_kit-core_playwright__*",
                 "c": " Read, mcp__plugin_kit-design_shadcn__*", "any": " Read, Agent"}
        self.assertEqual(agents.mcp_servers("p", lines), {"playwright", "context7", "semgrep", "shadcn"})
        self.assertIsNone(agents.mcp_servers("any", lines))

    def test_unknown_agent_raises(self):
        with self.assertRaises(ValueError):
            agents.mcp_servers("no-such-agent")
        with self.assertRaises(ValueError):
            agents.mcp_servers("kit-code:no-such-agent")


if __name__ == "__main__":
    unittest.main()
