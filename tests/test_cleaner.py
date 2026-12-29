"""Step 9: the cleaner (one shot, no model): merged branches and landed worktrees out, stale unmerged branches
tagged then removed, old agent logs out, skipped while a job builds, the rest posted to the board."""
import io
import os
import subprocess
import tarfile
import time
import unittest
from unittest import mock

from opsctl import state
from opsctl.hub import HubError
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
        with open(os.path.join(wt, "tracked.txt"), "w") as f:
            f.write("v1")
        git(wt, "add", "tracked.txt")
        self.commit(wt, "work on %s" % jid, age_days)
        if push:
            git(wt, "push", "-q", "origin", "ops/%s" % jid)
        return wt

    def dirty_tracked(self, wt):
        with open(os.path.join(wt, "tracked.txt"), "w") as f:
            f.write("uncommitted")

    def merge(self, branch):
        git(self.clone, "fetch", "-q", "origin")
        git(self.clone, "checkout", "-q", "main")
        git(self.clone, "merge", "-q", "--ff-only", "origin/%s" % branch)
        git(self.clone, "push", "-q", "origin", "main")

    def clean(self):
        o = io.StringIO()
        # these cases use the old <owner>/<repo> layout: the legacy root an upgraded device still cleans
        r = cleaner.run(self.hub, self.sd, os.path.join(self.tmp.name, "code"), self.now, out=o,
                        claude_projects=self.projects, legacy_root=self.root)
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


    def shots(self, jid, age_days):
        """A UI Builder's screenshot branch: one plumbing commit pushed to ops/<job>-shots, never checked out."""
        when = "%d +0000" % (self.now - age_days * DAY)
        env = dict(os.environ, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when, GIT_AUTHOR_NAME="a",
                   GIT_AUTHOR_EMAIL="a@b", GIT_COMMITTER_NAME="a", GIT_COMMITTER_EMAIL="a@b")
        run = lambda *a, i=None: subprocess.run(["git", *a], cwd=self.clone, env=env, input=i, capture_output=True,
                                                text=True, check=True).stdout.strip()
        blob = run("hash-object", "-w", "--stdin", i="png")
        tree = run("mktree", i="100644 blob %s\tbefore.png\n" % blob)
        sha = run("commit-tree", tree, "-m", "screenshots")
        run("push", "-q", "origin", "%s:refs/heads/ops/%s-shots" % (sha, jid))
        return sha

    def test_screenshot_branch_is_stale_like_any_ops_branch_and_its_tip_tagged(self):
        old, young = self.shots("j9", 15), self.shots("j8", 13)
        self.clean()
        tag = "refs/tags/deleted/ops/j9-shots/%s" % time.strftime("%Y-%m-%d", time.gmtime(self.now))
        self.assertEqual(out(self.origin, "rev-parse", tag), old)  # the PR's sha-pinned images stay reachable
        self.assertFalse(self.remote_has("refs/heads/ops/j9-shots"))
        self.assertEqual(out(self.origin, "rev-parse", "refs/heads/ops/j8-shots"), young)


class SkipTest(Case):
    def test_AC_9_3_a_building_job_elsewhere_does_not_stop_the_run(self):
        jid = self.w.create_job("personal", "me/other", "t", "p")
        self.w.jobs[jid]["state"] = "building"
        wt = self.worktree("x1")
        self.merge("ops/x1")
        self.clean()
        self.assertFalse(os.path.exists(wt))
        self.assertFalse(self.remote_has("refs/heads/ops/x1"))

    def test_AC_9_3_a_live_slot_protects_only_its_job(self):
        state.update(self.sd, listener={"slots": {"j9": {"role": "builder", "state": "running"}}})
        wt, held = self.worktree("j1"), self.worktree("j9", age_days=15)  # stale: removed if not protected
        self.merge("ops/j1")
        self.clean()
        self.assertFalse(os.path.exists(wt))
        self.assertTrue(os.path.exists(held))
        self.assertTrue(self.remote_has("refs/heads/ops/j9"))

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
        state.update(self.sd, listener={"lane": "personal"})
        wt = self.worktree("j1")
        self.merge("ops/j1")
        self.dirty_tracked(wt)
        self.clean()
        self.assertTrue(os.path.exists(wt))
        drafts = [j for j in self.w.jobs.values() if j["title"] == "cleaner: could not clean"]
        self.assertEqual(len(drafts), 1)
        self.assertIn(wt, drafts[0]["prompt"])
        self.assertTrue(self.w.active_flag(drafts[0]["id"], "devops"))
        self.clean()  # same day: no second draft
        self.assertEqual(len([j for j in self.w.jobs.values() if j["title"] == "cleaner: could not clean"]), 1)


