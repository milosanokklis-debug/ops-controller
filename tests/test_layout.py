"""ops-standalone step 2: a job's repo lives at <work_root>/<repo> (default ~/code), its worktree at
<work_root>/.wt/<repo>/<job>; worktrees of in-flight jobs under the old root keep working; the cleaner touches only
clones opsctl uses."""
import io
import os
import subprocess
import time
import unittest

from opsctl import cleaner, settings, workspace
from tests.fakes import git, tmpdir
from tests.memhub3 import World


def out(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True).stdout.strip()


def commit(cwd, msg):
    subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", msg],
                   cwd=cwd, check=True, capture_output=True)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        r = self.r = self.tmp.name
        self.home = os.path.join(r, "home")
        os.makedirs(self.home)
        seed = os.path.join(r, "seed")
        os.makedirs(seed)
        git(seed, "init", "-q", "-b", "main")
        commit(seed, "init")
        for repo in ("me/app", "other/app"):
            o = os.path.join(r, "origin", repo + ".git")
            os.makedirs(os.path.dirname(o), exist_ok=True)
            git(r, "clone", "-q", "--bare", seed, o)
        self.env = {"HOME": self.home, "PATH": os.environ["PATH"]}

    def tearDown(self):
        self.tmp.cleanup()

    def url(self, repo):
        return os.path.join(self.r, "origin", repo + ".git")

    def prep(self, root, **kw):
        return workspace.Preparer(work_root=root, state_dir=os.path.join(self.r, "state"), env=dict(os.environ),
                                  url_for=self.url, **kw)

    def job(self, jid="j1", repo="me/app"):
        return {"id": jid, "repo": repo, "path": "", "branch": None}


class RootTest(Case):
    def test_AC_2_1_default_root_is_home_code(self):
        root = workspace.work_root(self.env, settings.load(dict(self.env, XDG_CONFIG_HOME=self.home + "/cfg")))
        self.assertEqual(root, os.path.join(self.home, "code"))
        cwd, _ = self.prep(root)(self.job(), "builder")
        self.assertEqual(cwd, os.path.join(self.home, "code", ".wt", "app", "j1"))
        self.assertTrue(os.path.isdir(os.path.join(self.home, "code", "app", ".git")))
        self.assertEqual(out(cwd, "rev-parse", "--abbrev-ref", "HEAD"), "ops/j1")

    def test_AC_2_2_settings_work_root(self):
        cfg = os.path.join(self.home, "cfg")
        env = dict(self.env, XDG_CONFIG_HOME=cfg)
        x = os.path.join(self.r, "x")
        settings.save(env, work_root=x)
        root = workspace.work_root(env, settings.load(env))
        self.assertEqual(root, x)
        self.assertEqual(workspace.work_root(dict(env, OPSCTL_WORK_ROOT="/env/wins"), settings.load(env)),
                         "/env/wins")
        cwd, _ = self.prep(root)(self.job(), "builder")
        self.assertTrue(os.path.isdir(os.path.join(x, "app", ".git")))
        self.assertEqual(cwd, os.path.join(x, ".wt", "app", "j1"))

    def test_AC_2_2_bad_work_root_is_refused(self):
        env = dict(self.env, XDG_CONFIG_HOME=os.path.join(self.home, "cfg"))
        with self.assertRaises(settings.SettingsError):
            settings.save(env, work_root="relative/path")
        for bad in ("/", "/x/../y", "/x\x00y"):
            with self.assertRaises(settings.SettingsError):
                settings.save(env, work_root=bad)

    def test_AC_2_3_clone_of_another_repo_is_refused(self):
        root = os.path.join(self.home, "code")
        os.makedirs(root)
        git(root, "clone", "-q", self.url("other/app"), os.path.join(root, "app"))
        before = out(os.path.join(root, "app"), "for-each-ref")
        newer = os.path.join(self.r, "newer")  # origin moves on: a fetch would show up in the clone's refs
        git(self.r, "clone", "-q", self.url("other/app"), newer)
        commit(newer, "more")
        git(newer, "push", "-q", "origin", "main")
        with self.assertRaises(workspace.WorkspaceError) as e:
            self.prep(root)(self.job(repo="me/app"), "builder")
        self.assertIn("me/app", str(e.exception))
        self.assertFalse(os.path.exists(os.path.join(root, ".wt", "app", "j1")))
        self.assertEqual(out(os.path.join(root, "app"), "for-each-ref"), before, "nothing fetched there")
        self.assertEqual(out(os.path.join(root, "app"), "config", "--get", "opsctl.managed"), "")

    def test_AC_2_3_same_repo_clone_is_reused(self):
        root = os.path.join(self.home, "code")
        os.makedirs(root)
        git(root, "clone", "-q", self.url("me/app"), os.path.join(root, "app"))
        self.assertEqual(self.prep(root)(self.job(), "builder")[0], os.path.join(root, ".wt", "app", "j1"))
        # the owner's own clone is used but never marked: the cleaner leaves it alone
        self.assertEqual(out(os.path.join(root, "app"), "config", "--get", "opsctl.managed"), "")
        fresh = os.path.join(self.r, "fresh")
        self.prep(fresh)(self.job(), "builder")
        self.assertEqual(out(os.path.join(fresh, "app"), "config", "--get", "opsctl.managed"), "true")
        self.assertTrue(workspace.same_repo("https://github.com/Me/App.git", "me/app"))
        self.assertFalse(workspace.same_repo("https://github.com/other/app.git", "me/app"))

    def test_AC_2_4_legacy_worktree_is_used(self):
        legacy = os.path.join(self.home, ".local", "share", "opsctl", "work")
        clone = os.path.join(legacy, "me", "app")
        os.makedirs(os.path.dirname(clone))
        git(legacy, "clone", "-q", self.url("me/app"), clone)
        wt = os.path.join(legacy, "me", ".wt", "app", "j1")
        git(clone, "worktree", "add", "-q", "-b", "ops/j1", wt, "origin/main")
        root = os.path.join(self.home, "code")
        p = self.prep(root, legacy_root=legacy)
        self.assertEqual(p(self.job(), "builder")[0], wt)
        self.assertEqual(p(self.job(), "devops")[0], wt)
        self.assertFalse(os.path.exists(os.path.join(root, "app")), "no new clone for an in-flight job")
        self.assertEqual(p(self.job("j2"), "builder")[0], os.path.join(root, ".wt", "app", "j2"))


class CleanerScopeTest(Case):
    def test_AC_2_5_cleaner_leaves_clones_opsctl_never_used(self):
        root = os.path.join(self.home, "code")
        now = time.time()
        hub = World(now=now).device("d1", "personal")
        sd = os.path.join(self.r, "state")
        os.makedirs(sd, exist_ok=True)
        # the owner's own clone: an ops/ branch merged into main, no worktree from opsctl
        own = os.path.join(root, "mine")
        os.makedirs(root)
        git(root, "clone", "-q", self.url("other/app"), own)
        git(own, "branch", "ops/old")
        # a clone opsctl prepared, with a landed (merged, clean) worktree
        cwd, _ = self.prep(root)(self.job("j9"), "builder")
        git(cwd, "push", "-q", "origin", "ops/j9")
        o = io.StringIO()
        cleaner.run(hub, sd, root, now, out=o, claude_projects=os.path.join(self.r, "cp"))
        self.assertIn("ops/old", out(own, "branch", "--list", "ops/old"), o.getvalue())
        self.assertFalse(os.path.exists(cwd), "the clone opsctl used is cleaned: " + o.getvalue())


if __name__ == "__main__":
    unittest.main()
