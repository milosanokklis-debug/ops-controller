import io
import json
import os
import stat
import unittest

from opsctl import run as runmod
from opsctl.cli import run_job_file
from tests.fakes import FakeHandle, FakeLauncher, MemHub, Recorder, append, make_kit, tmpdir, write_record

PR = "https://github.com/me/app/pull/1"
SID1 = "123e4567-e89b-12d3-a456-426614174001"
SID2 = "123e4567-e89b-12d3-a456-426614174002"
SID3 = "123e4567-e89b-12d3-a456-426614174003"
JOB = {"id": "j1", "repo": "me/app", "path": "", "title": "Smoke", "prompt": "-do the thing; echo $HOME"}


def sids(*ids):
    it = iter(ids)
    return lambda: next(it)


class RunCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.kit, self.runs = make_kit(self.tmp.name)
        self.project = os.path.join(self.kit, "projects", "app")
        self.hub = MemHub()
        self.sh = Recorder()
        self.killpg = Recorder()
        self.alive = set()

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, launcher, job=JOB, grace=120):
        return runmod.Run(dict(job), kit_root=self.kit, runs_dir=self.runs, launcher=launcher, hub=self.hub,
                          env={"PATH": "/bin", "ANTHROPIC_API_KEY": "k"}, sh=self.sh, killpg=self.killpg,
                          pid_alive=lambda pid: pid in self.alive, grace=grace, new_sid=sids(SID1, SID2, SID3))

    def ticks(self, r, start, n, step=1):
        t = start
        for _ in range(n):
            r.tick(t)
            t += step
            if r.outcome:
                break
        return t


class StartTest(RunCase):
    def test_AC_4_1_controller_starts_once_with_prompt_as_base_query(self):
        la = FakeLauncher(FakeHandle("work\nOPSCTL DONE " + PR, SID1))
        r = self.make(la)
        r.start(0)
        self.ticks(r, 1, 5)
        self.assertEqual(len(la.launched), 1)
        cmd, env = la.launched[0]
        self.assertEqual(cmd.stdin, JOB["prompt"])
        self.assertEqual(cmd.cwd, self.kit)
        self.assertIn("--session-id", cmd.argv)
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        self.assertEqual(r.outcome, ("done", PR, r.outcome[2]))
        self.assertIn(("report", "j1", "controller started", "running"), self.hub.calls)

    def test_AC_4_1_unknown_repo_fails_without_launch(self):
        la = FakeLauncher()
        r = self.make(la, job=dict(JOB, repo="me/nowhere"))
        r.start(0)
        self.assertEqual(r.outcome[0], "failed")
        self.assertIn("me/nowhere", r.outcome[2])
        self.assertEqual(la.launched, [])