class LaneTest(Case):
    def leftover(self):
        wt = self.worktree("j1")
        self.merge("ops/j1")
        self.dirty_tracked(wt)

    def strict_hub(self):
        bodies, real = [], self.hub.create_job

        def create_job(body):
            bodies.append(body)
            if body.get("lane") not in ("personal", "work"):
                raise HubError("lane must be one of personal, work", 422)
            for k in ("repo", "path", "title", "prompt"):
                if not (isinstance(body.get(k), str) and body[k]):
                    raise HubError("%s must be a non-empty string" % k, 422)
            return real(body)
        self.hub.create_job = create_job
        return bodies

    def test_board_job_sends_the_listener_lane(self):
        bodies = self.strict_hub()
        self.leftover()
        state.update(self.sd, listener={"lane": "personal"})
        self.clean()
        self.assertEqual([b["lane"] for b in bodies], ["personal"])
        job = [j for j in self.w.jobs.values() if j["title"] == "cleaner: could not clean"][0]
        self.assertTrue(self.w.active_flag(job["id"], "devops"))

    def test_board_job_sends_every_field_the_hub_requires(self):
        bodies = self.strict_hub()
        self.leftover()
        state.update(self.sd, listener={"lane": "personal"})
        self.clean()
        self.assertEqual([(b["path"], b["priority"]) for b in bodies], [(".", 2)])
        self.assertEqual(len([j for j in self.w.jobs.values() if j["title"] == "cleaner: could not clean"]), 1)

    def test_board_job_falls_back_to_the_settings_lane(self):
        bodies = self.strict_hub()
        self.leftover()
        o = io.StringIO()
        cleaner.run(self.hub, self.sd, os.path.join(self.tmp.name, "code"), self.now, out=o,
                    claude_projects=self.projects, legacy_root=self.root, lane="work")
        self.assertEqual([b["lane"] for b in bodies], ["work"])

    def test_no_lane_at_all_posts_nothing_and_says_so(self):
        bodies = self.strict_hub()
        self.leftover()
        r, text = self.clean()
        self.assertEqual(r, 1)
        self.assertEqual(bodies, [])
        self.assertIn("no lane", text)


