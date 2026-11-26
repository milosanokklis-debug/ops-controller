"""bootstrap.sh flags, step list and the --dry-run plan (run file step 1)."""
import re
import tempfile
import unittest

from tests import fake_boot

STEPS = ["tools", "github", "repos", "kit", "claude", "secrets", "coding", "pc-agents", "hub", "website", "device",
         "finish"]


def step_lines(out):
    """{step: its header line}, in the order printed: lines like `[ 3/12] repos: ...`."""
    got = []
    for ln in out.splitlines():
        m = re.match(r"^\[\s*(\d+)/12\] ([a-z-]+)\b(.*)$", ln)
        if m:
            got.append((m.group(2), ln))
    return got


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = fake_boot.make(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_AC_1_1_dry_run_personal_prints_plan_and_changes_nothing(self):
        before = fake_boot.tree(self.env["HOME"])
        p = fake_boot.run(self.env, "--dry-run", "--lane", "personal")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        got = step_lines(p.stdout)
        self.assertEqual([n for n, _ in got], STEPS, p.stdout)
        for name, line in got[:-1]:
            self.assertRegex(line, r"would|done|skipped", line)  # every step says what it would do
        self.assertIn("personal", p.stdout)
        self.assertEqual(fake_boot.tree(self.env["HOME"]), before)
        self.assertEqual(fake_boot.changing(fake_boot.calls(self.env)), [])

    def test_AC_1_2_dry_run_work_user_only_skips_personal_pieces(self):
        before = fake_boot.tree(self.env["HOME"])
        p = fake_boot.run(self.env, "--lane", "work", "--user-only", "--dry-run")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        got = dict(step_lines(p.stdout))
        self.assertEqual(list(got), STEPS, p.stdout)
        for name in ("pc-agents", "hub", "website"):
            self.assertIn("skipped", got[name], got[name])
        for name in ("tools", "github", "repos", "kit", "claude", "secrets", "coding", "device"):
            self.assertNotIn("skipped", got[name], got[name])
        self.assertIn("--user-only", got["coding"])
        self.assertEqual(fake_boot.tree(self.env["HOME"]), before)
        self.assertEqual(fake_boot.changing(fake_boot.calls(self.env)), [])

    def test_AC_1_3_lane_is_asked_when_missing(self):
        p = fake_boot.run(self.env, "--dry-run", stdin="work\n")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertRegex(p.stdout, r"(?i)lane")
        self.assertIn("lane: work", p.stdout)
        self.assertIn("skipped", dict(step_lines(p.stdout))["pc-agents"])

    def test_AC_1_3_bad_lane_or_flag_exits_2(self):
        for args in (["--lane", "bogus", "--dry-run"], ["--dry-run", "--bogus"], ["--dry-run"]):
            p = fake_boot.run(self.env, *args)  # the last: no lane and nothing typed
            self.assertEqual(p.returncode, 2, (args, p.stdout, p.stderr))
        self.assertEqual(fake_boot.tree(self.env["HOME"]), {})

    def test_AC_1_4_bad_step_name_exits_2_and_lists_steps(self):
        for flag in ("--only", "--from"):
            p = fake_boot.run(self.env, "--lane", "personal", "--dry-run", flag, "bogus")
            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
            for name in STEPS:
                self.assertIn(name, p.stderr)


if __name__ == "__main__":
    unittest.main()
