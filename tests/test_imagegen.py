"""The image generator sign-in check (Figma generate_image through the claude.ai connector): `opsctl job imagegen`
raises one HELPMEE with the sign-in link when it is signed out, setup lists the owner step, and the open HELPMEE
parks neither the Builder's resume nor the watchdog."""
import argparse
import io
import os
import tempfile
import unittest
from unittest import mock

try:
    from opsctl import imagegen
except ImportError:  # red: the module does not exist yet
    imagegen = None
from opsctl.listen import common
from tests import test_jobcli

LINK = "https://claude.ai/settings/connectors"
SIGNED_IN = ("claude.ai Google Drive: https://drivemcp.googleapis.com/mcp/v1 - ✔ Connected\n"
             "claude.ai Figma: https://mcp.figma.com/mcp - ✔ Connected\n")
SIGNED_OUT = ("claude.ai Google Drive: https://drivemcp.googleapis.com/mcp/v1 - ✔ Connected\n"
              "claude.ai Figma: https://mcp.figma.com/mcp - ! Needs authentication\n")
NO_FIGMA = "plugin:kit-core:playwright: npx -y @playwright/mcp - ✔ Connected\n"


class Need(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.assertIsNotNone(imagegen, "opsctl.imagegen is missing")


class StateTest(Need):
    def test_AC_2_1_state_from_mcp_list(self):
        self.assertEqual(imagegen.state(lambda: (0, SIGNED_IN)), "signed-in")
        self.assertEqual(imagegen.state(lambda: (0, SIGNED_OUT)), "signed-out")
        self.assertEqual(imagegen.state(lambda: (0, "figma: https://mcp.figma.com/mcp (HTTP) - ✗ Failed to connect\n")),
                         "signed-out")
        self.assertEqual(imagegen.state(lambda: (0, NO_FIGMA)), "missing")
        self.assertEqual(imagegen.state(lambda: (1, "")), "unknown")
        self.assertEqual(imagegen.state(lambda: (124, "")), "unknown")


class JobTest(Need, test_jobcli.Case):
    def run_check(self, listing):
        self.building()
        with mock.patch.object(imagegen, "mcp_list", lambda env=None: (0, listing)):
            return self.run_("builder", "imagegen")

    def helpmees(self):
        return [q for q in self.w.questions
                if q["job_id"] == self.jid and str(q.get("text", "")).startswith(imagegen.HELPMEE_PREFIX)]

    def test_AC_2_2_signed_out_blocks_with_one_helpmee_with_the_link(self):
        rc, out = self.run_check(SIGNED_OUT)
        self.assertEqual(rc, 3, out)
        qs = self.helpmees()
        self.assertEqual(len(qs), 1, self.w.jobs[self.jid].get("questions"))
        self.assertEqual(qs[0].get("audience"), "owner")
        self.assertTrue(qs[0]["text"].startswith("HELPMEE (image generator sign-in)"))
        self.assertIn(LINK, qs[0]["text"])
        self.assertIn("Figma", qs[0]["text"])
        self.assertNotIn("code-made", qs[0]["text"])
        self.assertNotIn("Tier 0", out)
        self.assertIn("blocked", out)
        self.assertIn("end your turn", out)

    def again(self, listing):
        with mock.patch.object(imagegen, "mcp_list", lambda env=None: (0, listing)):
            return self.run_("builder", "imagegen")

    def test_AC_2_3_one_open_helpmee_a_fresh_one_after_an_answer(self):
        self.run_check(SIGNED_OUT)
        rc, out = self.again(SIGNED_OUT)  # the first HELPMEE still open
        self.assertEqual(rc, 3, out)
        self.assertEqual(len(self.helpmees()), 1)
        for q in self.helpmees():
            q["answer"] = "done"
        rc, out = self.again(NO_FIGMA)  # answered, Figma still not connected
        self.assertEqual(rc, 3, out)
        self.assertEqual(len(self.helpmees()), 2)

    def failing(self):
        return [q for q in self.w.questions
                if q["job_id"] == self.jid and str(q.get("text", "")).startswith("HELPMEE (image generator failing)")]

    def test_AC_2_2_unknown_state_retries_then_blocks(self):
        self.building()
        calls = []

        def probe(env=None):
            calls.append(1)
            return 1, ""
        with mock.patch.object(imagegen, "mcp_list", probe):
            rc, out = self.run_("builder", "imagegen")
        self.assertEqual(rc, 3, out)
        self.assertEqual(len(calls), 2)
        self.assertNotIn("Tier 0", out)
        qs = self.failing()
        self.assertEqual(len(qs), 1)
        self.assertEqual(qs[0].get("audience"), "owner")
        self.assertIn("rc 1", qs[0]["text"])

    def test_AC_2_2_unknown_then_signed_in_on_retry(self):
        self.building()
        replies = [(1, ""), (0, SIGNED_IN)]
        with mock.patch.object(imagegen, "mcp_list", lambda env=None: replies.pop(0)):
            rc, out = self.run_("builder", "imagegen")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.failing(), [])

    def test_AC_2_2_failed_always_blocks_with_one_helpmee(self):
        self.building()
        with mock.patch.object(imagegen, "mcp_list", lambda env=None: (0, SIGNED_IN)):
            rc, out = self.run_("builder", "imagegen", "--failed", "429 quota")
            self.assertEqual(rc, 3, out)
            rc, out = self.run_("builder", "imagegen", "--failed", "429 quota")
            self.assertEqual(rc, 3, out)
        qs = self.failing()
        self.assertEqual(len(qs), 1)
        self.assertIn("429 quota", qs[0]["text"])
        self.assertEqual(qs[0].get("audience"), "owner")
        self.assertEqual(self.helpmees(), [])

    def test_AC_2_4_signed_in_asks_nothing(self):
        n = len(self.sent())
        rc, out = self.run_check(SIGNED_IN)
        self.assertEqual(rc, 0, out)
        self.assertIn("signed-in", out)
        self.assertEqual(self.helpmees(), [])
        self.assertEqual([c for c in self.sent()[n:] if c[0] == "ask"], [])


