"""Resource budget: ProcLauncher starts agents in a systemd user scope under opsctl-agents.slice, with RAM/CPU caps,
and falls back to a plain launch (one warning) when systemd-run --user does not work."""
import os
import stat
import tempfile
import threading
import time
import unittest
from unittest import mock

from opsctl.claude import Command
from opsctl.proc import ProcLauncher, is_ours
from tests.fakes import FakeHandle
from tests.test_listener import Case

LIMITS = {"memory_max_bytes": 6871947673, "cpu_quota_pct": 400, "slice_memory_max_bytes": 12884901888,
          "slice_cpu_quota_pct": 600, "check_jobs": 2}

# Records its argv, then execs what follows "--" in place (as systemd-run --scope does), or fails when told to.
FAKE_RUN = """#!/bin/sh
echo "$*" >> "$FAKE_LOG"
[ -n "$FAKE_FAIL" ] && exit 1
while [ "$1" != "--" ]; do shift; done
shift
exec "$@"
"""
FAKE_CTL = """#!/bin/sh
echo "systemctl $*" >> "$FAKE_LOG"
"""
FAKE_CLAUDE = """#!/bin/sh
env > "$FAKE_ENV"
sleep 5
"""


class FakeRuns(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.tmp.name
        self.bin = os.path.join(d, "bin")
        os.makedirs(self.bin)
        for name, body in (("systemd-run", FAKE_RUN), ("systemctl", FAKE_CTL), ("claude", FAKE_CLAUDE)):
            p = os.path.join(self.bin, name)
            with open(p, "w") as f:
                f.write(body)
            os.chmod(p, stat.S_IRWXU)
        self.log, self.envfile = os.path.join(d, "calls.log"), os.path.join(d, "env.out")
        self.env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"], FAKE_LOG=self.log,
                        FAKE_ENV=self.envfile)
        self.warnings = []

    def launch(self, n=1, **kw):
        L = ProcLauncher(os.path.join(self.tmp.name, "logs"), limits=LIMITS, log=self.warnings.append, **kw)
        hs = []
        for _ in range(n):
            h = L.launch(Command(argv=[os.path.join(self.bin, "claude"), "--resume", "sess-1"], cwd=self.tmp.name,
                                 stdin=""), self.env)
            self.addCleanup(lambda h=h: (h.kill(), h.popen.wait()))
            hs.append(h)
        return hs

    def write_claude(self, body):
        p = os.path.join(self.bin, "claude")
        with open(p, "w") as f:
            f.write(body)

    def calls(self):
        with open(self.log) as f:
            return f.read().splitlines()

    def child_env(self):
        for _ in range(100):
            if os.path.exists(self.envfile) and os.path.getsize(self.envfile):
                break
            time.sleep(0.05)
        with open(self.envfile) as f:
            return dict(line.split("=", 1) for line in f.read().splitlines() if "=" in line)


class ScopeTest(FakeRuns):
    def test_argv_runs_in_a_scope_with_the_caps(self):
        h, = self.launch()
        argv = h.popen.args
        self.assertEqual(argv[:3], ["systemd-run", "--user", "--scope"])
        self.assertIn("--slice=opsctl-agents.slice", argv)
        self.assertIn("MemoryMax=6871947673", argv)
        self.assertIn("CPUQuota=400%", argv)
        self.assertEqual(argv[argv.index("--") + 1:], [os.path.join(self.bin, "claude"), "--resume", "sess-1"])
        self.assertIn("systemctl --user set-property --runtime opsctl-agents.slice MemoryMax=12884901888 CPUQuota=600%",
                      self.calls())
        self.assertEqual(self.warnings, [])

    def test_check_parallelism_env(self):
        self.launch()
        e = self.child_env()
        self.assertEqual((e.get("OPSCTL_CHECK_JOBS"), e.get("MAKEFLAGS"), e.get("CARGO_BUILD_JOBS"),
                          e.get("UV_CONCURRENT_BUILDS")), ("2", "-j2", "2", "2"))

    def test_probe_and_slice_run_once_per_launcher(self):
        self.launch(n=2)
        calls = self.calls()
        self.assertEqual(len([c for c in calls if c.startswith("systemctl")]), 1)
        self.assertEqual(len([c for c in calls if c.endswith("-- true")]), 1)

    def test_pid_stays_claude_in_the_scope(self):
        h, = self.launch()
        for _ in range(100):  # the fake execs claude in place
            if is_ours(h.pid, "sess-1"):
                break
            time.sleep(0.05)
        self.assertTrue(is_ours(h.pid, "sess-1"))

    def test_probe_fails_plain_launch_and_one_warning(self):
        self.env["FAKE_FAIL"] = "1"
        hs = self.launch(n=2)
        for h in hs:
            self.assertEqual(h.popen.args, [os.path.join(self.bin, "claude"), "--resume", "sess-1"])
        self.assertEqual(len(self.warnings), 1)
        self.assertIn("systemd-run", self.warnings[0])
        self.assertEqual(self.child_env().get("OPSCTL_CHECK_JOBS"), "2")

    def test_scope_off_in_settings_is_a_plain_launch(self):
        h, = self.launch(scope=False)
        self.assertEqual(h.popen.args[0], os.path.join(self.bin, "claude"))
        self.assertFalse(os.path.exists(self.log))
        self.assertEqual(self.child_env().get("OPSCTL_CHECK_JOBS"), "2")

    def test_no_limits_is_todays_launch(self):
        h = ProcLauncher(os.path.join(self.tmp.name, "logs")).launch(
            Command(argv=[os.path.join(self.bin, "claude")], cwd=self.tmp.name, stdin=""), self.env)
        self.addCleanup(lambda: (h.kill(), h.popen.wait()))
        self.assertEqual(h.popen.args, [os.path.join(self.bin, "claude")])
        self.assertNotIn("OPSCTL_CHECK_JOBS", self.child_env())


