"""bootstrap.sh step engine: check first, run, verify, record; stop with a fix line; resume (run file step 2)."""
import os
import tempfile
import unittest

from tests import fake_boot

NAME_EMAIL = "Tester\ntester@example.com\n"


def state(env):
    try:
        with open(os.path.join(env["HOME"], ".config", "ops", "bootstrap.state")) as f:
            return dict(ln.split("=", 1) for ln in f.read().splitlines() if "=" in ln)
    except FileNotFoundError:
        return {}


def headers(out):
    return [ln.split("] ", 1)[1].split(":", 1)[0] for ln in out.splitlines() if ln.startswith("[") and "/12] " in ln]


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = fake_boot.make(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_ok(self, *args, stdin=""):
        p = fake_boot.run(self.env, "--lane", "personal", *args, stdin=stdin)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p

    def test_AC_2_1_each_step_rerun_is_done_and_changes_nothing(self):
        for step, stdin in (("tools", ""), ("github", NAME_EMAIL), ("repos", ""), ("kit", ""), ("coding", "")):
            first = self.run_ok("--only", step, stdin=stdin)
            self.assertEqual(headers(first.stdout)[0], step)
            self.assertEqual(state(self.env).get(step), "done", first.stdout)
            before, n = fake_boot.tree(self.env["HOME"]), len(fake_boot.calls(self.env))
            again = self.run_ok("--only", step)
            self.assertIn("%s: done" % step, again.stdout)
            self.assertNotIn("would", again.stdout)
            self.assertEqual(fake_boot.changing(fake_boot.calls(self.env)[n:]), [], step)
            self.assertEqual(fake_boot.tree(self.env["HOME"]), before, step)
        cs = [fake_boot.argv(c) for c in fake_boot.calls(self.env)]
        self.assertIn(["gh", "auth", "login", "--hostname", "github.com", "--git-protocol", "https", "--web"], cs)
        self.assertIn(["gh", "auth", "setup-git"], cs)
        self.assertIn(["git", "config", "--global", "user.email", "tester@example.com"], cs)
        self.assertIn(["kit-setup"], cs)
        self.assertTrue(any(c[:3] == ["ops-controller-install", "--lane", "personal"] for c in cs), cs)
        self.assertIn(["loginctl", "enable-linger", "tester"], cs)
        for repo in ("new_ai_setup", "projects/ops-controller", "projects/ops-hub"):
            self.assertTrue(os.path.isdir(os.path.join(self.env["HOME"], "code", "new_ai_setup",
                                                       repo.replace("new_ai_setup", ""), ".git")), repo)

    def test_AC_2_2_missing_tool_stops_with_install_command(self):
        os.remove(os.path.join(self.env["PATH"].split(os.pathsep)[0], "docker"))
        p = fake_boot.run(self.env, "--lane", "personal", stdin=NAME_EMAIL)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        out = p.stdout + p.stderr
        self.assertRegex(out, r"(?m)^fix: .*docker")
        try:
            with open("/etc/os-release") as f:
                rel = f.read()
        except FileNotFoundError:
            rel = ""
        if any(d in rel for d in ("ID=debian", "ID=ubuntu", "ID_LIKE=debian", "ID_LIKE=ubuntu")):
            self.assertIn("fix: sudo apt install -y docker.io", out)
        self.assertEqual(headers(p.stdout), ["tools"], p.stdout)
        self.assertEqual(state(self.env).get("tools"), "failed")
        self.assertEqual(fake_boot.changing(fake_boot.calls(self.env)), [])

    def test_AC_2_3_failed_step_stops_and_next_run_resumes_there(self):
        fake_boot.set_knob(self.env, "fail.json", [["gh", "repo", "clone"]])
        p = fake_boot.run(self.env, "--lane", "personal", stdin=NAME_EMAIL)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertRegex(p.stdout + p.stderr, r"(?m)^fix: ")
        self.assertEqual(headers(p.stdout)[-1], "repos", p.stdout)
        self.assertNotIn("kit", headers(p.stdout))
        self.assertEqual(state(self.env).get("repos"), "failed")
        os.remove(os.path.join(self.env["FAKE_DIR"], "fail.json"))
        n = len(fake_boot.calls(self.env))
        r = fake_boot.run(self.env, "--lane", "personal")  # the same command again, nothing else
        self.assertEqual(headers(r.stdout)[:3], ["tools", "github", "repos"], r.stdout)
        self.assertIn("tools: done", r.stdout.splitlines()[1])
        self.assertIn("github: done", r.stdout.splitlines()[2])
        self.assertIn("repos: clone", r.stdout)  # repos runs again, then reports done
        self.assertIn("repos: done", r.stdout)
        self.assertEqual(state(self.env).get("repos"), "done")
        self.assertIn("kit", headers(r.stdout))
        self.assertTrue(any(fake_boot.argv(c)[:2] == ["gh", "repo"] and "clone" in c
                            for c in fake_boot.calls(self.env)[n:]))
        self.assertFalse(any(fake_boot.argv(c)[:2] == ["gh", "auth"] and "login" in c for c in
                             fake_boot.calls(self.env)[n:]))

    def test_AC_2_4_only_and_from(self):
        self.run_ok("--only", "repos")
        p = self.run_ok("--only", "kit")
        self.assertEqual(set(headers(p.stdout)), {"kit"})
        n = len(fake_boot.calls(self.env))
        q = fake_boot.run(self.env, "--lane", "personal", "--from", "coding")
        hs = headers(q.stdout)
        self.assertEqual(hs[0], "coding", q.stdout)
        for early in ("tools", "github", "repos", "kit", "claude", "secrets"):
            self.assertNotIn(early, hs)
        self.assertFalse(any(fake_boot.argv(c)[0] == "kit-setup" for c in fake_boot.calls(self.env)[n:]))

    def test_AC_2_4_only_needs_a_value(self):
        for flag in ("--only", "--from"):
            p = fake_boot.run(self.env, "--lane", "personal", flag)
            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)

    def test_AC_2_5_repo_the_account_cannot_see_is_skipped(self):
        fake_boot.set_knob(self.env, "hidden.json", ["%s/ops-hub" % fake_boot.OWNER])
        p = self.run_ok("--only", "repos")
        self.assertRegex(p.stdout, r"skipped.*ops-hub.*can't see")
        self.assertFalse(os.path.exists(os.path.join(self.env["HOME"], "code", "new_ai_setup", "projects", "ops-hub")))
        self.assertTrue(os.path.isdir(os.path.join(self.env["HOME"], "code", "new_ai_setup", "projects",
                                                   "personal-planner", ".git")))
        again = self.run_ok("--only", "repos")
        self.assertIn("repos: done", again.stdout)


if __name__ == "__main__":
    unittest.main()
