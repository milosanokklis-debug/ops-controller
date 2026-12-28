"""An MCP server attached to one lane: listed for that lane only, never a key in an output, an argv or a report."""
import io
import json
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from opsctl import agents, connections, console_cli, instance, jobcli, settings, state

try:
    from opsctl import lane_mcp
except ImportError:  # red: the module does not exist yet
    lane_mcp = None
from tests.fake_mcp import KEY, FakeClaude, FakeMcp

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FakeHub:
    def __init__(self):
        self.reports, self.posts = [], []

    def report_connections(self, items, command_id=None, source=None):
        self.reports.append(items)

    def progress(self, jid, text, **kw):
        self.posts.append(text)


class LaneCase(unittest.TestCase):
    """Lanes hub and personal on one HOME, a fake `claude` and fake MCP servers on localhost."""

    def setUp(self):
        self.assertIsNotNone(lane_mcp, "opsctl.lane_mcp is missing")
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        base = {"HOME": d.name, "PATH": "/nonexistent", "OPSCTL_KEYCHAIN": "off"}
        self.envs = {"hub": instance.env_for(base, "hub"),
                     "personal": dict(base, OPSCTL_STATE_DIR=os.path.join(d.name, ".local/state/opsctl"))}
        for lane, env in self.envs.items():
            os.makedirs(env["OPSCTL_STATE_DIR"])
            settings.save(env, lane=lane)
            state.save(env["OPSCTL_STATE_DIR"], {"listener": {"aux": {"j1:devops": {}}}})
        self.claude, self.hub = FakeClaude(), FakeHub()
        for p in (mock.patch("subprocess.run", self.claude), mock.patch("opsctl.hub.CliHub", lambda **kw: self.hub)):
            p.start()
            self.addCleanup(p.stop)

    def server(self, mode):
        s = FakeMcp(mode)
        self.addCleanup(s.close)
        return s

    def job(self, lane, *argv, role="devops", local=True):
        """`opsctl job connection ...`; local: the fake server's address passes the URL check."""
        out, env = io.StringIO(), dict(self.envs[lane], OPSCTL_JOB_ID="j1", OPSCTL_ROLE=role)
        with mock.patch.object(lane_mcp, "check_url", lambda u: u) if local else mock.patch.object(lane_mcp, "TIMEOUT", 1):
            rc = jobcli.main(["connection", *argv], env=env, hub=self.hub, out=out)
        return rc, out.getvalue()

    def rows(self, lane):
        """What `opsctl connections` lists for a lane, by name."""
        out = io.StringIO()
        connections.main(["--json"], env=self.envs[lane], out=out, err=io.StringIO(), run=self.claude)
        return {i["name"]: i for i in json.loads(out.getvalue())}


