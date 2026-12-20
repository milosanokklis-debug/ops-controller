"""Listener wiring: the console loop runs in its own thread, about once a second, separate from the job poll."""
import os
import threading
import unittest

from tests.fakes import tmpdir
from opsctl import usage
from tests.test_console import SIDS, Case as ConsoleCase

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


class TestUsagePause(ConsoleCase):
    """Job 202e8ebc step 8: a console turn that stops on the Claude usage limit pauses and continues its session."""

    def statuses(self):
        return [m["body"]["text"] for _, m in self.hub.appended if m["kind"] == "status"]

    def test_S8_owner_turn_on_the_limit_pauses_then_resumes_the_same_session(self):
        p = self.start_owner_turn("Fix the build")
        sid = SIDS[0]
        reset = self.now + 600
        p.write({"type": "system", "subtype": "init", "session_id": sid},
                {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": reset,
                                                                 "rateLimitType": "five_hour"}})
        p.result(sid, error=True, text="You've hit your limit · resets 3pm")
        p.exit(1)
        self.run_for(5)
        about = usage.utc(reset + 120)
        self.assertIn("Paused for the Claude usage limit; continues about %s." % about, self.statuses())
        self.assertEqual(self.hub.finished, [])
        self.hub.owner("Anything new?")
        self.run_for(reset + 119 - self.now)
        self.assertEqual(len(self.launcher.procs), 1)
        self.run_for(2)
        self.assertEqual(len(self.launcher.procs), 2)
        argv = self.argv()
        self.assertEqual(argv[argv.index("--resume") + 1], sid)
        for rule in ("Bash(git push*)", "Bash(gh pr create*)", "Bash(gh pr merge*)", "Bash(git stash*)", "Bash(git clean*)",
                     "Bash(git reset --hard*)", "Bash(git checkout -- *)", "Bash(git restore*)", "Bash(git switch*)",
                     "Bash(git commit*)", "Bash(git -C * push*)", "Bash(git -c * push*)", "Bash(git -C * commit*)",
                     "Bash(git -c * reset --hard*)", "Bash(git -C * checkout -- *)"):
            self.assertIn(rule, argv[argv.index("--disallowedTools"):])
        self.assertIn("The Claude usage limit reset; continue the owner's last request.",
                      self.launcher.launched[-1][0].stdin)
        self.assertIn("Resumed after the Claude usage limit.", self.statuses())
        self.proc().result(sid)
        self.proc().exit(0)
        self.run_for(5)
        self.assertEqual(self.hub.finished[0][1:3], ("done", sid))

    def test_S8_a_stop_ends_a_paused_turn_without_a_resume(self):
        p = self.start_owner_turn()
        p.write({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": self.now + 600}})
        p.result(SIDS[0], error=True, text="You've hit your limit · resets 3pm")
        p.exit(1)
        self.run_for(5)
        self.hub.stop()
        self.run_for(900)
        self.assertEqual(self.hub.finished[0][1], "stopped")
        self.assertEqual(len(self.launcher.procs), 1)
        self.assertEqual(self.kills, [])

    def test_S8_a_reset_past_the_turn_life_ends_the_turn_and_says_so(self):
        p = self.start_owner_turn()
        p.write({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected",
                                                                 "resetsAt": self.now + 6 * 3600}})
        p.result(SIDS[0], error=True, text="You've hit your limit · resets 3pm")
        p.exit(1)
        self.run_for(5)
        self.assertEqual(len(self.launcher.procs), 1)
        self.assertEqual(self.hub.finished[0][1], "error")
        self.assertIn("usage limit", self.hub.finished[0][3])
        self.assertFalse([t for t in self.statuses() if t.startswith("Paused")])

    def test_S8_a_stop_in_a_renew_reply_ends_a_paused_turn(self):
        p = self.start_owner_turn()
        p.write({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": self.now + 3600}})
        p.result(SIDS[0], error=True, text="You've hit your limit · resets 3pm")
        p.exit(1)
        self.run_for(5)
        self.hub.stop_in = "renew"
        self.run_for(700)
        self.assertEqual(self.hub.finished[0][1], "stopped")
        self.assertEqual(len(self.launcher.procs), 1)
        self.assertEqual(self.kills, [])

    def test_S8_an_ordinary_error_still_finishes_the_turn(self):
        p = self.start_owner_turn()
        p.result(SIDS[0], error=True, text="API Error: 500")
        p.exit(1)
        self.run_for(5)
        self.assertEqual(self.hub.finished[0][1], "error")


if __name__ == "__main__":
    unittest.main()
