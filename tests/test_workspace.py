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

    def login_for(self, repo):
        return "me"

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

    def test_steven_on_a_needs_answers_job_gets_the_qualify_scratch_dir(self):
        cwd, overlay = self.P(dict(self.job(), state="needs_answers"), "steven")
        self.assertEqual(cwd, os.path.join(self.sd, "qualify", "j1", "steven"))
        self.assertTrue(os.path.isdir(cwd))
        self.assertFalse(os.path.exists(os.path.join(self.root, "app")))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".wt")))
        self.assertNotIn("OPSCTL_BRANCH", overlay)
        self.assertEqual(overlay.get("GH_TOKEN"), "ghp_mapped")

    def test_manager_gets_a_scratch_dir_and_no_worktree(self):
        cwd, overlay = self.P(dict(self.job(), project_role="plan", project_id="p1"), "manager")
        self.assertEqual(cwd, os.path.join(self.sd, "manager", "j1"))
        self.assertTrue(os.path.isdir(cwd))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".wt")))
        self.assertNotIn("OPSCTL_BRANCH", overlay)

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

    def test_reused_unmarked_clone_is_marked_and_its_head_kept(self):
        clone = os.path.join(self.root, "app")
        git(self.tmp.name, "clone", "-q", self.origin, clone)
        git(clone, "checkout", "-q", "-b", "mine")
        self.P(self.job(), "builder")
        self.assertEqual(out(clone, "config", "--default", "unset", "--get", "opsctl.managed"), "true")
        self.assertEqual(out(clone, "rev-parse", "--abbrev-ref", "HEAD"), "mine")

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


class RecordingRun:
    """subprocess.run for the Preparer and a real accounts.GitHub: gh answers from `exists` (repos/<x> 200, else
    404, or `errors` gives another failure); git runs for real. Every argv is kept."""

    def __init__(self, exists=(), errors=None):
        self.exists, self.errors, self.calls = {r.lower() for r in exists}, dict(errors or {}), []

    def __call__(self, argv, cwd=None, env=None, **kw):
        self.calls.append(list(argv))
        if argv[0] != "gh":
            return subprocess.run(argv, cwd=cwd, env=env, **kw)
        a = argv[1:]
        if a[:2] == ["auth", "token"]:
            return subprocess.CompletedProcess(argv, 0, "tok-" + a[a.index("--user") + 1], "")
        if a[:2] == ["api", "user"]:
            return subprocess.CompletedProcess(argv, 0, env["GH_TOKEN"][len("tok-"):], "")
        if a[0] == "api" and a[1].startswith("repos/"):
            repo = a[1][len("repos/"):]
            if repo in self.errors:
                return subprocess.CompletedProcess(argv, 1, "", self.errors[repo])
            if repo.lower() in self.exists:
                return subprocess.CompletedProcess(argv, 0, repo + "\n", "")
            return subprocess.CompletedProcess(argv, 1, "", "gh: Not Found (HTTP 404)\n")
        return subprocess.CompletedProcess(argv, 2, "", "unexpected")

    def clones(self):
        return [c for c in self.calls if c[0] == "git" and "clone" in c]

    def probes(self):
        return [c[2] for c in self.calls if c[:2] == ["gh", "api"] and c[2].startswith("repos/")]