class AttachTest(LaneCase):
    def test_a_server_attached_to_one_lane_needs_a_login_there_and_is_absent_from_the_other(self):
        s = self.server("login")
        rc, out = self.job("hub", "attach", "fake", s.url)
        self.assertEqual(rc, 0, out)
        self.assertIn("connection hub-fake: ", out)
        row = self.rows("hub")["hub-fake"]
        self.assertEqual((row["kind"], row["state"], row["last_error"], row["detail"]),
                         ("mcp_server", "expired", "needs authentication", "lane login: 127.0.0.1"))
        self.assertNotIn("account", row)
        self.assertNotIn("hub-fake", self.rows("personal"))
        self.assertIn("hub-fake", [i["name"] for i in self.hub.reports[-1]])
        self.claude.logins.add(("hub-fake", s.url))
        self.assertEqual(self.rows("hub")["hub-fake"]["state"], "connected")

        self.assertEqual(self.job("personal", "attach", "fake", s.url)[0], 0)
        self.assertEqual(self.rows("personal")["personal-fake"]["state"], "expired")
        self.assertNotIn("personal-fake", self.rows("hub"))

    def test_shared_and_lane_servers_come_in_one_list(self):
        self.claude.shared["wide"] = "https://wide.example/open"
        self.claude.local[None] = {"mine": "https://mine.example/open"}  # added in the folder the report runs in
        self.job("hub", "attach", "fake", self.server("login").url)
        self.assertLessEqual({"wide", "mine", "hub-fake"}, set(self.rows("hub")))
        self.assertNotIn("detail", self.rows("hub")["wide"])

    def test_the_profile_is_a_private_file_in_the_mcp_config_format(self):
        s = self.server("open")
        self.assertEqual(self.job("hub", "attach", "fake", s.url)[0], 0)
        path = lane_mcp.config_path(self.envs["hub"])
        self.assertTrue(path.startswith(os.path.dirname(self.envs["hub"]["OPSCTL_SETTINGS"]) + "/"), path)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(path)).st_mode), 0o700)
        with open(path) as f:
            self.assertEqual(json.load(f)["mcpServers"], {"hub-fake": {"type": "http", "url": s.url}})
        self.assertEqual(self.rows("hub")["hub-fake"]["detail"], "lane login: 127.0.0.1", "it asks for a login only later")
        self.claude.logins.add(("hub-fake", s.url))
        self.assertEqual(self.rows("hub")["hub-fake"]["detail"], "lane open: 127.0.0.1")

    def test_the_same_again_changes_nothing_and_another_url_is_refused(self):
        s = self.server("login")
        self.job("hub", "attach", "fake", s.url)
        with open(lane_mcp.config_path(self.envs["hub"])) as f:
            before = f.read()
        self.assertEqual(self.job("hub", "attach", "fake", s.url)[0], 0)
        self.assertEqual(sum(c[2] == "add" for c in self.claude.calls), 1)
        rc, out = self.job("hub", "attach", "fake", s.url + "/two")
        self.assertEqual(rc, 2)
        self.assertIn("another address", out)
        with open(lane_mcp.config_path(self.envs["hub"])) as f:
            self.assertEqual(f.read(), before)

    def test_a_failed_registration_leaves_no_server_and_the_next_try_works(self):
        s = self.server("login")
        self.claude.fail = "add"
        self.assertEqual(self.job("hub", "attach", "fake", s.url)[0], 2)
        self.assertEqual(lane_mcp.servers(self.envs["hub"]), {})
        self.claude.fail = None
        self.claude.local[lane_mcp.folder(self.envs["hub"])] = {"hub-fake": s.url}  # a run that died half way
        self.assertEqual(self.job("hub", "attach", "fake", s.url)[0], 0)

    def test_remove_logs_out_and_drops_it(self):
        s = self.server("login")
        self.job("hub", "attach", "fake", s.url)
        self.claude.logins.add(("hub-fake", s.url))
        self.assertEqual(self.job("hub", "remove", "fake")[0], 0)
        self.assertEqual(self.claude.logins, set())
        self.assertNotIn("hub-fake", self.rows("hub"))
        self.assertNotIn("hub-fake", [i["name"] for i in self.hub.reports[-1]])
        self.assertEqual(self.job("hub", "remove", "fake")[0], 2)

    def test_list_names_this_lanes_servers_with_their_state(self):
        self.job("hub", "attach", "fake", self.server("login").url)
        rc, out = self.job("hub", "list")
        self.assertEqual(rc, 0)
        self.assertRegex(out, r"hub-fake\s+expired")
        self.assertNotIn("hub-fake", self.job("personal", "list")[1])

    def test_a_failing_claude_keeps_the_row_as_unknown(self):
        self.job("hub", "attach", "fake", self.server("login").url)
        self.claude.fail = "list"
        self.assertEqual(self.rows("hub")["hub-fake"]["state"], "unknown")
        self.job("hub", "attach", "fake", self.claude.local[lane_mcp.folder(self.envs["hub"])]["hub-fake"])
        self.assertEqual([i["name"] for i in self.hub.reports[-1]].count("hub-fake"), 1)