class ArchiveTest(Case):
    def setUp(self):
        super().setUp()
        state.update(self.sd, listener={"lane": "personal"})

    def done_job(self):
        jid = self.w.create_job("personal", "me/app", "t", "p")
        self.w.jobs[jid]["state"] = "done"
        return jid

    def untracked(self, wt):
        for rel in ("docs/screenshots/a.png", "node_modules/x/y.js"):
            os.makedirs(os.path.dirname(os.path.join(wt, rel)), exist_ok=True)
            with open(os.path.join(wt, rel), "w") as f:
                f.write(rel)

    def archive(self, jid):
        return os.path.join(self.sd, "wt-archive", "%s.tgz" % jid)

    def board_jobs(self):
        return [j for j in self.w.jobs.values() if j["title"] == "cleaner: could not clean"]

    def prs(self, *states, head=""):
        return mock.patch.object(cleaner.Cleaner, "pr_states", return_value=[(s, head) for s in states])

    def squash(self):
        git(self.clone, "checkout", "-q", "main")
        self.commit(self.clone, "squash-merged PR")
        git(self.clone, "push", "-q", "origin", "main")

    def test_a_done_job_with_a_merged_pr_goes_without_a_deleted_tag(self):
        jid = self.done_job()
        wt = self.worktree(jid)
        self.squash()
        with self.prs("MERGED", head=out(wt, "rev-parse", "HEAD")):
            r, _ = self.clean()
        self.assertEqual(r, 0)
        self.assertFalse(os.path.exists(wt))
        self.assertEqual(out(self.clone, "branch", "--list", "ops/%s" % jid), "")
        self.assertFalse(self.remote_has("refs/heads/ops/%s" % jid))
        self.assertEqual(out(self.origin, "tag", "--list", "deleted/ops/%s/*" % jid), "")

    def test_judge_a_done_job_without_a_pr_is_not_merged(self):
        jid = self.done_job()
        wt = self.worktree(jid)
        self.squash()
        c = cleaner.Cleaner(self.hub, self.sd, self.root, self.now, io.StringIO(), self.projects)
        with mock.patch.object(cleaner.Cleaner, "pr_states", return_value=[]):
            self.assertEqual(c.judge(self.clone, "main", out(wt, "rev-parse", "HEAD"), True, True, "ops/%s" % jid),
                             (True, False))

    def landed_case(self, rel, states, delete_origin=False):
        jid = self.done_job()
        wt = self.worktree(jid)
        self.squash()
        if delete_origin:
            git(self.clone, "push", "-q", "origin", "--delete", "ops/%s" % jid)
        os.makedirs(os.path.dirname(os.path.join(wt, rel)), exist_ok=True)
        with open(os.path.join(wt, rel), "w") as f:
            f.write(rel)
        with self.prs(*states, head=out(wt, "rev-parse", "HEAD")):
            r, _ = self.clean()
        return jid, wt, r

    def assert_archived(self, jid, wt, r, rel):
        self.assertEqual(r, 0)
        self.assertFalse(os.path.exists(wt))
        self.assertEqual(out(self.clone, "branch", "--list", "ops/%s" % jid), "")
        with tarfile.open(self.archive(jid)) as t:
            self.assertEqual(t.getnames(), [rel])
        self.assertEqual(self.board_jobs(), [])

    def test_squash_merged_screenshot_dir_is_archived_and_removed(self):
        rel = "docs/screenshots/sidebar-jobs/x.png"
        self.assert_archived(*self.landed_case(rel, ["MERGED"]), rel)

    def test_squash_merged_node_modules_is_archived_and_removed(self):
        rel = "node_modules/x/y.js"
        self.assert_archived(*self.landed_case(rel, ["MERGED"]), rel)

    def test_squash_merged_with_origin_branch_present_is_archived_and_removed(self):
        rel = "docs/a.png"
        jid, wt, r = self.landed_case(rel, ["MERGED"])
        self.assert_archived(jid, wt, r, rel)
        self.assertFalse(self.remote_has("refs/heads/ops/%s" % jid))

    def test_deleted_origin_branch_with_merged_pr_is_archived_and_removed(self):
        rel = "docs/a.png"
        self.assert_archived(*self.landed_case(rel, ["MERGED"], delete_origin=True), rel)

    def test_deleted_origin_branch_with_closed_pr_is_tagged_archived_and_removed(self):
        rel = "docs/a.png"
        jid, wt, r = self.landed_case(rel, ["CLOSED"], delete_origin=True)
        self.assert_archived(jid, wt, r, rel)
        self.assertNotEqual(out(self.origin, "tag", "--list", "deleted/ops/%s/*" % jid), "")

    def test_merged_pr_with_a_tracked_change_keeps_the_worktree(self):
        jid = self.done_job()
        wt = self.worktree(jid)
        self.squash()
        self.untracked(wt)
        self.dirty_tracked(wt)
        with self.prs("MERGED", head=out(wt, "rev-parse", "HEAD")):
            r, _ = self.clean()
        self.assertEqual(r, 1)
        self.assertTrue(os.path.exists(wt))
        self.assertFalse(os.path.exists(self.archive(jid)))
        self.assertEqual(len(self.board_jobs()), 1)

    def test_unpushed_commit_without_a_pr_keeps_worktree_and_branch(self):
        jid = self.done_job()
        wt = self.worktree(jid, push=False)
        self.commit(wt, "unpushed")
        self.untracked(wt)
        with mock.patch.object(cleaner.Cleaner, "pr_states", return_value=[]):
            r, _ = self.clean()
        self.assertEqual(r, 1)
        self.assertTrue(os.path.exists(wt))
        self.assertNotEqual(out(self.clone, "branch", "--list", "ops/%s" % jid), "")
        self.assertFalse(os.path.exists(self.archive(jid)))

    def test_merged_pr_with_an_unpushed_commit_on_a_live_origin_branch_is_kept(self):
        jid = self.done_job()
        wt = self.worktree(jid)
        self.squash()
        head = out(wt, "rev-parse", "HEAD")
        self.commit(wt, "after the merge, unpushed")
        tip = out(wt, "rev-parse", "HEAD")
        with self.prs("MERGED", head=head):
            self.clean()
        self.assert_kept_or_tagged(jid, tip)

    def assert_kept_or_tagged(self, jid, tip):
        kept = out(self.clone, "rev-parse", "-q", "--verify", "refs/heads/ops/%s" % jid) == tip
        tagged = tip in out(self.origin, "for-each-ref", "--format=%(objectname)", "refs/tags/deleted/")
        self.assertTrue(kept or tagged, "commit after the merged head lost")

    def test_merged_pr_with_a_pushed_commit_after_its_head_tags_the_tip(self):
        jid = self.done_job()
        wt = self.worktree(jid)
        self.squash()
        head = out(wt, "rev-parse", "HEAD")
        self.commit(wt, "after the merge, pushed")
        git(wt, "push", "-q", "origin", "ops/%s" % jid)
        tip = out(wt, "rev-parse", "HEAD")
        with self.prs("MERGED", head=head):
            self.clean()
        self.assert_kept_or_tagged(jid, tip)

    def test_merged_pr_with_origin_gone_and_a_local_commit_after_its_head_tags_the_tip(self):
        jid = self.done_job()
        wt = self.worktree(jid)
        self.squash()
        head = out(wt, "rev-parse", "HEAD")
        git(self.clone, "push", "-q", "origin", "--delete", "ops/%s" % jid)
        self.commit(wt, "after the merge, unpushed")
        tip = out(wt, "rev-parse", "HEAD")
        with self.prs("MERGED", head=head):
            self.clean()
        self.assert_kept_or_tagged(jid, tip)

    def test_an_ops_branch_without_a_done_job_never_asks_gh(self):
        wt = self.worktree("nojob")
        self.squash()
        with self.prs("MERGED") as states:
            self.clean()
        states.assert_not_called()
        self.assertTrue(os.path.exists(wt))
        self.assertTrue(self.remote_has("refs/heads/ops/nojob"))

    def test_untracked_only_worktree_of_a_done_merged_job_is_archived_and_removed(self):
        jid = self.done_job()
        wt = self.worktree(jid)
        self.merge("ops/%s" % jid)
        self.untracked(wt)
        r, _ = self.clean()
        self.assertEqual(r, 0)
        self.assertFalse(os.path.exists(wt))
        self.assertEqual(out(self.clone, "branch", "--list", "ops/%s" % jid), "")
        with tarfile.open(self.archive(jid)) as t:
            self.assertEqual(sorted(t.getnames()), ["docs/screenshots/a.png", "node_modules/x/y.js"])
        self.assertEqual(self.board_jobs(), [])

    def test_an_untracked_nested_repo_is_archived_with_its_files(self):
        jid = self.done_job()
        wt = self.worktree(jid)
        self.merge("ops/%s" % jid)
        os.makedirs(os.path.join(wt, "sub"))
        git(os.path.join(wt, "sub"), "init", "-q")
        with open(os.path.join(wt, "sub", "f.txt"), "w") as f:
            f.write("x")
        self.clean()
        self.assertFalse(os.path.exists(wt))
        with tarfile.open(self.archive(jid)) as t:
            self.assertIn("sub/f.txt", t.getnames())

    def test_an_existing_archive_is_never_overwritten(self):
        jid = self.done_job()
        wt = self.worktree(jid)
        self.merge("ops/%s" % jid)
        self.untracked(wt)
        os.makedirs(os.path.dirname(self.archive(jid)))
        with open(self.archive(jid), "w") as f:
            f.write("old")
        self.clean()
        self.assertEqual(open(self.archive(jid)).read(), "old")
        self.assertTrue(os.path.getsize(os.path.join(self.sd, "wt-archive", "%s-1.tgz" % jid)) > 0)
        self.assertFalse(os.path.exists(wt))

    def test_a_tracked_change_blocks_removal(self):
        jid = self.done_job()
        wt = self.worktree(jid)
        self.merge("ops/%s" % jid)
        self.untracked(wt)
        self.dirty_tracked(wt)
        r, _ = self.clean()
        self.assertEqual(r, 1)
        self.assertTrue(os.path.exists(wt))
        self.assertFalse(os.path.exists(self.archive(jid)))
        self.assertEqual(len(self.board_jobs()), 1)

    def test_an_unpushed_unmerged_commit_blocks_removal(self):
        jid = self.done_job()
        wt = self.worktree(jid)
        self.merge("ops/%s" % jid)
        self.commit(wt, "unpushed")
        self.untracked(wt)
        with self.prs("CLOSED"):
            r, _ = self.clean()
        self.assertEqual(r, 1)
        self.assertTrue(os.path.exists(wt))
        self.assertFalse(os.path.exists(self.archive(jid)))
        self.assertEqual(len(self.board_jobs()), 1)

    def test_a_pushed_branch_with_a_closed_pr_is_archived_and_removed(self):
        jid = self.done_job()
        wt = self.worktree(jid)
        self.untracked(wt)
        with self.prs("CLOSED"):
            r, _ = self.clean()
        self.assertEqual(r, 0)
        self.assertFalse(os.path.exists(wt))
        self.assertTrue(os.path.getsize(self.archive(jid)) > 0)

    def test_an_open_pr_keeps_the_worktree(self):
        jid = self.done_job()
        wt = self.worktree(jid)
        self.untracked(wt)
        with self.prs("CLOSED", "OPEN"):
            r, _ = self.clean()
        self.assertEqual(r, 1)
        self.assertTrue(os.path.exists(wt))
        self.assertEqual(len(self.board_jobs()), 1)

    def test_pr_states_reads_gh_json_and_gives_none_when_it_cannot(self):
        def runner(stdout, rc=0):
            return lambda argv, **kw: subprocess.CompletedProcess(argv, rc, stdout, "")
        c = cleaner.Cleaner(self.hub, self.sd, self.root, self.now, io.StringIO(), self.projects,
                            run=runner('[{"state": "CLOSED", "headRefOid": "a1"}, '
                                       '{"state": "MERGED", "headRefOid": "b2"}]'))
        self.assertEqual(c.pr_states(self.clone, "b"), [("CLOSED", "a1"), ("MERGED", "b2")])
        for bad in (runner("", 1), runner("not json"), runner('[{"x": 1}]'), runner('[{"state": "MERGED"}]')):
            c.run = bad
            self.assertIsNone(c.pr_states(self.clone, "b"))

    def test_a_failed_archive_keeps_the_worktree_and_leaves_no_archive(self):
        jid = self.done_job()
        wt = self.worktree(jid)
        self.merge("ops/%s" % jid)
        self.untracked(wt)
        with mock.patch.object(cleaner.tarfile, "open", side_effect=tarfile.TarError("boom")):
            r, _ = self.clean()
        self.assertEqual(r, 1)
        self.assertTrue(os.path.exists(os.path.join(wt, "docs/screenshots/a.png")))
        self.assertFalse(os.path.exists(self.archive(jid)))
        self.assertEqual(len(self.board_jobs()), 1)

    def test_an_unreadable_pr_state_keeps_the_worktree(self):
        jid = self.done_job()
        wt = self.worktree(jid)
        self.untracked(wt)
        with mock.patch.object(cleaner.Cleaner, "pr_states", return_value=None):
            r, _ = self.clean()
        self.assertEqual(r, 1)
        self.assertTrue(os.path.exists(wt))
        self.assertEqual(len(self.board_jobs()), 1)

    def test_a_job_not_done_keeps_its_untracked_only_worktree(self):
        jid = self.w.create_job("personal", "me/app", "t", "p")
        wt = self.worktree(jid)
        self.merge("ops/%s" % jid)
        self.untracked(wt)
        self.clean()
        self.assertTrue(os.path.exists(wt))
        self.assertFalse(os.path.exists(self.archive(jid)))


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
        self.clean()  # a slot's log is live
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(held))
        state.update(self.sd, listener={"slots": {}, "aux": {"j5:steven": {"log": held}}})
        self.clean()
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


    def test_AC_9_5_branch_shared_with_a_live_job_is_kept(self):
        live = self.w.create_job("personal", "me/app", "t", "p")
        self.w.jobs[live].update(state="approved", branch="ops/keep")
        done = self.w.create_job("personal", "me/app", "t2", "p2")
        self.w.jobs[done].update(state="done", branch="ops/keep")
        self.worktree("keep", age_days=30)
        self.clean()
        self.assertTrue(self.remote_has("refs/heads/ops/keep"))


