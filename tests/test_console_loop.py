"""Listener wiring: the console loop runs in its own thread, about once a second, separate from the job poll."""
import os
import threading
import unittest

from tests.fakes import tmpdir

try:
    from opsctl import console
    from opsctl.console_hub import ConsoleHub
    from opsctl.proc import ProcLauncher
except ImportError:  # red
    console = None


class Ticker:
    def __init__(self, fail_at=()):
        self.ticks, self.fail_at = [], set(fail_at)

    def tick(self, now):
        self.ticks.append(now)
        if len(self.ticks) in self.fail_at:
            raise RuntimeError("boom")


class TestRunLoop(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(getattr(console, "run_loop", None), "opsctl.console.run_loop is missing")

    def test_AC_4_1_ticks_once_a_second_survives_errors_and_stops(self):
        stop = threading.Event()
        t = Ticker(fail_at=(2, 3))
        clock = iter(range(100, 10000))
        logs, sleeps = [], []

        def sleep(s):
            sleeps.append(s)
            if len(t.ticks) >= 6:
                stop.set()

        console.run_loop(t, stop, clock=lambda: next(clock), sleep=sleep, log=logs.append)
        self.assertEqual(len(t.ticks), 6)
        self.assertEqual(len([m for m in logs if "boom" in m]), 2)
        self.assertTrue(all(s == 1 for s in sleeps), sleeps)

    def test_AC_4_1_a_set_stop_runs_nothing(self):
        stop = threading.Event()
        stop.set()
        t = Ticker()
        console.run_loop(t, stop, clock=lambda: 1, sleep=lambda s: None, log=lambda m: None)
        self.assertEqual(t.ticks, [])


class TestBuild(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(getattr(console, "build", None), "opsctl.console.build is missing")
        self.tmp = tmpdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_AC_4_2_build_gives_its_own_hub_lane_home_and_child_env(self):
        home = os.path.join(self.tmp.name, "home")
        env = {"PATH": "/bin", "HOME": home, "OPS_HUB_CLI": "/x/ops-hub"}
        child = dict(env, CLAUDE_CODE_OAUTH_TOKEN="oauth")
        C = console.build(env, "work", os.path.join(self.tmp.name, "state"), child, near=lambda: True,
                          log=lambda m: None)
        self.assertIsInstance(C, console.Console)
        self.assertIsInstance(C.hub, ConsoleHub)
        self.assertIsNone(C.hub.plain.outbox)
        self.assertEqual(C.hub.cli, "/x/ops-hub")
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", C.hub.env or {})  # the hub CLI never sees the Claude token
        self.assertEqual((C.lane, C.home), ("work", home))
        self.assertEqual(C.env["CLAUDE_CODE_OAUTH_TOKEN"], "oauth")
        self.assertIsInstance(C.launcher, ProcLauncher)
        self.assertTrue(C.near())

    def test_AC_4_2_start_runs_the_loop_in_a_daemon_thread(self):
        stop = threading.Event()
        t = Ticker()
        th = console.start(t, stop, log=lambda m: None)
        try:
            self.assertTrue(th.daemon)
            for _ in range(200):
                if t.ticks:
                    break
                threading.Event().wait(0.01)
            self.assertTrue(t.ticks)
        finally:
            stop.set()
            th.join(5)
        self.assertFalse(th.is_alive())


if __name__ == "__main__":
    unittest.main()
