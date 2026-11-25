"""Regression tests added after the end review. They pin fixes that landed after each step's red commit, so they
live outside the steps' Tests files."""
import unittest
from unittest import mock

from opsctl import run as runmod
from tests.fakes import FakeHandle, FakeLauncher
from tests.test_run import SID1, RunCase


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

    def test_AC_4_5_dead_or_foreign_pid_does_not_match(self):
        cl = "claude -p /kit-core:build p1 "
        self.assertFalse(self.check(cl, "p1", kill=ProcessLookupError()))
        self.assertFalse(self.check(cl, "p1", kill=PermissionError()))


if __name__ == "__main__":
    unittest.main()