class OtherRepoTest(Case):
    def test_AC_9_5_another_repos_job_branch_is_not_a_job_branch_here(self):
        git(self.clone, "checkout", "-q", "-b", "staging")
        self.commit(self.clone, "staging work")
        git(self.clone, "push", "-q", "origin", "staging")
        git(self.clone, "checkout", "-q", "main")
        jid = self.w.create_job("personal", "other/lib", "t", "p")
        self.w.jobs[jid].update(state="done", branch="staging")
        self.clean()
        self.assertTrue(self.remote_has("refs/heads/staging"))
        self.assertTrue(out(self.clone, "branch", "--list", "staging"))

    def test_AC_9_5_live_job_named_by_url_keeps_its_branch(self):
        jid = self.w.create_job("personal", "https://github.com/Me/App.git", "t", "p")
        self.w.jobs[jid].update(state="approved", branch="ops/keep")
        self.worktree("keep", age_days=30)
        self.clean()
        self.assertTrue(self.remote_has("refs/heads/ops/keep"))


class ReviewFixTest(Case):
    """Review fixes for step 9: each side by its own tip, only ops/ and job branches, worktrees inside the root."""

    def test_AC_9_3_remote_tip_with_more_work_is_kept(self):
        wt = self.worktree("j1")
        self.merge("ops/j1")
        other = os.path.join(self.tmp.name, "other")
        git(self.tmp.name, "clone", "-q", "-b", "ops/j1", self.origin, other)
        self.commit(other, "pushed from another device")
        git(other, "push", "-q", "origin", "ops/j1")
        b = out(other, "rev-parse", "HEAD")
        self.clean()
        self.assertEqual(out(self.origin, "rev-parse", "refs/heads/ops/j1"), b)

    def test_AC_9_5_non_job_branches_untouched(self):
        git(self.clone, "branch", "develop", "origin/main")
        git(self.clone, "push", "-q", "origin", "develop")
        self.clean()
        self.assertTrue(self.remote_has("refs/heads/develop"))
        self.assertTrue(out(self.clone, "branch", "--list", "develop"))

    def test_AC_9_5_any_open_state_protects(self):
        jid = self.w.create_job("personal", "me/app", "t", "p", flow="v1")
        self.w.jobs[jid]["state"] = "claimed"
        wt = self.worktree(jid)
        self.merge("ops/%s" % jid)
        self.clean()
        self.assertTrue(os.path.exists(wt))

    def test_AC_9_5_worktree_outside_the_root_untouched(self):
        outside = os.path.join(self.tmp.name, "hand-made")
        git(self.clone, "worktree", "add", "-q", "-b", "ops/hand", outside, "origin/main")
        git(outside, "push", "-q", "origin", "ops/hand")
        self.clean()
        self.assertTrue(os.path.exists(outside))

    def test_AC_9_2_failed_tag_push_keeps_the_branch(self):
        wt = self.worktree("old", age_days=15)
        real = subprocess.run

        def no_tags(argv, **kw):
            if argv[:2] == ["git", "push"] and any("refs/tags/" in a for a in argv):
                return subprocess.CompletedProcess(argv, 1, "", "denied")
            return real(argv, **kw)
        o = io.StringIO()
        cleaner.run(self.hub, self.sd, os.path.join(self.tmp.name, "code"), self.now, out=o,
                    claude_projects=self.projects, run=no_tags, legacy_root=self.root)
        self.assertTrue(self.remote_has("refs/heads/ops/old"))
        self.assertTrue(os.path.exists(wt))

    def test_AC_9_2_dirty_stale_worktree_kept(self):
        wt = self.worktree("old", age_days=15)
        with open(os.path.join(wt, "wip.txt"), "w") as f:
            f.write("uncommitted")
        self.clean()
        self.assertTrue(os.path.exists(os.path.join(wt, "wip.txt")))

    def test_AC_9_3_protected_jobs_printed(self):
        state.update(self.sd, listener={"slots": {"j9": {"role": "builder", "state": "running"}},
                                        "aux": {"j8:steven": {"log": None}}})
        self.assertIn("protected job(s) j8, j9", self.clean()[1])


