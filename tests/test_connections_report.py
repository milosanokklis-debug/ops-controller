"""Hub v3.66: the listener starts `opsctl connections --report` as a detached child, at most hourly or on a
claimed connections command, one at a time; the hub CLI posts the report."""
import io
import json
import os
import unittest

from tests.fakes import FakeHandle, FakeLauncher, tmpdir
from tests.memhub3 import World
from tests.test_listener import SIDS, StubUsage, T0, FakeSystemctl

from opsctl import listener
from opsctl.hub import CliHub, HubError


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.sd = os.path.join(self.tmp.name, "state")
        self.w = World(now=T0)
        self.hub = self.w.device("d1", "personal")
        self.launcher = FakeLauncher()
        self.logs = []
        sids = iter(SIDS)
        self.L = listener.Listener(
            hub=self.hub, launcher=self.launcher, state_dir=self.sd, lane="personal", env={"PATH": "/bin"},
            prepare=lambda job, role: (self.tmp.name, {}), usage=StubUsage(), new_sid=lambda: next(sids),
            pid_alive=lambda pid, sid: False, log=self.logs.append, disk_free=lambda: 50.0,
            session_exists=lambda cwd, sid: True, systemctl=FakeSystemctl(), connections=True)

    def tearDown(self):
        self.tmp.cleanup()

    def run_for(self, secs):
        t0 = int(self.w.now)
        for t in range(t0, t0 + secs):
            self.w.tick(t)
            self.L.tick(t)
        self.w.tick(t0 + secs)

    def reports(self):
        return [c.argv for c, _ in self.launcher.launched if "connections" in c.argv]


class ListenerTest(Case):
    def test_a_claimed_command_starts_one_report_child_and_none_while_it_runs(self):
        c = self.w.create_commands(["d1"], kind="connections")[0]
        child = FakeHandle(ticks=10 ** 6, pid=501)
        self.launcher.add(child)
        self.run_for(90)
        self.assertEqual(len(self.reports()), 1)
        argv = self.reports()[0]
        self.assertEqual(argv[argv.index("connections"):], ["connections", "--report", "--command", c["id"]])
        self.w.commands[0]["state"] = "done"
        c2 = self.w.create_commands(["d1"], kind="connections")[0]
        self.run_for(180)
        self.assertEqual(len(self.reports()), 1)  # the first child still runs
        child.ticks = 0
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=502))
        self.run_for(120)
        self.assertEqual(len(self.reports()), 2)
        self.assertEqual(self.reports()[1][-2:], ["--command", c2["id"]])

    def test_a_claude_login_command_starts_its_child_once_and_the_reports_go_on(self):
        c = self.w.create_commands(["d1"], kind="claude_login")[0]
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=501), FakeHandle(rc=0))
        self.run_for(180)
        argvs = [x.argv for x, _ in self.launcher.launched if "claude-login" in x.argv]
        self.assertEqual([a[a.index("claude-login"):] for a in argvs], [["claude-login", "--command", c["id"]]])
        self.assertEqual(len(self.reports()), 1)

    def test_an_mcp_login_command_starts_the_same_child_for_its_server(self):
        c = self.w.create_commands(["d1"], kind="mcp_login")[0]
        self.w.commands[0]["connection"] = "personal-fake"
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=501), FakeHandle(rc=0))
        self.run_for(180)
        argvs = [x.argv for x, _ in self.launcher.launched if "claude-login" in x.argv]
        self.assertEqual([a[a.index("claude-login"):] for a in argvs],
                         [["claude-login", "--command", c["id"], "--server", "personal-fake"]])

    def test_hourly_without_a_command(self):
        self.launcher.add(FakeHandle(rc=0), FakeHandle(rc=0))
        self.run_for(30 * 60)
        self.assertEqual(len(self.reports()), 1)
        self.assertNotIn("--command", self.reports()[0])
        self.run_for(31 * 60)
        self.assertEqual(len(self.reports()), 2)

    def test_an_old_hub_is_logged_once_and_asked_hourly(self):
        self.launcher.add(FakeHandle(rc=3), FakeHandle(rc=3))
        self.run_for(2 * 3600 - 60)
        self.assertEqual(len(self.reports()), 2)
        self.assertEqual(sum("no /connections route" in m for m in self.logs), 1)

    def test_the_d1_quota_waits_until_midnight_utc(self):
        self.launcher.add(FakeHandle(rc=4))
        self.run_for(3 * 3600)
        self.assertEqual(len(self.reports()), 1)


    def test_a_command_claimed_in_the_quota_wait_runs_after_it(self):
        self.launcher.add(FakeHandle(rc=4), FakeHandle(rc=0))
        self.run_for(90)
        c = self.w.create_commands(["d1"], kind="connections")[0]
        self.run_for(30 * 60)
        self.assertEqual(len(self.reports()), 1)
        self.run_for(86400 - int(self.w.now) % 86400 + 90)
        self.assertEqual(len(self.reports()), 2)
        self.assertEqual(self.reports()[1][-2:], ["--command", c["id"]])

