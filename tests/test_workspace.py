"""Step 7: per-job clones and worktrees, with the mapped GitHub account."""
import os
import subprocess
import unittest

from tests.fakes import git, tmpdir

try:
    from opsctl import workspace
except ImportError:  # red: the module does not exist yet
    workspace = None


def out(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class FakeGitHub:
    def __init__(self, fail=None):
        self.fail, self.asked = fail, []

    def env_for(self, repo, base=None):
        self.asked.append(repo)
        if self.fail:
            from opsctl.accounts import AccountError
            raise AccountError(self.fail)
        return "me", {"GH_TOKEN": "ghp_mapped"}


class Case(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(workspace, "opsctl.workspace is missing")
        self.tmp = tmpdir()
        r = self.tmp.name
        self.origin = os.path.join(r, "origin", "me", "app.git")
        seed = os.path.join(r, "seed")
        os.makedirs(seed)
        git(seed, "init", "-q", "-b", "main")
        git(seed, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "init")
        os.makedirs(os.path.dirname(self.origin))
        git(r, "clone", "-q", "--bare", seed, self.origin)
        self.seed = seed
        self.root = os.path.join(r, "work")
        self.sd = os.path.join(r, "state")
        self.gh = FakeGitHub()
        self.P = workspace.Preparer(work_root=self.root, state_dir=self.sd, env=dict(os.environ), github=self.gh,
                                    url_for=lambda repo: os.path.join(r, "origin", repo + ".git"))

    def tearDown(self):
        self.tmp.cleanup()

    def job(self, **kw):
        j = {"id": "j1", "repo": "me/app", "path": "", "branch": None}
        j.update(kw)
        return j


class CloneTest(Case):
    def test_AC_7_1_clone_and_worktree(self):
        cwd, overlay = self.P(self.job(), "builder")
        clone = os.path.join(self.root, "me", "app")
        self.assertEqual(cwd, os.path.join(self.root, "me", "app-wt", "j1"))
        self.assertTrue(os.path.isdir(os.path.join(clone, ".git")))
        self.assertEqual(out(cwd, "rev-parse", "--abbrev-ref", "HEAD"), "ops/j1")
        self.assertEqual(out(cwd, "rev-parse", "HEAD"), out(clone, "rev-parse", "origin/main"))
        self.assertEqual(overlay["OPSCTL_BRANCH"], "ops/j1")
        with open(os.path.join(cwd, "work.txt"), "w") as f:
            f.write("x")
        cwd2, _ = self.P(self.job(), "builder")
        self.assertEqual(cwd2, cwd)
        self.assertTrue(os.path.exists(os.path.join(cwd, "work.txt")))

    def test_AC_7_1_qualifier_gets_a_scratch_dir(self):
        cwd, overlay = self.P(self.job(), "qualifier")
        self.assertTrue(cwd.startswith(self.sd))
        self.assertTrue(os.path.isdir(cwd))
        self.assertFalse(os.path.exists(os.path.join(self.root, "me", "app")))
        self.assertEqual(overlay.get("GH_TOKEN"), "ghp_mapped")

    def test_AC_7_1_steven_uses_the_builder_worktree(self):
        b, _ = self.P(self.job(), "builder")
        s, _ = self.P(self.job(), "steven")
        self.assertEqual(s, b)


class BranchTest(Case):
    def test_AC_7_2_existing_branch_is_checked_out(self):
        git(self.seed, "checkout", "-q", "-b", "ops/old")
        git(self.seed, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "wip")
        git(self.seed, "push", "-q", self.origin, "ops/old")
        cwd, overlay = self.P(self.job(branch="ops/old"), "builder")
        self.assertEqual(out(cwd, "rev-parse", "--abbrev-ref", "HEAD"), "ops/old")
        self.assertEqual(out(cwd, "log", "-1", "--format=%s"), "wip")
        self.assertEqual(overlay["OPSCTL_BRANCH"], "ops/old")


class SafetyTest(Case):
    def test_AC_7_3_bad_ids_refused(self):
        for j in (self.job(id="../x"), self.job(id="a/b"), self.job(repo="../../etc"), self.job(repo="me/.."),
                  self.job(branch="-x"), self.job(branch="a..b")):
            with self.assertRaises(workspace.WorkspaceError, msg=repr(j)):
                self.P(j, "builder")
        self.assertFalse(os.path.exists(os.path.join(self.root, "..", "x")))


class AccountTest(Case):
    def test_AC_7_4_mapped_token_used_and_given(self):
        cwd, overlay = self.P(self.job(), "builder")
        self.assertEqual(overlay["GH_TOKEN"], "ghp_mapped")
        self.assertEqual(self.gh.asked, ["me/app"])

    def test_AC_7_4_not_logged_in_fails_without_fallback(self):
        self.P.github = FakeGitHub(fail="GitHub account work-me is not logged in")
        with self.assertRaises(Exception) as c:
            self.P(self.job(), "builder")
        self.assertIn("not logged in", str(c.exception))
        self.assertFalse(os.path.exists(os.path.join(self.root, "me", "app")))


if __name__ == "__main__":
    unittest.main()
