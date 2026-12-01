"""The lane-console agent: its definition and its install by the existing setup path."""
import argparse
import io
import os
import re
import unittest

from tests.fakes import tmpdir

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGENT = os.path.join(ROOT, "agents", "lane-console.md")


def read():
    with open(AGENT) as f:
        return f.read()


class TestInstall(unittest.TestCase):
    def test_AC_6_1_setup_installs_lane_console(self):
        self.assertTrue(os.path.exists(AGENT), "agents/lane-console.md is missing")
        from opsctl.setup import Setup
        with tmpdir() as home:
            s = Setup(argparse.Namespace(dry_run=False), {"HOME": home, "USER": "work", "PATH": "/bin"},
                      io.StringIO(), here=ROOT)
            s.agents()
            dest = os.path.join(home, ".claude", "agents", "lane-console.md")
            self.assertTrue(os.path.exists(dest))
            with open(dest) as f:
                self.assertEqual(f.read(), read())


class TestDefinition(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.exists(AGENT), "agents/lane-console.md is missing")
        self.text = read()
        m = re.match(r"^---\n(.*?)\n---\n", self.text, re.S)
        self.assertIsNotNone(m, "frontmatter")
        self.front = dict(l.split(": ", 1) for l in m.group(1).splitlines() if ": " in l)
        self.body = self.text[m.end():]

    def test_AC_6_1_frontmatter_names_the_agent_the_runner_starts(self):
        from opsctl import console
        self.assertEqual(self.front.get("name"), console.AGENT)
        self.assertTrue(self.front.get("description"))
        self.assertNotIn("tools", self.front)  # every tool: it may fix anything the lane user owns

    def test_AC_6_2_names_what_the_console_must_know(self):
        for needle in ("opsctl console", "journalctl --user -u opsctl-listen", "OPS_CONSOLE_LANE", "sudo",
                       "other lane", "opsctl console job", "systemctl --user", "qualifier", "ops-builder",
                       "bigbosssteven", "devops", "helpmee", "awaiting_approval", "~/.config/opsctl/settings.json",
                       "~/code/.wt", "data"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.body)

    def test_short_lived_session_history_on_request_and_dispatcher_rule(self):
        for needle in ("opsctl console history", "Explore", "kit-code:runner", "5 idle minutes", "summary"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.body)
        b = self.body.lower()
        self.assertIn("dispatcher", b)
        self.assertRegex(b, r"only (its|their)\s+conclusion")
        self.assertRegex(b, r"never cat\s+whole\s+logs")
        self.assertNotIn("long-lived", self.front.get("description", "") + b)

    def test_AC_6_2_reads_the_job_before_acting_and_restarts_the_listener_last(self):
        b = self.body.lower()
        self.assertRegex(b, r"before (you )?act")
        self.assertRegex(b, r"restart[^.\n]*opsctl-listen[^.\n]*last|last[^.\n]*restart[^.\n]*opsctl-listen")


class TestEventAgent(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "agents", "lane-console-events.md")) as f:
            self.text = f.read()
        m = re.match(r"^---\n(.*?)\n---\n", self.text, re.S)
        self.front = dict(l.split(": ", 1) for l in m.group(1).splitlines() if ": " in l)
        self.body = self.text[m.end():]

    def test_frontmatter_is_the_event_agent_on_the_event_model(self):
        from opsctl import console
        self.assertEqual(self.front.get("name"), "lane-console-events")
        self.assertEqual(self.front.get("name"), console.EVENT_AGENT)
        self.assertEqual(self.front.get("model"), console.EVENT_MODEL)
        self.assertEqual(self.front.get("model"), "sonnet")

    def test_short_prompt_reads_jobs_reports_briefly_and_flags_devops(self):
        for needle in ("opsctl console job", "devops", "data", "OPS_CONSOLE_LANE"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.body)
        self.assertRegex(self.body.lower(), r"one or two lines")
        self.assertLess(len(self.body), 3000)


if __name__ == "__main__":
    unittest.main()
