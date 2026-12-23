"""Each listener role starts only the plugin MCP servers its agent definition (and the subagents it may spawn) names
in tools:. The servers are gated by OPS_MCP_SERVERS (unset = all, comma list = only those, "" = none)."""
import glob
import os
import re
import unittest

from opsctl import agents, console
from tests import test_listener
from tests.fakes import FakeHandle, tmpdir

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
                      + [console.AGENT, console.EVENT_AGENT, console.PROJECT_AGENT, console.CONCIERGE_AGENT]))


class McpServersTest(unittest.TestCase):
    def test_every_listener_agent_has_a_definition(self):
        defs = definitions()
        for name in listener_agents():
            self.assertIn(name, defs)

    def test_expected_sets(self):
        for name in ("qualifier", "bigbosssteven", "project-scribe", "project-manager", "project-planner", "project-qualifier",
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
                    if s in defs:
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


def listed(e):
    return set(filter(None, e["OPS_MCP_SERVERS"].split(",")))


class EnvTest(unittest.TestCase):
    BASE = {"PATH": "/usr/bin", "HOME": "/h", "OPS_MCP_SERVERS": "context7"}  # the listener's own value never leaks

    def setUp(self):
        t = tmpdir()
        self.addCleanup(t.cleanup)
        self.sd = t.name

    def jobs(self):
        yield "qualifier", {"id": "j"}
        for pr in agents.PROJECT_QUALIFIERS:
            yield "qualifier", {"id": "j", "project_role": pr}
        for a in agents.BUILDERS + (None, "builder"):
            yield "builder", {"id": "j", "agent": a}
        for role in agents.ROLES:
            if role not in ("qualifier", "builder"):
                yield role, {"id": "j"}

    def test_each_role_gets_its_agents_servers(self):
        defs = definitions()
        for role, job in self.jobs():
            name = agents.agent_name(role, job)
            with self.subTest(role=role, agent=name):
                e = agents.env(self.BASE, role, "j", self.sd, job=job)
                want = agents.mcp_servers(name)
                if want is None:
                    self.assertNotIn("OPS_MCP_SERVERS", e)
                    continue
                self.assertEqual(e["OPS_MCP_SERVERS"], ",".join(sorted(want)))
                self.assertLessEqual(set(SERVER.findall(defs[name] or "")), listed(e))

    def test_known_sets_in_env(self):
        env = lambda role, **job: agents.env(self.BASE, role, "j", self.sd, job=dict(job, id="j"))
        self.assertEqual(env("qualifier")["OPS_MCP_SERVERS"], "")
        self.assertEqual(env("builder", agent="ops-builder")["OPS_MCP_SERVERS"], "context7,semgrep")
        self.assertEqual(env("builder", agent="local-builder")["OPS_MCP_SERVERS"], "context7,semgrep")
        self.assertTrue({"playwright", "chrome-devtools"} <= listed(env("builder", agent="ui-builder")))
        self.assertTrue({"playwright", "chrome-devtools"} <= listed(env("builder", agent="ui-forge")))
        self.assertEqual(env("qa-kevin")["OPS_MCP_SERVERS"], "semgrep")
        self.assertEqual(env("scribe")["OPS_MCP_SERVERS"], "")
        self.assertEqual(env("manager", project_role="plan")["OPS_MCP_SERVERS"], "")
        self.assertNotIn("OPS_MCP_SERVERS", env("devops"))

    def test_console_turns_get_none(self):
        e = console.console_env(self.BASE, "personal", "/st", "tok")
        self.assertEqual(e["OPS_MCP_SERVERS"], "")
        self.assertEqual(agents.mcp_servers("lane-console"), set())
        self.assertEqual(agents.mcp_servers("lane-console-events"), set())


class ListenerLaunchTest(test_listener.Case):
    """The listener's own launches carry the variable: the stage agents and the aux agents (Steven, Devops)."""

    def envs(self):
        return [(env["OPSCTL_ROLE"], env.get("OPS_MCP_SERVERS")) for _, env in self.launcher.launched]

    def test_qualifier(self):
        self.qualifying()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=101))
        self.run_for(5)
        self.assertEqual(self.envs(), [("qualifier", "")])

    def test_ui_builder_then_steven_and_devops(self):
        jid = self.approved(agent="ui-builder")
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=102))
        self.run_for(10)
        self.hub.ask(jid, "stdlib json or a new dep?")
        self.launcher.add(FakeHandle(ticks=20, rc=0, pid=103))
        self.run_for(60)
        self.hub.set_flag(jid, "devops", "auth broken")
        for pid in range(104, 110):
            self.launcher.add(FakeHandle(ticks=20, rc=0, pid=pid))
        self.run_for(120)
        ui = ",".join(sorted(agents.mcp_servers("ui-builder")))
        self.assertEqual(dict(self.envs()), {"builder": ui, "steven": "", "devops": None})
        self.assertEqual(len(set(self.envs())), 3)


if __name__ == "__main__":
    unittest.main()
