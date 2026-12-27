"""The kit plugins' MCP gate (mcp-gate.sh): a server this session leaves out must answer as an empty MCP server.
One that just exits is cached by Claude Code as failed, and later sessions that need it skip it."""
import json
import os
import shutil
import subprocess
import threading
import unittest

from tests.fakes import tmpdir

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGINS = ("kit-core", "kit-code", "kit-design")

MESSAGES = (
    "not json",
    "[1]",
    "[" * 200000,
    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    {"jsonrpc": "2.0", "id": 2, "method": "ping"},
    {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
    {"jsonrpc": "2.0", "id": 4, "method": "resources/list"},
)


def scripts(plugin):
    return os.path.join(ROOT, "plugins", plugin, "scripts")


class McpGateTest(unittest.TestCase):
    def setUp(self):
        folder = tmpdir()
        self.addCleanup(folder.cleanup)
        self.tmp = folder.name
        self.marker = os.path.join(self.tmp, "ran")
        self.stub = os.path.join(self.tmp, "stub")
        with open(self.stub, "w") as fh:
            fh.write('#!/bin/sh\nprintf "%%s\\n" "$@" > "%s"\n' % self.marker)
        os.chmod(self.stub, 0o755)

    def start(self, gate, allowed):
        env = {k: v for k, v in os.environ.items() if k != "OPS_MCP_SERVERS"}
        if allowed is not None:
            env["OPS_MCP_SERVERS"] = allowed
        p = subprocess.Popen(["sh", gate, "semgrep", self.stub, "a b", "c"], env=env, text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p

    def check_empty_server(self, gate, allowed):
        p = self.start(gate, allowed)
        with self.assertRaises(subprocess.TimeoutExpired, msg="the gate exited"):
            p.wait(timeout=0.3)
        watchdog = threading.Timer(10, p.kill)
        watchdog.start()
        self.addCleanup(watchdog.cancel)
        for m in MESSAGES:
            p.stdin.write((m if isinstance(m, str) else json.dumps(m)) + "\n")
        p.stdin.flush()
        got = [json.loads(p.stdout.readline()) for _ in range(4)]
        self.assertEqual([r["id"] for r in got], [1, 2, 3, 4])
        self.assertEqual(got[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(got[0]["result"]["capabilities"], {})
        self.assertIn("name", got[0]["result"]["serverInfo"])
        self.assertEqual(got[1]["result"], {})
        self.assertEqual(got[2]["result"], {"tools": []})
        self.assertEqual(got[3]["error"]["code"], -32601)
        self.assertIsNone(p.poll())
        p.stdin.close()
        self.assertEqual(p.stdout.read(), "")
        self.assertEqual(p.wait(timeout=10), 0)
        self.assertFalse(os.path.exists(self.marker), "the left-out server started")

    def test_a_left_out_server_is_an_empty_server(self):
        for plugin in PLUGINS:
            for allowed in ("", "context7,semgrep-extra"):
                with self.subTest(plugin=plugin, allowed=allowed):
                    self.check_empty_server(os.path.join(scripts(plugin), "mcp-gate.sh"), allowed)

    def test_the_plugin_path_may_hold_spaces(self):
        folder = os.path.join(self.tmp, "my plugins")
        shutil.copytree(scripts("kit-code"), folder)
        self.check_empty_server(os.path.join(folder, "mcp-gate.sh"), "")

    def test_an_allowed_server_runs_with_its_arguments(self):
        for plugin in PLUGINS:
            for allowed in (None, "context7,semgrep"):
                with self.subTest(plugin=plugin, allowed=allowed):
                    p = self.start(os.path.join(scripts(plugin), "mcp-gate.sh"), allowed)
                    p.stdin.close()
                    self.assertEqual(p.wait(timeout=10), 0)
                    with open(self.marker) as fh:
                        self.assertEqual(fh.read(), "a b\nc\n")
                    os.remove(self.marker)

    def test_each_plugin_ships_the_same_scripts(self):
        for name in ("mcp-gate.sh", "mcp-empty.py"):
            copies = []
            for plugin in PLUGINS:
                with open(os.path.join(scripts(plugin), name)) as fh:
                    copies.append(fh.read())
            self.assertEqual(len(set(copies)), 1, name)


if __name__ == "__main__":
    unittest.main()