class PersonalAgentsTest(unittest.TestCase):
    """--report also refreshes the ops-pc personal agents' rows when ops-pc is on PATH (best effort)."""

    def setUp(self):
        self.tmp = tmpdir()
        exe = os.path.join(self.tmp.name, "ops-pc")
        with open(exe, "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(exe, 0o755)

    def tearDown(self):
        self.tmp.cleanup()

    def main(self, path, pc_rc=0):
        from opsctl import connections
        calls = []

        class Hub:
            def report_connections(self, items, command_id=None):
                calls.append("hub")

        def run(argv, **kw):
            calls.append(list(argv))
            if argv[0] == "ops-pc":
                if pc_rc is None:
                    raise OSError("boom")
                return type("P", (), {"returncode": pc_rc, "stdout": "", "stderr": "hub down"})()
            return type("P", (), {"returncode": 1, "stdout": "", "stderr": "no claude"})()

        rc = connections.main(["--report"], github={}, env={"PATH": path}, now=0, run=run, out=io.StringIO(), err=io.StringIO(), hub=Hub())
        return rc, calls

    def test_it_starts_ops_pc_connections_report_once_after_its_own_report(self):
        rc, calls = self.main(self.tmp.name)
        self.assertEqual(rc, 0)
        pc = [c for c in calls if c != "hub" and c[0] == "ops-pc"]
        self.assertEqual(pc, [["ops-pc", "connections", "--report"]])
        self.assertLess(calls.index("hub"), calls.index(pc[0]))

    def test_an_ops_pc_failure_keeps_the_exit_code(self):
        self.assertEqual(self.main(self.tmp.name, pc_rc=1)[0], 0)
        self.assertEqual(self.main(self.tmp.name, pc_rc=None)[0], 0)

    def test_without_ops_pc_on_path_nothing_extra_runs(self):
        rc, calls = self.main("/nonexistent")
        self.assertEqual(rc, 0)
        self.assertFalse([c for c in calls if c != "hub" and c[0] == "ops-pc"])


class RememberedTest(unittest.TestCase):
    def test_a_failing_mcp_list_posts_the_last_good_connectors_as_unknown(self):
        from opsctl import connections
        tmp = tmpdir()
        self.addCleanup(tmp.cleanup)
        posts = []

        class Hub:
            def report_connections(self, items, command_id=None):
                posts.append(items)

        def run_with(mcp):
            def run(argv, **kw):
                if argv[:3] == ["claude", "mcp", "list"]:
                    return type("P", (), {"returncode": 0 if mcp else 1, "stdout": mcp or "", "stderr": "boom"})()
                return type("P", (), {"returncode": 1, "stdout": "", "stderr": "no"})()
            return run

        good = "claude.ai Gmail: https://gmail.mcp.example/mcp - \u2714 Connected\n"
        env = {"PATH": "/nonexistent", "OPSCTL_STATE_DIR": tmp.name}
        for mcp in (good, None):
            self.assertEqual(connections.main(["--report"], github={}, env=env, now=0, run=run_with(mcp),
                                              out=io.StringIO(), err=io.StringIO(), hub=Hub()), 0)
        gmail = [i for i in posts[1] if i["name"] == "claude.ai Gmail"]
        self.assertEqual([i["state"] for i in gmail], ["unknown"])
        with open(os.path.join(tmp.name, "connections-mcp.json")) as f:
            self.assertNotIn("http", f.read())


class HubTest(unittest.TestCase):
    def test_report_posts_the_items_and_command_id(self):
        seen = []

        class H(CliHub):
            def call(self, method, path, body=None):
                seen.append((method, path, body))
                return 200, {"ok": True}

        h = H(cli="ops-hub", env={})
        items = [{"name": "github:me", "kind": "github", "state": "connected", "checked_at": "2026-12-16T10:00:00Z"}]
        h.report_connections(items, "c1")
        h.report_connections([])
        h.report_connections([], source="ops-pc")
        self.assertEqual(seen, [("POST", "/connections", {"connections": items, "command_id": "c1"}),
                                ("POST", "/connections", {"connections": []}),
                                ("POST", "/connections", {"connections": [], "source": "ops-pc"})])

    def test_a_refusal_raises_with_its_status(self):
        class H(CliHub):
            def call(self, method, path, body=None):
                return 404, {"error": "not_found"}

        with self.assertRaises(HubError) as e:
            H(cli="ops-hub", env={}).report_connections([])
        self.assertEqual(e.exception.status, 404)


if __name__ == "__main__":
    unittest.main()
