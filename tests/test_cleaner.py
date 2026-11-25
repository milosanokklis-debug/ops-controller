"""Step 9: the cleaner (one shot, no model): merged branches and landed worktrees out, stale unmerged branches
tagged then removed, old agent logs out, skipped while a job builds, the rest posted to the board."""
import io
import os
import subprocess
import time
import unittest

from opsctl import state
from tests.fakes import git, tmpdir
from tests.memhub3 import World

try:
    from opsctl import cleaner
except ImportError:  # red: the module does not exist yet
    cleaner = None

DAY = 86400


def out(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True).stdout.strip()


class Case(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(cleaner, "opsctl.cleaner is missing")
        self.tmp = tmpdir()
        r = self.tmp.name
        self.now = time.time()
        self.w = World(now=self.now)
        self.hub = self.w.device("d1", "personal")
        self.sd = os.path.join(r, "state")
        os.makedirs(self.sd)
        self.root = os.path.join(r, "work")
        self.projects = os.path.join(r, "claude-projects")
        self.origin = os.path.join(r, "origin.git")
        seed = os.path.join(r, "seed")
        os.makedirs(seed)
        git(seed, "init", "-q", "-b", "main")
        self.commit(seed, "init")
        git(r, "clone", "-q", "--bare", seed, self.origin)
        self.clone = os.path.join(self.root, "me", "app")
        os.makedirs(os.path.dirname(self.clone))
        git(r, "clone", "-q", self.origin, self.clone)

    def tearDown(self):
        self.tmp.cleanup()

    def commit(self, cwd, msg, age_days=0):
        when = "%d +0000" % (self.now - age_days * DAY if hasattr(self, "now") else time.time())
        env = dict(os.environ, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
        subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", msg],
                       cwd=cwd, env=env, check=True, capture_output=True)

    def worktree(self, jid, age_days=0, push=True):
        wt = os.path.join(self.root, "me", ".wt", "app", jid)
        os.makedirs(os.path.dirname(wt), exist_ok=True)
        git(self.clone, "worktree", "add", "-q", "-b", "ops/%s" % jid, wt, "origin/main")
        self.commit(wt, "work on %s" % jid, age_days)
        if push:
            git(wt, "push", "-q", "origin", "ops/%s" % jid)
        return wt

    def merge(self, branch):
        git(self.clone, "fetch", "-q", "origin")
        git(self.clone, "checkout", "-q", "main")
        git(self.clone, "merge", "-q", "--ff-only", "origin/%s" % branch)
        git(self.clone, "push", "-q", "origin", "main")

    def clean(self):
        o = io.StringIO()
        r = cleaner.run(self.hub, self.sd, self.root, self.now, out=o, claude_projects=self.projects)
        return r, o.getvalue()

    def remote_has(self, ref):
        return bool(out(self.origin, "rev-parse", "--verify", "-q", ref))


class MergedTest(Case):
    def test_AC_9_1_merged_branch_and_worktree_removed(self):
        wt = self.worktree("j1")
        session = os.path.join(self.projects, cleaner.session_dir_name(wt))
        os.makedirs(session)
        self.merge("ops/j1")
        self.clean()
        self.assertFalse(os.path.exists(wt))
        self.assertFalse(os.path.exists(session))
        self.assertEqual(out(self.clone, "branch", "--list", "ops/j1"), "")
        self.assertFalse(self.remote_has("refs/heads/ops/j1"))
        self.assertTrue(self.remote_has("refs/heads/main"))

    def test_AC_9_1_done_job_branch_tagged_then_removed(self):
        jid = self.w.create_job("personal", "me/app", "t", "p")
        self.w.jobs[jid]["state"] = "done"
        wt = self.worktree(jid)  # squash-merged: not an ancestor of main
        tip = out(wt, "rev-parse", "HEAD")
        self.clean()
        self.assertFalse(os.path.exists(wt))
        tag = "refs/tags/deleted/ops/%s/%s" % (jid, time.strftime("%Y-%m-%d", time.gmtime(self.now)))
        self.assertEqual(out(self.origin, "rev-parse", tag), tip)
        self.assertFalse(self.remote_has("refs/heads/ops/%s" % jid))


class StaleTest(Case):
    def test_AC_9_2_stale_unmerged_tagged_then_removed(self):
        wt = self.worktree("old", age_days=15)
        tip = out(wt, "rev-parse", "HEAD")
        young = self.worktree("young", age_days=13)
        self.clean()
        tag = "refs/tags/deleted/ops/old/%s" % time.strftime("%Y-%m-%d", time.gmtime(self.now))
        self.assertEqual(out(self.origin, "rev-parse", tag), tip)
        self.assertFalse(self.remote_has("refs/heads/ops/old"))
        self.assertEqual(out(self.clone, "branch", "--list", "ops/old"), "")
        self.assertFalse(os.path.exists(wt))
        self.assertTrue(self.remote_has("refs/heads/ops/young"))
        self.assertTrue(os.path.exists(young))


class SkipTest(Case):
    def test_AC_9_3_skips_while_a_job_builds(self):
        jid = self.w.create_job("personal", "me/other", "t", "p")
        self.w.jobs[jid]["state"] = "building"
        wt = self.worktree("j1")
        self.merge("ops/j1")
        r, text = self.clean()
        self.assertTrue(os.path.exists(wt))
        self.assertIn("building", text)
        self.assertTrue(self.remote_has("refs/heads/ops/j1"))

    def test_AC_9_3_skips_with_a_live_slot(self):
        state.update(self.sd, listener={"slots": {"j9": {"role": "builder", "state": "running"}}})
        wt = self.worktree("j1")
        self.merge("ops/j1")
        self.clean()
        self.assertTrue(os.path.exists(wt))

    def test_AC_9_3_skips_when_the_hub_is_unreachable(self):
        def boom(*a, **k):
            from opsctl.hub import HubError
            raise HubError("down")
        self.hub.jobs = boom
        wt = self.worktree("j1")
        self.merge("ops/j1")
        self.clean()
        self.assertTrue(os.path.exists(wt))


class BoardTest(Case):
    def test_AC_9_4_leftovers_go_to_the_board(self):
        wt = self.worktree("j1")
        self.merge("ops/j1")
        with open(os.path.join(wt, "dirty.txt"), "w") as f:
            f.write("uncommitted")
        self.clean()
        self.assertTrue(os.path.exists(wt))
        drafts = [j for j in self.w.jobs.values() if j["title"] == "cleaner: could not clean"]
        self.assertEqual(len(drafts), 1)
        self.assertIn(wt, drafts[0]["prompt"])
        self.assertTrue(self.w.active_flag(drafts[0]["id"], "devops"))
        self.clean()  # same day: no second draft
        self.assertEqual(len([j for j in self.w.jobs.values() if j["title"] == "cleaner: could not clean"]), 1)


class LogsTest(Case):
    def test_AC_9_5_old_logs_removed_held_ones_kept(self):
        logs = os.path.join(self.sd, "logs")
        os.makedirs(logs)
        old, held, new = (os.path.join(logs, n) for n in ("1-1.json", "1-2.json", "1-3.json"))
        for p in (old, held, new):
            open(p, "w").close()
        for p in (old, held):
            os.utime(p, (self.now - 8 * DAY, self.now - 8 * DAY))
        state.update(self.sd, listener={"slots": {"j5": {"role": "builder", "state": "waiting", "log": held}}})
        self.w.create_job("personal", "me/app", "t", "p")  # not building
        self.clean()  # a waiting slot holds a job, so branches stay, but logs are still tidied
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(held))
        self.assertTrue(os.path.exists(new))

    def test_AC_9_5_default_and_held_branches_untouched(self):
        jid = self.w.create_job("personal", "me/app", "t", "p")
        self.w.jobs[jid].update(state="approved", branch="ops/%s" % "keep")
        self.worktree("keep", age_days=30)
        self.clean()
        self.assertTrue(self.remote_has("refs/heads/ops/keep"))
        self.assertTrue(self.remote_has("refs/heads/main"))
        self.assertTrue(out(self.clone, "branch", "--list", "main"))


if __name__ == "__main__":
    unittest.main()