class WorkOwnerTest(Case):
    """Work lane: a job repo whose owner is not this device's work owner falls back to <github.default>/<name>, or
    fails fast with a clear note and no clone. Fake gh; the existing bare origin me/app is the work repo."""

    def prep(self, lane="work", exists=("me/app",), errors=None, accounts_map=None):
        from opsctl.accounts import GitHub
        self.run = RecordingRun(exists, errors)
        gh = GitHub({"default": "me", "accounts": accounts_map or {}}, env={"PATH": "/bin"}, run=self.run)
        r = self.tmp.name
        return workspace.Preparer(work_root=self.root, state_dir=self.sd, env=dict(os.environ), github=gh, lane=lane,
                                  url_for=lambda repo: os.path.join(r, "origin", repo + ".git"), run=self.run)

    def test_personal_owner_falls_back_to_the_work_owner(self):
        P = self.prep()
        cwd, overlay = P(self.job(repo="personalowner/app"), "builder")
        self.assertEqual(overlay["OPSCTL_REPO"], "me/app")
        self.assertEqual(out(cwd, "remote", "get-url", "origin"), os.path.join(self.tmp.name, "origin", "me/app.git"))
        self.assertFalse([c for c in self.run.calls if any("personalowner" in x for x in c[1:]) and c[0] == "git"])
        self.assertEqual(self.run.probes(), ["repos/me/app"])

    def test_not_found_anywhere_fails_fast_with_a_note_and_no_clone(self):
        P = self.prep(exists=())
        with self.assertRaises(workspace.WorkspaceError) as c:
            P(self.job(repo="personalowner/app"), "builder")
        msg = str(c.exception)
        for want in ("personalowner/app is not a work repo here", "owner personalowner is not github.default me",
                     "me/app was not found", "fix the job's repo"):
            self.assertIn(want, msg)
        self.assertEqual(self.run.clones(), [])
        self.assertFalse(os.path.exists(os.path.join(self.sd, "attachments", "j1")))

    def test_known_owner_not_found_fails_fast_too(self):
        P = self.prep(exists=())
        with self.assertRaises(workspace.WorkspaceError) as c:
            P(self.job(repo="me/app"), "builder")
        self.assertIn("repo me/app was not found", str(c.exception))
        self.assertEqual(self.run.probes(), ["repos/me/app"])  # the same repo is not probed twice
        self.assertEqual(self.run.clones(), [])

    def test_a_correct_work_owner_is_untouched(self):
        P = self.prep()
        cwd, overlay = P(self.job(repo="me/app"), "builder")
        self.assertEqual(overlay["OPSCTL_REPO"], "me/app")
        self.assertEqual(self.run.probes(), ["repos/me/app"])
        self.assertEqual(len(self.run.clones()), 1)

    def test_a_mapped_owner_is_untouched(self):
        P = self.prep(exists=("acme/tool",), accounts_map={"acme/*": "me"})
        x = os.path.join(self.tmp.name, "origin", "acme", "tool.git")
        os.makedirs(os.path.dirname(x))
        git(self.tmp.name, "clone", "-q", "--bare", self.seed, x)
        cwd, overlay = P(self.job(repo="acme/tool"), "builder")
        self.assertEqual(overlay["OPSCTL_REPO"], "acme/tool")
        self.assertEqual(self.run.probes(), ["repos/acme/tool"])

    def test_a_gh_error_other_than_404_is_not_taken_as_not_found(self):
        P = self.prep(errors={"personalowner/app": "HTTP 502: Bad Gateway", "me/app": "HTTP 401: Bad credentials"})
        with self.assertRaises(Exception) as c:
            P(self.job(repo="personalowner/app"), "builder")
        self.assertNotIn("was not found", str(c.exception))
        self.assertIn("401", str(c.exception))
        self.assertEqual(self.run.clones(), [])

    def test_a_non_404_error_with_404_in_it_is_not_not_found(self):
        P = self.prep(errors={"me/app": "HTTP 403: API rate limit exceeded (request 4040-ab)"})
        with self.assertRaises(Exception) as c:
            P(self.job(repo="personalowner/app"), "builder")
        self.assertIn("403", str(c.exception))
        self.assertNotIn("was not found", str(c.exception))

    def test_personal_lane_does_no_check(self):
        P = self.prep(lane="personal", exists=())
        cwd, overlay = P(self.job(repo="me/app"), "builder")
        self.assertEqual(overlay["OPSCTL_REPO"], "me/app")
        self.assertEqual(self.run.probes(), [])

    def test_eb980679_the_qualifier_and_its_steven_start_on_a_missing_repo_of_the_lanes_account(self):
        for repo in ("me/new-app", "new-app"):
            P = self.prep(exists=())
            job = self.job(repo=repo)
            d, overlay = P(job, "qualifier")
            self.assertEqual(d, os.path.join(self.sd, "qualify", job["id"]))
            self.assertEqual(overlay["OPSCTL_REPO"], "me/new-app")
            self.assertEqual(overlay["GH_TOKEN"], "tok-me")
            d, overlay = P(dict(job, state="needs_answers"), "steven")
            self.assertEqual(d, os.path.join(self.sd, "qualify", job["id"], "steven"))
            self.assertEqual(overlay["OPSCTL_REPO"], "me/new-app")
            self.assertEqual(self.run.clones(), [])
            for role, state in (("builder", "building"), ("steven", "building"), ("devops", "building")):
                with self.assertRaisesRegex(workspace.WorkspaceError, "was not found on GitHub"):
                    P(dict(job, state=state), role)

    def test_eb980679_every_role_still_fails_on_an_unknown_owner_or_an_unclear_answer(self):
        for repo, kw in (("personalowner/app", {}), ("acme/app", {"accounts_map": {"acme/*": "me"}}),
                         ("me/app", {"errors": {"me/app": "HTTP 502: Bad Gateway"}})):
            P = self.prep(exists=(), **kw)
            for role, state in (("qualifier", "qualifying"), ("steven", "needs_answers"), ("builder", "building")):
                with self.assertRaisesRegex(Exception, "was not found|502"):
                    P(dict(self.job(repo=repo), state=state), role)

    def test_qualifier_gets_the_resolved_repo_too(self):
        P = self.prep()
        d, overlay = P(self.job(repo="personalowner/app"), "qualifier")
        self.assertEqual(overlay["OPSCTL_REPO"], "me/app")
        self.assertEqual(self.run.clones(), [])


