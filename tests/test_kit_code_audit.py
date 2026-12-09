"""Agent audit 2026-12-07 (rest): fixes in plugins/kit-code."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "plugins", "kit-code", "scripts")


def run(cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


class TddCheckLock(unittest.TestCase):
    def test_uncommitted_test_edit_since_red_fails(self):
        with tempfile.TemporaryDirectory() as d:
            for c in (["git", "init", "-q"], ["git", "config", "user.email", "t@t"], ["git", "config", "user.name", "t"]):
                run(c, d)
            with open(os.path.join(d, "test_x.py"), "w") as f:
                f.write("assert False\n")
            run(["git", "add", "test_x.py"], d)
            run(["git", "commit", "-qm", "red"], d)
            red = run(["git", "rev-parse", "HEAD"], d).stdout.strip()
            with open(os.path.join(d, "test_x.py"), "w") as f:
                f.write("assert True\n")
            r = run([sys.executable, os.path.join(SCRIPTS, "tdd-check.py"), red, "--tests", "test_x.py"], d)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("FAIL tests changed since red", r.stdout)


class UsageReportFile(unittest.TestCase):
    def test_missing_file_is_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            r = run([sys.executable, os.path.join(SCRIPTS, "usage-report.py"), "--file", os.path.join(d, "nope.jsonl")], d)
            self.assertNotEqual(r.returncode, 0, r.stdout)
            self.assertIn("nope.jsonl", r.stderr)


class VerifierBrief(unittest.TestCase):
    def test_verifier_covers_a_spawn_without_isolation(self):
        with open(os.path.join(ROOT, "plugins", "kit-code", "agents", "verifier.md")) as f:
            body = " ".join(f.read().split())
        self.assertNotIn("You are spawned with isolation worktree", body)
        self.assertIn("git -C <path> status --porcelain", body)


class KeepEarlierFixes(unittest.TestCase):
    """590398cf: no deleted or weakened tests; every Do not undo and Carry forward item is kept."""

    def body(self, *parts):
        with open(os.path.join(ROOT, "plugins", "kit-code", *parts)) as f:
            return " ".join(f.read().split())

    def test_590398cf_dev_loop_reviewer_verifier_rules(self):
        loop = self.body("skills", "dev-loop", "SKILL.md")
        self.assertIn("test-removed", loop)
        self.assertIn("Carry forward", loop)
        self.assertIn("a deleted or weakened existing test is a blocker", self.body("agents", "reviewer.md"))
        verifier = self.body("agents", "verifier.md")
        self.assertIn("Do not undo", verifier)
        self.assertIn("Carry forward", verifier)


if __name__ == "__main__":
    unittest.main()
