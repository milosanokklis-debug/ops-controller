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
    default_login = "me"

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


class BareRepoTest(Case):
    def test_AC_1_1_parse_repo_resolves_a_bare_name_with_an_owner(self):
        from opsctl import claude
        self.assertEqual(claude.parse_repo("personal-planner", owner="Milo-X"), "milo-x/personal-planner")
        self.assertEqual(claude.parse_repo("me/app", owner="other"), "me/app")
        self.assertEqual(claude.parse_repo("https://github.com/me/app.git", owner="other"), "me/app")
        with self.assertRaises(claude.RepoError):
            claude.parse_repo("personal-planner")

    def test_AC_1_2_junk_is_still_refused(self):
        from opsctl import claude
        for bad in ("", None, ".", "..", "a b", "a;b", "-x", "a/b/c", "x" * 200, "a\nb"):
            with self.assertRaises(claude.RepoError, msg=repr(bad)):
                claude.parse_repo(bad, owner="me")
        with self.assertRaises(claude.RepoError):
            claude.parse_repo("app", owner="bad owner")

    def test_AC_1_3_a_bare_job_repo_clones_the_default_logins_repo(self):
        cwd, overlay = self.P(self.job(repo="app"), "builder")
        self.assertEqual(overlay["OPSCTL_REPO"], "me/app")
        self.assertEqual(self.gh.asked, ["me/app"])
        self.assertEqual(cwd, os.path.join(self.root, ".wt", "app", "j1"))
        self.assertTrue(os.path.isdir(os.path.join(self.root, "app", ".git")))

    def test_AC_1_3_a_full_name_keeps_its_owner(self):
        _, overlay = self.P(self.job(repo="me/app"), "builder")
        self.assertEqual(overlay["OPSCTL_REPO"], "me/app")

    def test_AC_1_4_a_bare_name_without_a_default_login_is_refused(self):
        self.gh.default_login = None
        with self.assertRaises(workspace.WorkspaceError) as c:
            self.P(self.job(repo="app"), "builder")
        self.assertIn("github.default", str(c.exception))
        self.assertFalse(os.path.exists(os.path.join(self.root, "app")))
        self.assertEqual(self.gh.asked, [])


class CloneTest(Case):
    def test_AC_7_1_clone_and_worktree(self):
        cwd, overlay = self.P(self.job(), "builder")
        clone = os.path.join(self.root, "app")
        self.assertEqual(cwd, os.path.join(self.root, ".wt", "app", "j1"))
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
        self.assertFalse(os.path.exists(os.path.join(self.root, "app")))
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

    def test_AC_7_3_dot_dot_inside_ids_and_repos_refused(self):
        for j in (self.job(id="a..b"), self.job(repo="me/a..b"), self.job(repo="a..b/app")):
            with self.assertRaises(workspace.WorkspaceError, msg=repr(j)):
                self.P._names(j)  # refused by the name check itself, before any git runs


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
        self.assertFalse(os.path.exists(os.path.join(self.root, "app")))


class ReviewFixTest(Case):
    """Review fixes for step 7."""

    def commit(self, cwd, msg):
        git(cwd, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", msg)

    def test_AC_7_2_unpushed_commits_survive_a_lost_worktree(self):
        import shutil
        cwd, _ = self.P(self.job(), "builder")
        self.commit(cwd, "unpushed work")
        shutil.rmtree(cwd)
        cwd2, _ = self.P(self.job(), "builder")
        self.assertEqual(out(cwd2, "log", "-1", "--format=%s"), "unpushed work")

    def test_AC_7_2_default_branch_refused(self):
        with self.assertRaises(workspace.WorkspaceError):
            self.P(self.job(branch="main"), "builder")

    def test_AC_7_2_branch_not_on_origin_starts_from_default(self):
        cwd, overlay = self.P(self.job(branch="ops/new"), "builder")
        self.assertEqual(out(cwd, "rev-parse", "--abbrev-ref", "HEAD"), "ops/new")

    def test_AC_7_1_repo_named_like_a_worktree_dir_does_not_collide(self):
        x = os.path.join(self.tmp.name, "origin", "me", "app-wt.git")
        git(self.tmp.name, "clone", "-q", "--bare", self.seed, x)
        a, _ = self.P(self.job(), "builder")
        b, _ = self.P(self.job(id="j2", repo="me/app-wt"), "builder")
        self.assertFalse(a.startswith(os.path.join(self.root, "app-wt") + os.sep))
        self.assertTrue(os.path.isdir(os.path.join(self.root, "app-wt", ".git")))

    def test_AC_7_1_existing_clone_is_fetched_not_recloned(self):
        calls = []
        real = subprocess.run

        def rec(argv, **kw):
            calls.append((argv, kw.get("env") or {}))
            return real(argv, **kw)
        self.P(self.job(), "builder")
        self.P.run = rec
        self.P(self.job(id="j2"), "builder")
        verbs = [a[1] for a, _ in calls]
        self.assertNotIn("clone", verbs)
        self.assertIn("fetch", verbs)

    def test_AC_7_4_token_only_in_env(self):
        calls = []
        real = subprocess.run

        def rec(argv, **kw):
            calls.append((argv, kw.get("env") or {}))
            return real(argv, **kw)
        self.P.run = rec
        self.P(self.job(), "builder")
        self.assertTrue(calls)
        for argv, env in calls:
            self.assertNotIn("ghp_mapped", " ".join(argv))
            self.assertEqual(env.get("GH_TOKEN"), "ghp_mapped")

    def test_AC_7_1_aux_gets_the_branch(self):
        self.P(self.job(), "builder")
        _, overlay = self.P(self.job(), "devops")
        self.assertEqual(overlay["OPSCTL_BRANCH"], "ops/j1")


if __name__ == "__main__":
    unittest.main()