class LocalJobTest(Case):
    """A local-builder job works in <state>/local/<job>: no clone, no worktree, a stable path."""

    def test_local_folder_without_git(self):
        calls = []
        self.P.run = lambda argv, **kw: calls.append(argv) or subprocess.CompletedProcess(argv, 1, "", "")
        for role in ("builder", "steven", "devops", "builder"):
            cwd, overlay = self.P(self.job(agent="local-builder"), role)
            self.assertEqual(cwd, os.path.join(self.sd, "local", "j1"))
            self.assertEqual(os.stat(cwd).st_mode & 0o777, 0o700)
            self.assertEqual(overlay["OPSCTL_REPO"], "me/app")
            self.assertTrue(os.path.isdir(overlay["OPSCTL_ATTACHMENTS"]))
            self.assertEqual(overlay["GH_TOKEN"], "ghp_mapped")
            for k in ("OPSCTL_BRANCH", "OPSCTL_WORKTREES"):
                self.assertNotIn(k, overlay)
        self.assertEqual(calls, [])
        self.assertFalse(os.path.exists(self.root))

    def test_other_builders_still_get_the_worktree(self):
        for a in ("ops-builder", "ui-builder", "builder"):
            cwd, overlay = self.P(self.job(agent=a), "builder")
            self.assertEqual(cwd, os.path.join(self.root, ".wt", "app", "j1"))
            self.assertEqual(overlay["OPSCTL_BRANCH"], "ops/j1")


class RenamedCloneTest(Case):
    """A GitHub rename: the job names me/old, the clone's origin names me/new."""

    def setUp(self):
        super().setUp()
        self.names = {"me/old": "me/Canon", "me/new": "me/canon"}
        self.gh_calls = []

        def run(argv, **kw):
            if argv[0] == "git" and "fetch" in argv:
                return subprocess.CompletedProcess(argv, 0, "", "")
            if argv[0] != "gh":
                return subprocess.run(argv, **kw)
            self.gh_calls.append(argv[2])
            n = self.names.get(argv[2][len("repos/"):])
            return subprocess.CompletedProcess(argv, 0 if n else 1, (n or "") + "\n", "" if n else "Not Found")

        self.P.run = run
        self.clone = os.path.join(self.root, "old")
        os.makedirs(self.root)
        git(self.root, "clone", "-q", self.origin, self.clone)
        git(self.clone, "remote", "set-url", "origin", "https://github.com/me/new.git")

    def prep(self, repo="me/old"):
        return self.P(self.job(repo=repo), "builder")

    def test_exact_match_asks_gh_nothing(self):
        git(self.clone, "remote", "set-url", "origin", self.origin)
        self.P.url_for = lambda repo: self.origin
        self.prep()
        self.assertEqual(self.gh_calls, [])

    def test_renamed_repo_is_accepted(self):
        cwd, _ = self.prep()
        self.assertTrue(os.path.isdir(cwd))
        self.assertEqual(sorted(self.gh_calls), ["repos/me/new", "repos/me/old"])

    def test_different_repo_is_refused(self):
        self.names["me/new"] = "me/other"
        with self.assertRaises(workspace.CloneMismatch):
            self.prep()

    def test_gh_failure_is_refused(self):
        del self.names["me/new"]
        with self.assertRaises(workspace.CloneMismatch):
            self.prep()

    def test_gh_answers_are_cached(self):
        self.prep()
        self.prep()
        self.assertEqual(len(self.gh_calls), 2)

    def test_a_failed_gh_answer_is_not_cached(self):
        del self.names["me/new"]
        with self.assertRaises(workspace.CloneMismatch):
            self.prep()
        self.names["me/new"] = "me/canon"
        self.assertTrue(os.path.isdir(self.prep()[0]))


class NoRepoTest(Case):
    def test_qualifier_gets_the_scratch_dir_with_the_default_account_and_no_repo(self):
        for role, state in (("qualifier", "qualifying"), ("steven", "needs_answers")):
            with self.subTest(role=role):
                cwd, overlay = self.P(self.job(repo=None, state=state), role)
                self.assertTrue(cwd.startswith(os.path.join(self.sd, "qualify", "j1")))
                self.assertTrue(os.path.isdir(cwd))
                self.assertEqual(overlay.get("GH_TOKEN"), "ghp_mapped")
                self.assertNotIn("OPSCTL_REPO", overlay)
                self.assertFalse(os.path.exists(os.path.join(self.root, ".wt")))

    def test_other_roles_are_refused(self):
        for role in ("builder", "devops", "qa-kevin", "auditor"):
            with self.subTest(role=role), self.assertRaisesRegex(workspace.WorkspaceError, "no main repo"):
                self.P(self.job(repo=None, state="approved"), role)

    def test_a_local_builder_project_job_gets_its_folder_without_a_repo(self):
        for role in ("builder", "steven", "devops"):
            with self.subTest(role=role):
                cwd, overlay = self.P(self.job(repo=None, agent="local-builder", project_id="P", state="building"), role)
                self.assertEqual(cwd, os.path.join(self.sd, "local", "j1"))
                self.assertNotIn("OPSCTL_REPO", overlay)
        with self.assertRaisesRegex(workspace.WorkspaceError, "no main repo"):
            self.P(self.job(repo=None, agent="local-builder", state="building"), "builder")

    def test_a_bad_job_id_is_still_refused(self):
        with self.assertRaisesRegex(workspace.WorkspaceError, "bad job id"):
            self.P(self.job(id="../x", repo=None), "qualifier")