class AskTest(RunCase):
    def test_AC_4_2_ask_then_answer_resumes_latest_session(self):
        la = FakeLauncher(FakeHandle("hm\nOPSCTL ASK Which sentence?", SID2))
        r = self.make(la)
        r.start(0)
        self.ticks(r, 1, 3)
        self.assertEqual(self.hub.calls[-1], ("ask", "j1", "Which sentence?"))
        self.assertTrue(r.waiting_answer)
        self.assertTrue(r.alive(10))
        la.add(FakeHandle("OPSCTL DONE " + PR, SID2))
        r.feed_answers([{"id": "q1", "text": "Which sentence?", "answer": "Hello queue."}])
        r.feed_answers([{"id": "q1", "text": "Which sentence?", "answer": "Hello queue."}])  # fed once only
        self.ticks(r, 10, 5)
        self.assertEqual(len(la.launched), 2)
        cmd, _ = la.launched[1]
        self.assertEqual(cmd.argv[:4], ["claude", "-p", "--resume", SID2])
        self.assertIn("Hello queue.", cmd.stdin)
        self.assertEqual(r.outcome[0], "done")
        self.assertIn("q1", r.state()["fed_answers"])

    def test_AC_4_2_job_file_answers_from_stdin_and_never_runs_hub_cli(self):
        bindir = os.path.join(self.tmp.name, "bin")
        os.makedirs(bindir)
        marker = os.path.join(self.tmp.name, "hub-cli-ran")
        fake = os.path.join(bindir, "ops-hub")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\ntouch %s\n" % marker)
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
        job_path = os.path.join(self.tmp.name, "job.json")
        with open(job_path, "w") as f:
            json.dump(JOB, f)
        la = FakeLauncher(FakeHandle("OPSCTL ASK Which sentence?", SID1), FakeHandle("OPSCTL DONE " + PR, SID1))
        out = io.StringIO()
        state_dir = os.path.join(self.tmp.name, "state")
        rc = run_job_file(job_path, kit_root=self.kit, state_dir=state_dir, launcher=la,
                          stdin=io.StringIO("Hello queue.\n"), out=out, sleep=lambda s: None,
                          env={"PATH": bindir + os.pathsep + os.environ.get("PATH", "")})
        self.assertEqual(rc, 0, out.getvalue())
        self.assertIn("Which sentence?", out.getvalue())
        self.assertIn("Hello queue.", la.launched[1][0].stdin)
        with open(os.path.join(state_dir, "results", "j1.json")) as f:
            res = json.load(f)
        self.assertEqual((res["result"], res["pr_url"]), ("done", PR))
        self.assertIn(PR, out.getvalue())
        self.assertFalse(os.path.exists(marker), "the hub CLI ran in --job-file mode")

    def test_AC_4_2_job_file_without_answer_fails(self):
        job_path = os.path.join(self.tmp.name, "job.json")
        with open(job_path, "w") as f:
            json.dump(JOB, f)
        la = FakeLauncher(FakeHandle("OPSCTL ASK Which sentence?", SID1))
        state_dir = os.path.join(self.tmp.name, "state")
        rc = run_job_file(job_path, kit_root=self.kit, state_dir=state_dir, launcher=la, stdin=io.StringIO(""),
                          out=io.StringIO(), sleep=lambda s: None, env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(rc, 1)
        with open(os.path.join(state_dir, "results", "j1.json")) as f:
            res = json.load(f)
        self.assertEqual(res["result"], "failed")
        self.assertIn("Which sentence?", res["note"])


class JobFileEndToEndTest(RunCase):
    """python3 -m opsctl run --job-file with a fake claude and a fake ops-hub on PATH: the real code path."""

    def test_AC_4_1_job_file_cli_end_to_end_without_hub(self):
        import subprocess
        import sys
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        bindir = os.path.join(self.tmp.name, "bin")
        os.makedirs(bindir)
        marker = os.path.join(self.tmp.name, "hub-cli-ran")
        seen = os.path.join(self.tmp.name, "claude-stdin")
        with open(os.path.join(bindir, "ops-hub"), "w") as f:
            f.write("#!/bin/sh\ntouch %s\nexit 1\n" % marker)
        with open(os.path.join(bindir, "claude"), "w") as f:
            f.write("#!%s\nimport json, sys, os\nopen(%r, 'w').write(sys.stdin.read())\n"
                    "assert 'ANTHROPIC_API_KEY' not in os.environ\n"
                    "print(json.dumps({'result': 'all merged\\nOPSCTL DONE %s', 'session_id': %r}))\n"
                    % (sys.executable, seen, PR, SID1))
        for n in ("ops-hub", "claude"):
            os.chmod(os.path.join(bindir, n), 0o755)
        job_path = os.path.join(self.tmp.name, "job.json")
        with open(job_path, "w") as f:
            json.dump(JOB, f)
        state_dir = os.path.join(self.tmp.name, "state")
        env = dict(os.environ, PATH=bindir + os.pathsep + "/usr/bin:/bin", OPSCTL_KIT=self.kit,
                   OPSCTL_STATE_DIR=state_dir, ANTHROPIC_API_KEY="must-not-reach-claude", OPSCTL_KEYCHAIN="off")
        p = subprocess.run([sys.executable, "-m", "opsctl", "run", "--job-file", job_path], cwd=root, env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn(PR, p.stdout)
        with open(seen) as f:
            self.assertEqual(f.read(), JOB["prompt"])
        with open(os.path.join(state_dir, "results", "j1.json")) as f:
            res = json.load(f)
        self.assertEqual((res["result"], res["pr_url"]), ("done", PR))
        self.assertFalse(os.path.exists(marker), "the hub CLI ran in --job-file mode")


class EventsTest(RunCase):
    def test_AC_4_3_part_question_and_state_resume_controller_once(self):
        la = FakeLauncher(FakeHandle("spawned a part", SID1))
        r = self.make(la)
        r.start(0)
        self.ticks(r, 1, 2)
        name = r.controller_name
        write_record(self.runs, "p1", controller=name, state="asking", autostart_session_id=SID3,
                     autostart_worktree=self.project, autostart_claude_pid="777", tier="sonnet")
        write_record(self.runs, "x", controller="someone-else", state="blocked")
        append(self.runs, "p1.questions.md", "- 2026-11-25T00:00:00Z sup p1 Q 1 Which file? => README")
        la.add(FakeHandle("answered p1", SID1))
        self.ticks(r, 3, 3)
        self.assertEqual(len(la.launched), 2)
        cmd, _ = la.launched[1]
        self.assertEqual(cmd.argv[:4], ["claude", "-p", "--resume", SID1])
        self.assertIn("sup p1 Q 1 Which file?", cmd.stdin)
        self.assertNotIn("someone-else", cmd.stdin)
        self.ticks(r, 6, 3)
        self.assertEqual(len(la.launched), 2, "the same lines resumed the controller twice")
        # a state change reaches the controller too
        write_record(self.runs, "p1", controller=name, state="blocked", blocker="CI: verify failing",
                     autostart_session_id=SID3, autostart_worktree=self.project, tier="sonnet")
        la.add(FakeHandle("ok", SID1))
        self.ticks(r, 9, 3)
        self.assertEqual(len(la.launched), 3)
        self.assertIn("p1", la.launched[2][0].stdin)
        self.assertIn("blocked", la.launched[2][0].stdin)

    def test_AC_4_3_inbox_answer_resumes_dead_builder_once(self):
        la = FakeLauncher(FakeHandle("spawned", SID1))
        r = self.make(la)
        r.start(0)
        self.ticks(r, 1, 2)
        write_record(self.runs, "p1", controller=r.controller_name, state="asking", autostart_session_id=SID3,
                     autostart_worktree=self.project, autostart_claude_pid="777", tier="sonnet")
        self.alive.add(777)
        self.ticks(r, 3, 2)
        launched_before = len(la.launched)
        append(self.runs, "p1.inbox.md", "- 2026-11-25T00:00:01Z ctl p1 A 1 README")
        self.alive.discard(777)  # the builder's claude -p ended after asking
        la.add(FakeHandle("builder carried on", SID3, ticks=50))
        self.ticks(r, 5, 3)
        builder = [c for c, _ in la.launched[launched_before:] if c.cwd == self.project]
        self.assertEqual(len(builder), 1)
        self.assertEqual(builder[0].argv[:4], ["claude", "-p", "--resume", SID3])
        self.assertIn("ctl p1 A 1 README", builder[0].stdin)
        a = builder[0].argv
        self.assertEqual(a[a.index("--model") + 1], "sonnet")
        self.assertTrue(r.alive(8))

    def test_AC_4_3_inbox_while_builder_alive_is_not_resent(self):
        la = FakeLauncher(FakeHandle("spawned", SID1))
        r = self.make(la)
        r.start(0)
        self.ticks(r, 1, 2)
        write_record(self.runs, "p1", controller=r.controller_name, state="executing", autostart_session_id=SID3,
                     autostart_worktree=self.project, autostart_claude_pid="777", tier="opus")
        self.alive.add(777)
        append(self.runs, "p1.inbox.md", "- 2026-11-25T00:00:01Z ctl p1 A 1 README")
        self.ticks(r, 3, 2)  # alive builder reads its inbox itself
        self.alive.discard(777)
        self.ticks(r, 5, 2)
        self.assertFalse([c for c, _ in la.launched if c.cwd == self.project])


class FailTest(RunCase):
    def test_AC_4_4_failed_marker(self):
        la = FakeLauncher(FakeHandle("nope\nOPSCTL FAILED repo has no tests", SID1))
        r = self.make(la)
        r.start(0)
        self.ticks(r, 1, 3)
        self.assertEqual(r.outcome, ("failed", None, "repo has no tests"))

    def test_AC_4_4_done_without_valid_pr_fails(self):
        la = FakeLauncher(FakeHandle("OPSCTL DONE not-a-url", SID1))
        r = self.make(la)
        r.start(0)
        self.ticks(r, 1, 3)
        self.assertEqual(r.outcome[0], "failed")

    def test_AC_4_4_done_uses_part_pr_when_marker_has_none_valid(self):
        la = FakeLauncher(FakeHandle("spawned", SID1))
        r = self.make(la)
        r.start(0)
        self.ticks(r, 1, 2)
        write_record(self.runs, "p1", controller=r.controller_name, state="done", pr=PR, worktree=self.project)
        la.add(FakeHandle("landed\nOPSCTL DONE see the part PR", SID1))
        self.ticks(r, 3, 4)
        self.assertEqual(r.outcome[:2], ("done", PR))

    def test_AC_4_4_done_with_pr_of_another_repo_fails(self):
        la = FakeLauncher(FakeHandle("OPSCTL DONE https://github.com/evil/other/pull/9", SID1))
        r = self.make(la)
        r.start(0)
        self.ticks(r, 1, 3)
        self.assertEqual(r.outcome[0], "failed")

    def test_AC_4_4_stall_watchdog_once_then_failed(self):
        la = FakeLauncher(FakeHandle("waiting", SID1), FakeHandle("still nothing", SID1))
        r = self.make(la, grace=10)
        r.start(0)
        t = self.ticks(r, 1, 30)
        self.assertEqual(len(la.launched), 2, "watchdog resume should run exactly once")
        self.assertIn("watchdog", la.launched[1][0].stdin)
        self.assertEqual(r.outcome[0], "failed")
        self.assertIn("stalled", r.outcome[2])
        self.assertLess(t, 40)


class EndReviewTest(RunCase):
    def test_AC_4_5_unrelated_process_with_a_recorded_pid_is_never_killed_or_alive(self):
        import subprocess as sp
        import sys
        sleeper = sp.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
        try:
            la = FakeLauncher(FakeHandle("spawned", SID1))
            r = runmod.Run(dict(JOB), kit_root=self.kit, runs_dir=self.runs, launcher=la, hub=self.hub, env={},
                           sh=self.sh, grace=10, new_sid=sids(SID1, SID2))  # real pid checks
            r.start(0)
            self.ticks(r, 1, 2)
            write_record(self.runs, "p1", controller=r.controller_name, state="executing",
                         autostart_claude_pid=str(sleeper.pid), autostart_worktree=self.project)
            self.assertFalse(r.alive(5), "a non-claude process counted as the builder")
            r.stop("test")
            self.assertIsNone(sleeper.poll(), "stop killed an unrelated process")
        finally:
            sleeper.kill()
            sleeper.wait()

    def test_AC_4_3_done_part_pid_does_not_keep_run_alive(self):
        la = FakeLauncher(FakeHandle("spawned", SID1))
        r = self.make(la)
        r.start(0)
        self.ticks(r, 1, 2)
        write_record(self.runs, "p1", controller=r.controller_name, state="done", pr=PR,
                     autostart_claude_pid="778", autostart_worktree=self.project)
        self.alive.add(778)
        self.assertFalse(r.alive(5))

    def test_AC_4_1_each_run_of_a_job_gets_its_own_controller_name(self):
        a = self.make(FakeLauncher(FakeHandle("x", SID1, ticks=5)))
        a.start(0)
        b = runmod.Run(dict(JOB), kit_root=self.kit, runs_dir=self.runs, launcher=FakeLauncher(FakeHandle("x", SID2)),
                       hub=self.hub, env={}, sh=self.sh, killpg=self.killpg, pid_alive=lambda p: False,
                       new_sid=sids(SID2))
        b.start(0)
        self.assertNotEqual(a.controller_name, b.controller_name)
        self.assertTrue(a.controller_name.startswith("opsctl-j1"))

    def test_AC_8_5_queued_question_keeps_waiting_for_the_answer(self):
        class Queued(type(self.hub)):
            def ask(self, job_id, text):
                super().ask(job_id, text)
                return None
        self.hub = Queued()
        la = FakeLauncher(FakeHandle("OPSCTL ASK Which sentence?", SID1), FakeHandle("ok", SID1, ticks=50))
        r = self.make(la)
        r.start(0)
        self.ticks(r, 1, 4)
        self.assertTrue(r.waiting_answer)
        self.assertEqual(len(la.launched), 1)
        r.feed_answers([{"id": "q1", "text": "Which sentence?", "answer": "Hello."}])
        self.ticks(r, 5, 8)
        self.assertEqual(len(la.launched), 2)
        self.assertIn("Hello.", la.launched[1][0].stdin)

    def test_AC_4_2_refused_question_goes_back_to_the_controller(self):
        class Refusing(type(self.hub)):
            def ask(self, job_id, text):
                super().ask(job_id, text)
                return False
        self.hub = Refusing()
        la = FakeLauncher(FakeHandle("OPSCTL ASK Which sentence?", SID1), FakeHandle("ok", SID1, ticks=50))
        r = self.make(la)
        r.start(0)
        self.ticks(r, 1, 4)
        self.assertFalse(r.waiting_answer)
        self.assertEqual(len(la.launched), 2)
        self.assertIn("refused", la.launched[1][0].stdin)

    def test_AC_4_2_answer_matches_after_whitespace_changes(self):
        la = FakeLauncher(FakeHandle("OPSCTL ASK Which  sentence?", SID1))
        r = self.make(la)
        r.start(0)
        self.ticks(r, 1, 3)
        la.add(FakeHandle("ok", SID1, ticks=50))
        r.feed_answers([{"id": "q1", "text": " Which sentence? ", "answer": "This one."}])
        self.ticks(r, 5, 3)
        self.assertEqual(len(la.launched), 2)


class QueuedTest(RunCase):
    def test_AC_4_6_queued_or_offered_part_keeps_run_alive(self):
        la = FakeLauncher(FakeHandle("spawned, queued", SID1))
        r = self.make(la, grace=10)
        r.start(0)
        self.ticks(r, 1, 2)
        write_record(self.runs, "p1", controller=r.controller_name, state="queued")
        self.ticks(r, 3, 100)
        self.assertIsNone(r.outcome)
        self.assertEqual(len(la.launched), 1, "no watchdog while a part waits for a builder slot")
        self.assertTrue(r.alive(200))
        write_record(self.runs, "p1", controller=r.controller_name, state="offered")
        self.ticks(r, 103, 50)
        self.assertIsNone(r.outcome)


class KilledTest(RunCase):
    def test_AC_4_5_sigterm_exit_143_counts_as_killed(self):
        la = FakeLauncher(FakeHandle("", None, rc=143))
        r = self.make(la)
        r.start(0)
        self.ticks(r, 1, 3)
        self.assertEqual(r.outcome[0], "dead")

    def test_AC_4_5_bad_slug_records_are_ignored(self):
        la = FakeLauncher(FakeHandle("spawned", SID1))
        r = self.make(la)
        r.start(0)
        self.ticks(r, 1, 2)
        write_record(self.runs, "-x", controller=r.controller_name, state="executing")
        r.stop("test")
        self.assertEqual(self.sh.calls, [])

    def test_AC_4_5_controller_killed_stops_the_run(self):
        la = FakeLauncher(FakeHandle("spawned", SID1))
        r = self.make(la)
        r.start(0)
        self.ticks(r, 1, 2)
        write_record(self.runs, "p1", controller=r.controller_name, state="executing", autostart_session_id=SID3,
                     autostart_worktree=self.project, autostart_claude_pid="777")
        write_record(self.runs, "p2", controller=r.controller_name, state="done", pr=PR, worktree=self.project)
        self.alive.add(777)
        la.add(FakeHandle("", None, rc=-9, ticks=1))
        append(self.runs, "p1.questions.md", "- 2026-11-25T00:00:00Z sup p1 Q 1 x? => y")
        self.ticks(r, 3, 6)
        self.assertEqual(r.outcome[0], "dead")
        self.assertIn("signal", r.outcome[2])
        kit_sh = os.path.join(self.kit, "agent-kit.sh")
        self.assertIn([kit_sh, "stop", self.project, "p1"], [list(c[0]) for c in self.sh.calls])
        self.assertNotIn([kit_sh, "stop", self.project, "p2"], [list(c[0]) for c in self.sh.calls])
        self.assertIn((777,), [c[:1] for c in self.killpg.calls])
        n = len(la.launched)
        append(self.runs, "p1.questions.md", "- 2026-11-25T00:00:09Z sup p1 Q 2 more? => y")
        r.tick(20)
        self.assertEqual(len(la.launched), n, "a dead run must not resume anything")


class IsOursTest(unittest.TestCase):
    """_is_ours matches the slug or session id as a whole word of a claude command line."""

    def check(self, cmdline, needle):
        from unittest import mock
        with mock.patch.object(runmod, "_cmdline", return_value=cmdline), mock.patch.object(runmod.os, "kill"):
            return runmod._is_ours(99999, needle)

    def test_AC_4_5_kit_autostart_builder_matches_its_slug(self):
        cl = "claude -p --model opus /kit-core:build p1 --session-id 123e4567-e89b-12d3-a456-426614174000 "
        self.assertTrue(self.check(cl, "p1"))
        self.assertTrue(self.check(cl, "123e4567-e89b-12d3-a456-426614174000"))

    def test_AC_4_5_opsctl_resume_matches_its_session_id(self):
        sid = "123e4567-e89b-12d3-a456-426614174001"
        self.assertTrue(self.check("node /usr/lib/claude/cli.js -p --resume %s " % sid, sid))

    def test_AC_4_5_prefix_or_non_claude_does_not_match(self):
        self.assertFalse(self.check("claude -p /kit-core:build p10 ", "p1"))
        self.assertFalse(self.check("python3 worker.py p1", "p1"))
        self.assertFalse(self.check("claude -p /kit-core:build p1 ", ""))


if __name__ == "__main__":
    unittest.main()