class ListenerTest(Need):
    def job(self, *questions, flags=()):
        return {"id": "j1", "state": "building", "flags": list(flags), "questions": list(questions)}

    def test_AC_2_6_signin_helpmee_parks_nothing(self):
        from opsctl import watchdog
        helpmee = {"id": "q1", "audience": "owner", "answer": None, "text": imagegen.HELPMEE_PREFIX + ": connect Figma"}
        other = {"id": "q2", "audience": "owner", "answer": None, "text": "HELPMEE (ci): red CI"}
        self.assertEqual(common._open_questions(self.job(helpmee)), [])
        self.assertEqual([q["id"] for q in common._open_questions(self.job(helpmee, other))], ["q2"])
        self.assertEqual(watchdog._open(self.job(helpmee), "owner"), [])
        self.assertEqual(len(watchdog._open(self.job(other), "owner")), 1)
        steven = dict(helpmee, id="q3", audience="steven")  # a Builder's question with the prefix still parks it
        self.assertEqual([q["id"] for q in common._open_questions(self.job(helpmee, steven))], ["q3"])
        flag = {"kind": "question", "cleared_at": None, "reason": imagegen.HELPMEE_PREFIX + ": x"}
        self.assertIsNotNone(common._active(self.job(flags=[flag]), "question"))

    def test_AC_2_6_signin_helpmee_flag_holds_nothing(self):
        """The hub sets a helpmee flag (reason = the question text) for an owner question on a building job."""
        from opsctl import watchdog
        signin = {"kind": "helpmee", "cleared_at": None, "reason": imagegen.HELPMEE_PREFIX + ": connect Figma"}
        other = {"kind": "helpmee", "cleared_at": None, "reason": "HELPMEE (ci): red CI"}
        self.assertIsNone(common._active(self.job(flags=[signin]), "helpmee"))
        self.assertIsNotNone(common._active(self.job(flags=[signin, other]), "helpmee"))
        self.assertIsNone(watchdog._active(self.job(flags=[signin]), "helpmee"))
        self.assertIsNotNone(watchdog._active(self.job(flags=[other]), "helpmee"))


class SetupTest(Need):
    def step(self, listing):
        from opsctl.setup import Setup
        with tempfile.TemporaryDirectory() as home:
            out = io.StringIO()
            s = Setup(argparse.Namespace(dry_run=False), {"HOME": home, "USER": "work", "PATH": "/bin"}, out)
            calls = []

            def probe(argv, cwd=None, timeout=None, quiet=False):
                calls.append(list(argv))
                return 0, listing
            s.probe = probe
            s.imagegen()
            return out.getvalue(), s.todo, calls

    def test_AC_2_5_setup_lists_the_owner_step(self):
        out, todo, calls = self.step(SIGNED_OUT)
        self.assertEqual(todo, 1, out)
        self.assertIn(LINK, out)
        self.assertEqual(calls, [["claude", "mcp", "list"]])
        out, todo, _ = self.step(SIGNED_IN)
        self.assertEqual(todo, 0, out)
        self.assertIn("[imagegen] ok", out)

    def test_AC_2_5_setup_runs_the_step(self):
        from opsctl import setup
        with open(setup.__file__) as f:
            self.assertIn("self.imagegen", f.read())