class RefusedTest(LaneCase):
    def test_addresses_that_are_not_a_public_https_server(self):
        for url in ("http://mcp.vendor.example/mcp", "https://localhost/mcp", "https://127.0.0.1/mcp", "https://10.1.2.3/mcp",
                    "https://192.168.1.4/mcp", "https://169.254.169.254/latest", "https://[::1]/mcp", "https://[fe80::1]/mcp",
                    "https://[::ffff:10.0.0.1]/mcp", "https://[fec0::1]/x", "https://[64:ff9b::7f00:1]/x", "https://[::7f00:1]/x",
                    "https://[abc]/x", "https://me:pw@93.184.216.34/mcp", "https://me@93.184.216.34/mcp",
                    "https://93.184.216.34/mcp?key=1", "https://93.184.216.34/mcp#x", "https://93.184.216.34/${HOME}",
                    "https://93.184.216.34/a b", "https://93.184.216.34/a\nb", "npx some-server", "stdio", "https:///mcp", "https://93.184.216.34:x/",
                    "file:///etc/passwd", ""):
            rc, out = self.job("hub", "attach", "fake", url, local=False)
            self.assertEqual(rc, 2, url)
            self.assertNotIn("pw@", out)
        self.assertEqual(lane_mcp.servers(self.envs["hub"]), {})
        self.assertEqual([c for c in self.claude.calls if c[2] == "add"], [])

    def test_a_name_that_resolves_to_a_private_address(self):
        for ip in ("10.0.0.5", "127.0.0.1", "::1"):
            with mock.patch("socket.getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("93.184.216.34", 443)), (0, 0, 0, "", (ip, 443))]):
                with self.assertRaises(jobcli.Refused):
                    lane_mcp.check_url("https://inside.example/mcp")
        with mock.patch("socket.getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("93.184.216.34", 443))]):
            self.assertEqual(lane_mcp.check_url("https://mcp.vendor.example/mcp"), "https://mcp.vendor.example/mcp")

    def test_names_that_opsctl_or_the_report_cannot_use(self):
        s = self.server("open")
        for name in ("Fake", "-fake", "fa_ke", "a" * 32, "a" * 29, "../x", ""):
            self.assertEqual(self.job("hub", "attach", "--", name, s.url)[0], 2, name)

    def test_a_server_that_does_not_answer_as_mcp(self):
        for mode, why in (("broken", "500"), ("moved", "redirect")):
            rc, out = self.job("hub", "attach", "fake", self.server(mode).url)
            self.assertEqual(rc, 2)
            self.assertIn(why, out)

    def test_only_devops_and_only_while_it_runs(self):
        s = self.server("open")
        for role in ("builder", "qualifier", "steven", "qa-kevin", "auditor"):
            for args in (("attach", "fake", s.url), ("remove", "fake"), ("list",)):
                self.assertEqual(self.job("hub", *args, role=role)[0], 2, role)
        state.save(self.envs["hub"]["OPSCTL_STATE_DIR"], {"listener": {"aux": {}}})
        self.assertEqual(self.job("hub", "attach", "fake", s.url)[0], 2)

    def test_a_device_without_a_lane(self):
        settings.save(self.envs["hub"], lane=None)
        self.assertEqual(self.job("hub", "attach", "fake", self.server("open").url)[0], 2)


class ConsoleTest(LaneCase):
    def console(self, *argv, **over):
        out = io.StringIO()
        env = {k: v for k, v in {**self.envs["hub"], "OPS_CONSOLE_TOKEN": "t", "OPS_CONSOLE_LANE": "hub",
                                "OPS_CONSOLE_TURN": "owner", **over}.items() if v}
        with mock.patch.object(lane_mcp, "check_url", lambda u: u):
            return console_cli.main(["connections", *argv], env=env, out=out, hub=lambda e: self.fail("no hub call")), out.getvalue()

    def test_an_owner_turn_attaches_and_removes(self):
        s = self.server("login")
        rc, out = self.console("attach", "fake", s.url)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.rows("hub")["hub-fake"]["state"], "expired")
        self.assertEqual(self.console("remove", "fake")[0], 0)
        self.assertNotIn("hub-fake", self.rows("hub"))

    def test_no_other_turn_may(self):
        s = self.server("login")
        for over in ({"OPS_CONSOLE_TURN": "event"}, {"OPS_CONSOLE_TURN": ""}, {"OPS_CONSOLE_TOKEN": ""}, {"OPS_CONSOLE_PROJECT": "p1"},
                     {"OPS_CONSOLE_LANE": "personal"}):
            self.assertEqual(self.console("attach", "fake", s.url, **over)[0], 2, over)
        self.assertEqual(lane_mcp.servers(self.envs["hub"]), {})


class KeyTest(LaneCase):
    def key(self, name, value, tty=True):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("getpass.getpass", lambda *a, **k: value), mock.patch("sys.stdin", mock.Mock(isatty=lambda: tty)):
            rc = connections.main(["key", name], env=self.envs["hub"], out=out, err=err, run=self.claude, hub=self.hub)
        return rc, out.getvalue() + err.getvalue()

    def test_a_key_is_typed_on_the_pc_and_is_in_no_output_argv_or_report(self):
        s = self.server("key")
        rc, said = self.job("hub", "attach", "fake", s.url)
        self.assertEqual(rc, 0, said)
        self.assertIn("connection hub-fake: ", said)
        self.assertIn("Connections page", said)
        self.assertNotIn("opsctl connections key", said)
        self.assertNotRegex(said, r"[`$\"]")  # Devops pastes it into --reason "...", where a shell would run it
        row = self.rows("hub")["hub-fake"]
        self.assertEqual((row["state"], row["detail"]), ("expired", "lane key: 127.0.0.1"))
        rc, more = self.key("hub-fake", "wrong-key-77aa")
        self.assertEqual(rc, 1)
        self.assertEqual(self.rows("hub")["hub-fake"]["state"], "expired")
        rc, most = self.key("hub-fake", KEY)
        self.assertEqual(rc, 0, most)
        self.assertEqual(self.rows("hub")["hub-fake"]["state"], "connected")
        self.assertEqual(self.hub.reports[-1][-1]["name"], "hub-fake")
        seen = said + more + most + json.dumps(self.hub.reports) + json.dumps(self.claude.calls) + self.job("hub", "list")[1]
        for k in (KEY, "wrong-key-77aa"):
            self.assertNotIn(k, seen)

    def test_a_key_needs_a_terminal_a_key_server_and_plain_text(self):
        self.job("hub", "attach", "fake", self.server("key").url)
        self.job("hub", "attach", "free", self.server("open").url)
        self.assertEqual(self.key("hub-fake", KEY, tty=False)[0], 2)
        for name, value in (("hub-free", KEY), ("hub-none", KEY), ("hub-fake", ""), ("hub-fake", "a${HOME}"), ("hub-fake", "a\r\nX: y")):
            self.assertEqual(self.key(name, value)[0], 2, (name, value))


class DenyTest(LaneCase):
    def test_no_role_of_any_lane_reads_a_profile(self):
        self.job("hub", "attach", "fake", self.server("open").url)
        home = os.path.join(self.envs["hub"]["HOME"], ".claude", "agents")
        os.makedirs(home)
        shutil.copy(os.path.join(ROOT, "agents", "builder.md"), os.path.join(home, "ops-builder.md"))
        rule = "Read(/%s/**)" % lane_mcp.folder(self.envs["hub"])
        sid = "0b2f6f0e-1111-4222-8333-444455556666"
        for lane in ("hub", "personal"):
            for role in ("builder", "qualifier", "steven", "devops", "qa-kevin", "taskmaster"):
                argv = agents.command(role, {"id": "j1", "agent": "ops-builder", "tier": "opus"}, "/w", session_id=sid, env=self.envs[lane]).argv
                self.assertIn(rule, argv, (lane, role))
            self.assertIn(rule, agents.secret_deny(self.envs[lane]))


if __name__ == "__main__":
    unittest.main()
