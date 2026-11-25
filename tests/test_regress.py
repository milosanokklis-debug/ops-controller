"""Regression tests added after the end review. They pin fixes that landed after each step's red commit, so they
live outside the steps' Tests files."""
import contextlib
import io
import os
import subprocess
import sys
import unittest
from unittest import mock

from opsctl import kit
from opsctl import run as runmod
from tests.fakes import FakeHandle, FakeHubCli, FakeLauncher, make_kit, tmpdir
from tests.test_daemon import JOB as DJOB
from tests.test_daemon import SIDS, DaemonCase
from tests.test_run import SID1, RunCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class QueuedAskTest(RunCase):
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


class IsOursTest(unittest.TestCase):
    """_is_ours: a live claude process whose command line has the slug or session id as a whole word."""
    PID = 99999

    def check(self, cmdline, needle, kill=None):
        with mock.patch.object(runmod, "_cmdline", return_value=cmdline), \
                mock.patch.object(runmod.os, "kill", side_effect=kill), \
                mock.patch.object(runmod.os, "getpgrp", return_value=1), \
                mock.patch.object(runmod.os, "getpid", return_value=1):
            return runmod._is_ours(self.PID, needle)

    def test_AC_4_5_kit_autostart_builder_matches_its_slug(self):
        cl = "claude -p --model opus /kit-core:build p1 --session-id 123e4567-e89b-12d3-a456-426614174000 "
        self.assertTrue(self.check(cl, "p1"))
        self.assertTrue(self.check(cl, "123e4567-e89b-12d3-a456-426614174000"))

    def test_AC_4_5_opsctl_resume_matches_its_session_id(self):
        self.assertTrue(self.check("node /usr/lib/claude/cli.js -p --resume %s " % SID1, SID1))

    def test_AC_4_5_prefix_or_non_claude_does_not_match(self):
        self.assertFalse(self.check("claude -p /kit-core:build p10 ", "p1"))
        self.assertFalse(self.check("python3 worker.py p1", "p1"))

    def test_AC_8_7_resumed_builder_without_its_sid_is_spared(self):
        self.assertFalse(self.check("claude -p --resume 123e4567-e89b-12d3-a456-426614174099 ", SID1))

    def test_AC_8_7_out_of_range_pid_is_never_ours(self):
        with mock.patch.object(runmod.os, "kill", side_effect=OverflowError()):
            self.assertFalse(runmod._is_ours(10 ** 10, SID1))
            self.assertFalse(runmod._is_ours(True, SID1))

    def test_AC_4_5_dead_or_foreign_pid_does_not_match(self):
        cl = "claude -p /kit-core:build p1 "
        self.assertFalse(self.check(cl, "p1", kill=ProcessLookupError()))
        self.assertFalse(self.check(cl, "p1", kill=PermissionError()))



class TokenTimeoutTest(unittest.TestCase):
    def test_AC_11_2_hang_is_cut_with_a_timeout_and_a_notice_without_the_token(self):
        seen = {}

        def hang(argv, **kw):
            seen.update(kw)
            raise subprocess.TimeoutExpired(argv, kw.get("timeout"))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            env = kit.with_oauth_token({"PATH": "/bin", "CLAUDE_CODE_OAUTH_TOKEN": ""}, run=hang)
        self.assertIn("timeout", seen)
        self.assertLessEqual(seen["timeout"], 5)
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("keychain", lines[0])
        self.assertFalse(env.get("CLAUDE_CODE_OAUTH_TOKEN"))


class DryRunBusyTest(unittest.TestCase):
    def test_AC_7_1_claimed_and_questions_jobs_also_block_their_repo_path(self):
        with tmpdir() as t:
            kit_dir, _ = make_kit(t)
            fake = FakeHubCli(t)
            fake.respond("GET", "/jobs", [200, [
                {"id": "c1", "repo": "me/app", "path": "a", "state": "claimed", "title": "claimed one"},
                {"id": "q1", "repo": "me/app", "path": "b", "state": "questions", "title": "asking one"},
                {"id": "r1", "repo": "me/app", "path": "a", "state": "ready", "title": "behind claimed"},
                {"id": "r2", "repo": "me/app", "path": "b", "state": "ready", "title": "behind questions"},
                {"id": "r3", "repo": "me/app", "path": "c", "state": "ready", "title": "free one"},
            ]])
            env = dict(fake.env, OPSCTL_KIT=kit_dir, OPSCTL_STATE_DIR=os.path.join(t, "st"))
            p = subprocess.run([sys.executable, "-m", "opsctl", "run", "--dry-run"], cwd=ROOT, env=env,
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("free one", p.stdout)
            self.assertNotIn("behind", p.stdout)



class InheritedTokenTest(unittest.TestCase):
    def test_AC_11_2_hub_cli_never_sees_an_inherited_token(self):
        with tmpdir() as t:
            kit_dir, _ = make_kit(t)
            seen = os.path.join(t, "seen")
            cli = os.path.join(t, "ops-hub")
            with open(cli, "w") as f:
                f.write("#!/bin/sh\nenv | grep -c '^CLAUDE_CODE_OAUTH_TOKEN=' >> %s\n"
                        "echo '200 OK' >&2\necho '[]'\n" % seen)
            os.chmod(cli, 0o755)
            env = dict(os.environ, OPS_HUB_CLI=cli, OPSCTL_KIT=kit_dir, OPSCTL_STATE_DIR=os.path.join(t, "st"),
                       CLAUDE_CODE_OAUTH_TOKEN="inherited-secret", OPSCTL_KEYCHAIN="off")
            p = subprocess.run([sys.executable, "-m", "opsctl", "run", "--dry-run"], cwd=ROOT, env=env,
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("nothing to claim", p.stdout)
            self.assertNotIn("inherited-secret", p.stdout + p.stderr)
            with open(seen) as f:
                counts = [l.strip() for l in f if l.strip()]
            self.assertTrue(counts, "the hub CLI never ran: " + p.stdout + p.stderr)
            self.assertEqual(set(counts), {"0"})



class JobGoneTest(DaemonCase):
    def test_AC_8_3_job_gone_404_stops_parts_and_kills_groups(self):
        from opsctl.hub import HubError
        from tests.fakes import write_record
        self.hub.jobs.append(dict(DJOB))
        self.la.add(FakeHandle("working", SIDS[0], ticks=10000))
        d = self.daemon()
        self.run_for(d, 0, 5)
        write_record(self.runs, "p1", controller=d.run.controller_name, state="executing",
                     autostart_claude_pid="557", autostart_worktree=self.project)
        self.alive.add(557)

        def gone(job_id):
            self.hub.calls.append(("renew", job_id))
            raise HubError("not found", 404, {"error": "not found"})
        self.hub.renew = gone
        self.run_for(d, 6, 61)
        self.assertIsNone(d.run)
        stop = [os.path.join(self.kit, "agent-kit.sh"), "stop", self.project, "p1"]
        self.assertIn(stop, [list(c[0]) for c in self.sh.calls])
        self.assertIn(557, [c[0] for c in self.killpg.calls])
        self.assertEqual(self.hub.names("complete"), [])



class UnrelatedPrTest(RunCase):
    def test_AC_4_1_done_with_a_pr_of_another_repo_is_not_taken(self):
        la = FakeLauncher(FakeHandle("OPSCTL DONE https://github.com/someone/else/pull/9", SID1))
        r = self.make(la)
        r.start(0)
        self.ticks(r, 1, 5)
        self.assertEqual(r.outcome[0], "failed")
        self.assertIsNone(r.outcome[1])


if __name__ == "__main__":
    unittest.main()