class WorkRootCase(Case):
    """The work_root layout: the clone at <work_root>/app, job worktrees at <work_root>/.wt/app/<job id>."""

    def setUp(self):
        super().setUp()
        self.wr = os.path.join(self.tmp.name, "code")
        self.app = os.path.join(self.wr, "app")
        git(self.tmp.name, "clone", "-q", self.origin, self.app)

    def wr_worktree(self, jid):
        wt = os.path.join(self.wr, ".wt", "app", jid)
        os.makedirs(os.path.dirname(wt), exist_ok=True)
        git(self.app, "worktree", "add", "-q", "-b", "ops/%s" % jid, wt, "origin/main")
        self.commit(wt, "work on %s" % jid)
        git(wt, "push", "-q", "origin", "ops/%s" % jid)
        return wt

    def land(self, jid):
        git(self.app, "push", "-q", "origin", "ops/%s:main" % jid)

    def marked(self):
        return out(self.app, "config", "--default", "unset", "--get", "opsctl.managed")


class AdoptTest(WorkRootCase):
    def test_unmarked_clone_with_job_worktrees_is_cleaned_and_marked(self):
        git(self.app, "checkout", "-q", "-b", "mine")
        with open(os.path.join(self.app, "wip.txt"), "w") as f:
            f.write("owner's work")
        wt = self.wr_worktree("j1")
        self.land("j1")
        _, text = self.clean()
        self.assertFalse(os.path.exists(wt), text)
        self.assertEqual(out(self.app, "branch", "--list", "ops/j1"), "")
        self.assertEqual(self.marked(), "true")
        self.assertIn("marked", text)
        self.assertEqual(out(self.app, "rev-parse", "--abbrev-ref", "HEAD"), "mine")
        with open(os.path.join(self.app, "wip.txt")) as f:
            self.assertEqual(f.read(), "owner's work")

    def test_unmarked_clone_without_job_worktrees_untouched(self):
        git(self.app, "branch", "ops/old")
        self.clean()
        self.assertTrue(out(self.app, "branch", "--list", "ops/old"))
        self.assertEqual(self.marked(), "unset")

    def test_wt_dir_without_a_clone_is_reported_and_kept(self):
        orphan = os.path.join(self.wr, ".wt", "devops", "x")
        os.makedirs(orphan)
        os.makedirs(os.path.join(self.wr, ".wt", ".locks"))
        _, text = self.clean()
        self.assertIn("orphan %s" % os.path.join(self.wr, ".wt", "devops"), text)
        self.assertNotIn(".locks", text)
        self.assertTrue(os.path.isdir(orphan))


