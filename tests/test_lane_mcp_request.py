"""A Builder asks for a missing connection with a devops flag; Devops attaches it, the owner signs in, the same Builder
goes on with it. In-memory hub, fake launcher, fake `claude` and MCP server."""
import io
import json
import os
import re
import shutil
import unittest
from unittest import mock

from opsctl import instance, jobcli, lane_mcp, settings
from tests.fake_mcp import FakeClaude, FakeMcp
from tests.fakes import FakeHandle
from tests.test_classic_table import opened
from tests.test_flag_cleared_resume import ClearedCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def text(name):
    with open(os.path.join(ROOT, "agents", name)) as f:
        return " ".join(f.read().split())


@opened("classic")
class RequestTest(ClearedCase):
    def setUp(self):
        super().setUp()
        home = os.path.join(self.tmp.name, "home")
        os.makedirs(os.path.join(home, ".claude", "agents"))
        shutil.copy(os.path.join(ROOT, "agents", "builder.md"), os.path.join(home, ".claude", "agents", "ops-builder.md"))
        self.env = dict(instance.env_for({"HOME": home, "PATH": "/nonexistent", "OPSCTL_KEYCHAIN": "off"}, "hub"),
                        OPSCTL_STATE_DIR=self.sd)
        settings.save(self.env, lane="hub")
        self.L = self.make(env=self.env)
        for p in (mock.patch("subprocess.run", FakeClaude()), mock.patch.object(lane_mcp, "check_url", lambda u: u),
                  mock.patch("opsctl.hub.CliHub", lambda **kw: mock.Mock())):
            p.start()
            self.addCleanup(p.stop)

    def opsctl(self, jid, role, *argv):
        out = io.StringIO()
        rc = jobcli.main(list(argv), env=dict(self.env, OPSCTL_JOB_ID=jid, OPSCTL_ROLE=role), hub=self.hub, out=out)
        return rc, out.getvalue()

    def requested(self, mode):
        """The Builder has set its flag and exited; Devops runs and has attached the server."""
        server = FakeMcp(mode)
        self.addCleanup(server.close)
        jid = self.approved()
        self.devops = FakeHandle(ticks=10 ** 6, pid=901)
        self.launcher.add(FakeHandle(ticks=30, rc=0, pid=900), self.devops)
        self.run_for(10)
        reason = "connection needed: fake %s: the job reads its tasks" % server.url
        self.assertEqual(self.opsctl(jid, "builder", "flag", "set", "--kind", "devops", "--reason", reason)[0], 0)
        self.assertEqual(self.opsctl(jid, "builder", "connection", "attach", "fake", server.url)[0], 2)
        self.run_for(90)
        self.assertIn(reason, self.launcher.launched[1][0].stdin)
        rc, said = self.opsctl(jid, "devops", "connection", "attach", "fake", server.url)
        self.assertEqual(rc, 0, said)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=902))
        return jid, said

    def assert_resumed_with_it(self, jid):
        self.run_for(600)
        self.assert_resumed_once(jid)
        argv = self.builders()[1].argv
        self.assertEqual(argv[argv.index("--mcp-config") + 1], lane_mcp.config_path(self.env))
        hook, = json.loads(argv[argv.index("--settings") + 1])["hooks"]["PreToolUse"]
        self.assertIsNone(re.search(hook["matcher"], "mcp__hub-fake__ping"))
        self.assertIsNotNone(re.search(hook["matcher"], "mcp__hub-other__ping"))
        self.assertNotIn("--mcp-config", self.builders()[0].argv)

    def test_a_login_server_holds_the_builder_until_the_owner_signed_in(self):
        jid, said = self.requested("login")
        reason = re.search(r"^connection hub-fake: .+$", said, re.M).group(0)
        self.assertEqual(self.opsctl(jid, "devops", "flag", "set", "--kind", "helpmee", "--reason", reason)[0], 0)
        self.assertEqual(self.opsctl(jid, "devops", "flag", "clear", "--kind", "devops")[0], 0)
        self.devops.kill()
        self.run_for(600)
        self.assertEqual(len(self.builders()), 1)
        self.w.person_clear_flag(jid, "helpmee")  # the hub, once a report shows hub-fake connected
        self.assert_resumed_with_it(jid)

    def test_an_open_server_is_there_at_once(self):
        jid, _ = self.requested("open")
        self.assertEqual(self.opsctl(jid, "devops", "flag", "clear", "--kind", "devops")[0], 0)
        self.devops.kill()
        self.assert_resumed_with_it(jid)


class TextTest(unittest.TestCase):
    """The three texts agree on the request, the command and the reason the hub clears by itself."""

    def test_every_builder_asks_the_same_way(self):
        for name in ("builder.md", "local-builder.md", "agent-maker.md", "ui-tokens.md", "ui-components.md", "ui-layout.md", "ui-state.md", "ui-qa.md"):
            self.assertIn('--reason "connection needed: <name> <https url>: <why>"', text(name), name)

    def test_devops_checks_the_vendor_and_asks_the_owner_once(self):
        t = text("devops.md")
        for part in ("connection needed:", "vendor's own documentation", "only with `opsctl job connection attach <name> <url>`", "helpmee it prints"):
            self.assertIn(part, t)

    def test_the_console_attaches_only_in_an_owner_turn(self):
        t = text("lane-console.md")
        self.assertRegex(t, r"`attach NAME URL`[^.]*owner turn")


if __name__ == "__main__":
    unittest.main()