class KillTest(FakeRuns):
    def test_kill_escalates_to_sigkill_without_blocking(self):
        ready = os.path.join(self.tmp.name, "ready")
        self.write_claude("#!/bin/sh\ntrap '' TERM\ntouch '%s'\nsleep 30\n" % ready)
        h, = self.launch(scope=False)
        end = time.monotonic() + 30
        while not os.path.exists(ready):
            self.assertLess(time.monotonic(), end, "no SIGTERM trap yet: the shell would die of SIGTERM")
            time.sleep(0.05)
        h.kill(grace=5)
        self.assertTrue(h.reaper.is_alive(), "kill() blocked until the SIGKILL")
        self.assertEqual(h.popen.wait(timeout=30), -9)

    def test_second_kill_starts_no_second_timer_and_sigterm_exit_gets_no_sigkill(self):
        self.write_claude("#!/bin/sh\nsleep 5\n")
        h, = self.launch(scope=False)
        time.sleep(0.3)
        made, real = [], threading.Timer

        def timer(*a, **kw):
            made.append(real(*a, **kw))
            return made[-1]
        with mock.patch("opsctl.proc.threading.Timer", timer):
            h.kill(grace=0.3)
            h.kill(grace=0.3)
        self.assertEqual(h.popen.wait(timeout=5), -15)
        time.sleep(0.5)
        self.assertEqual(len(made), 1)


class MemoryNoteTest(FakeRuns):
    """ProcHandle.memory_note(): only for a SIGKILL that opsctl did not send, to an agent that ran under a memory cap."""

    def ended(self, body, **kw):
        self.write_claude("#!/bin/sh\n%s\n" % body)
        h, = self.launch(**kw)
        h.popen.wait(timeout=30)
        return h

    def test_a_sigkill_under_the_cap_names_the_size_and_the_setting(self):
        for body in ("kill -9 $$", "exit 137"):
            with self.subTest(body):
                note = self.ended(body).memory_note()
                for part in ("likely", "6.4 GB", "agent_memory_max_pct"):
                    self.assertIn(part, note)

    def test_other_ends_and_no_cap_have_no_note(self):
        for body in ("exit 0", "exit 1", "kill -15 $$"):
            with self.subTest(body):
                self.assertIsNone(self.ended(body).memory_note())
        self.assertIsNone(self.ended("kill -9 $$", scope=False).memory_note())

    def test_a_kill_by_opsctl_has_no_note(self):
        ready = os.path.join(self.tmp.name, "ready")
        self.write_claude("#!/bin/sh\ntrap '' TERM\ntouch '%s'\nwhile :; do sleep 0.1; done\n" % ready)
        h, = self.launch()
        end = time.monotonic() + 30
        while not os.path.exists(ready):
            self.assertLess(time.monotonic(), end, "the fake claude did not start")
            time.sleep(0.05)
        h.kill(grace=0.2)
        self.assertEqual(h.popen.wait(timeout=30), -9)
        self.assertIsNone(h.memory_note())


class KilledHandle(FakeHandle):
    def memory_note(self):
        return "likely over its memory limit" if self.rc == -9 else None


class MemoryNoteOnTheJobTest(Case):
    def run_builder(self, mode, rc, ticks=3):
        """(the job's progress texts, the listener's log, the slot) after a Builder ended with rc."""
        self.tearDown()
        self.setUp()
        lines = []
        pid = self.w.create_project("personal", "Big", ["me/app"], doc="d", doc_version=1)
        self.w.projects[pid]["mode"] = mode
        self.launcher.add(KilledHandle(rc=rc, ticks=ticks))
        jid = self.approved(project_id=pid, project_role="section", section_key="a")
        self.L = self.make(log=lines.append)
        self.run_for(20)
        return [p["text"] for p in self.w.progress if p["job_id"] == jid], lines, self.L.slots[jid]

    def test_the_note_is_on_the_job_and_in_the_log_and_the_slot_is_dead_as_before(self):
        texts, lines, slot = self.run_builder("managed", -9)
        self.assertEqual(len([t for t in texts if "memory limit" in t]), 1, texts)
        self.assertTrue([ln for ln in lines if "memory limit" in ln], lines)
        self.assertEqual(slot["state"], "dead")

    def test_a_builder_adopted_after_a_listener_restart_ends_as_before_without_a_note(self):
        """The new listener knows its pid only, not how it ended."""
        self.run_builder("managed", 0, ticks=10 ** 6)
        (jid, slot), = self.L.slots.items()
        self.alive[slot["pid"]] = True
        self.L = self.make()
        self.run_for(20)
        self.assertEqual(self.L.slots[jid]["state"], "running")
        self.alive[slot["pid"]] = False
        self.run_for(20)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.assertFalse([p for p in self.w.progress if "memory limit" in p["text"]])

    def test_a_normal_failure_and_a_classic_job_have_no_note(self):
        for mode, rc in (("managed", 1), ("classic", -9)):
            with self.subTest(mode=mode, rc=rc):
                texts, lines, slot = self.run_builder(mode, rc)
                self.assertFalse([t for t in texts + lines if "memory limit" in t])
                self.assertEqual(slot["state"], "dead")


del Case

if __name__ == "__main__":
    unittest.main()