class ProtectTest(WorkRootCase):
    def two_done_jobs(self):
        j1, j2 = (self.w.create_job("personal", "me/app", t, "p") for t in ("t1", "t2"))
        for j in (j1, j2):
            self.w.jobs[j]["state"] = "done"
        wts = [self.wr_worktree(j) for j in (j1, j2)]
        self.land(j2)  # j1 is an ancestor of nothing: done, tagged then removed
        return (j1, j2), wts

    def assert_only_j1_cleaned(self, ids, wts, text):
        self.assertFalse(os.path.exists(wts[0]), text)
        self.assertEqual(out(self.app, "branch", "--list", "ops/%s" % ids[0]), "")
        self.assertTrue(os.path.exists(wts[1]), text)
        self.assertTrue(out(self.app, "branch", "--list", "ops/%s" % ids[1]))
        self.assertTrue(self.remote_has("refs/heads/ops/%s" % ids[1]))

    def test_a_held_slot_protects_only_its_own_job(self):
        ids, wts = self.two_done_jobs()
        state.update(self.sd, listener={"slots": {ids[1]: {"role": "builder", "state": "running"}}})
        self.assert_only_j1_cleaned(ids, wts, self.clean()[1])

    def test_a_building_job_protects_only_itself(self):
        ids, wts = self.two_done_jobs()
        self.w.jobs[ids[1]]["state"] = "building"
        self.assert_only_j1_cleaned(ids, wts, self.clean()[1])

    def test_a_busy_repo_lock_skips_the_clone(self):
        import fcntl
        wt = self.wr_worktree("j1")
        self.land("j1")
        locks = os.path.join(self.wr, ".wt", ".locks")
        os.makedirs(locks)
        with open(os.path.join(locks, "app"), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            _, text = self.clean()
        self.assertTrue(os.path.exists(wt))
        self.assertIn("busy", text)


class SessionSweepTest(WorkRootCase):
    def session(self, path, age_days):
        d = os.path.join(self.projects, cleaner.session_dir_name(path))
        os.makedirs(d)
        f = os.path.join(d, "s.jsonl")
        open(f, "w").close()
        for p in (f, d):
            os.utime(p, (self.now - age_days * DAY, self.now - age_days * DAY))
        return d

    def test_only_old_sessions_of_gone_wt_worktrees_go(self):
        wt = lambda jid: os.path.join(self.wr, ".wt", "app", jid)
        os.makedirs(wt("j3"))
        gone = self.session(wt("j1"), 8)
        kept = [self.session(wt("j3"), 8), self.session(os.path.join(wt("j3"), "sub"), 8),
                self.session(wt("j4"), 2), self.session(wt("j5"), 8), self.session(self.app, 8),
                self.session("/home/x/elsewhere", 8)]
        state.update(self.sd, listener={"slots": {"j5": {"role": "builder", "state": "running"}}})
        _, text = self.clean()
        self.assertFalse(os.path.exists(gone), text)
        for d in kept:
            self.assertTrue(os.path.exists(d), d)

    def test_lookalike_paths_outside_wt_are_kept(self):
        os.makedirs(os.path.join(self.wr, ".wt", "app"))
        os.makedirs(os.path.join(self.wr, ".wt-app", "x"))
        kept = [self.session(os.path.join(self.wr, ".wt-old", "x"), 8),
                self.session(os.path.join(self.wr, ".wt-app", "x"), 8),
                self.session(os.path.join(self.wr, ".wt", "app"), 8)]
        _, text = self.clean()
        for d in kept:
            self.assertTrue(os.path.exists(d), d + text)


if __name__ == "__main__":
    unittest.main()
