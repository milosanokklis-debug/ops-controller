"""setup.sh engine: flags, the step table, the dry-run plan, running with nothing cloned (run file step 1)."""
import os
import re
import shutil
import tempfile
import unittest

from tests.setup import fakes

EXPECTED_REPOS = {"ops-controller", "ops-hub", "ops-qol-agents", "personal-planner"}
FORBIDDEN = ("new_ai" + "_setup", "agent" + "-kit", "kit" + "-core", "kit" + "-code")


def script_steps():
    with open(fakes.SCRIPT) as f:
        m = re.search(r"^STEPS=\(([^)]*)\)", f.read(), re.M)
    return m.group(1).split()


def step_lines(out):
    """{step: text after 'step: '} for each '[ n/N] step: text' header line."""
    got = {}
    for ln in out.splitlines():
        m = re.match(r"^\[\s*\d+/\d+\] ([a-z-]+): (.*)$", ln)
        if m:
            got.setdefault(m.group(1), m.group(2))
    return got


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = fakes.make(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def assert_nothing_changed(self, before, n):
        self.assertEqual(fakes.changing(fakes.calls(self.env)[n:]), [])
        self.assertEqual(fakes.tree(self.env["HOME"]), before)

    def test_AC_1_1_dry_run_personal_prints_every_step_and_changes_nothing(self):
        before = fakes.tree(self.env["HOME"])
        p = fakes.run(self.env, "--dry-run", "--lane", "personal")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        lines = step_lines(p.stdout)
        steps = script_steps()
        self.assertGreaterEqual(len(steps), 12)
        for s in steps:
            self.assertIn(s, lines, p.stdout)
            ok = lines[s].startswith("would ") or (s == "tools" and lines[s] == "done")  # tools: a read-only check
            self.assertTrue(ok, "%s: %s" % (s, lines[s]))
        for words in ("cloudflare", "service token", "planner-concierge", "ops-pc-concierge", ".env",
                      "wrangler secret put", "install.sh --lane personal"):
            self.assertIn(words, p.stdout, words)
        self.assert_nothing_changed(before, 0)

    def test_AC_1_2_dry_run_work_user_only_skips_the_owner_pieces(self):
        before = fakes.tree(self.env["HOME"])
        p = fakes.run(self.env, "--lane", "work", "--user-only", "--dry-run", stdin="\n")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        lines = step_lines(p.stdout)
        for s in ("cloudflare", "website", "hub", "webhook", "google", "email"):
            self.assertTrue(lines.get(s, "").startswith("skipped"), "%s: %s" % (s, lines.get(s)))
        self.assertIn("install.sh --lane work --user-only", p.stdout)
        self.assert_nothing_changed(before, 0)

    def test_AC_1_3_lone_copy_runs_with_nothing_cloned(self):
        lone = os.path.join(self.tmp.name, "lone")
        os.makedirs(lone)
        shutil.copy(fakes.SCRIPT, os.path.join(lone, "setup.sh"))
        p = fakes.run(self.env, "--dry-run", "--lane", "personal", script=os.path.join(lone, "setup.sh"), cwd=lone)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        repos = step_lines(p.stdout)["repos"]
        listed = set(re.findall(r"[a-z][a-z-]+", repos.split("~/code:", 1)[1]))
        self.assertEqual(listed, EXPECTED_REPOS, repos)
        self.assertFalse(os.path.exists(fakes.code(self.env)))
        with open(fakes.SCRIPT) as f:
            text = f.read()
        for w in FORBIDDEN:
            self.assertNotIn(w, text, w)

    def test_AC_1_4_bad_flags_steps_and_missing_lane_exit_2(self):
        p = fakes.run(self.env, "--lane", "personal", "--bogus")
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        for s in script_steps():
            self.assertIn(s, p.stderr)
        p = fakes.run(self.env, "--lane", "personal", "--only", "tools", "--from", "repos")
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        for flag in ("--only", "--from"):
            p = fakes.run(self.env, "--lane", "personal", flag, "nope")
            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
            for s in script_steps():
                self.assertIn(s, p.stderr)
        p = fakes.run(self.env, "--dry-run", stdin="")
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        p = fakes.run(self.env, "--dry-run", "--lane", "play")
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)

    def test_AC_1_5_bootstrap_sh_is_gone(self):
        self.assertFalse(os.path.exists(os.path.join(fakes.ROOT, "bootstrap.sh")))
        self.assertTrue(os.path.exists(fakes.SCRIPT))


if __name__ == "__main__":
    unittest.main()
