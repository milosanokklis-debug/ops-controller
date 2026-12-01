"""Parallel builds, step 3: worktree setup on one shared clone is serialized per repo (clone, fetch and worktree add
run under a per-repo lock), each job keeps its own worktree, other repos are not held, and git lock contention from
a Builder's own git in its worktree is retried. Real git on local bare repos; no network."""
import os
import subprocess
import threading
import time
import unittest

from opsctl import workspace
from tests.fakes import git
from tests.test_workspace import Case, out


class LockCase(Case):
    def setUp(self):
        super().setUp()
        r = self.tmp.name
        site = os.path.join(r, "origin", "me", "site.git")
        git(r, "clone", "-q", "--bare", self.seed, site)
        self.real = self.P.run

    def in_threads(self, jobs):
        """Prepare each job from its own thread, all at once; [(job id, cwd or the exception)]."""
        start, results = threading.Barrier(len(jobs)), {}

        def work(j):
            start.wait(5)
            try:
                results[j["id"]] = self.P(j, "builder")[0]
            except Exception as e:  # noqa: BLE001  # collected, asserted below
                results[j["id"]] = e

        ts = [threading.Thread(target=work, args=(j,)) for j in jobs]
        for t in ts:
            t.start()
        for t in ts:
            t.join(60)
        return results


class ConcurrentTest(LockCase):
    def test_AC_3_1_four_jobs_on_one_fresh_repo_at_once(self):
        jobs = [self.job(id="j%d" % i) for i in range(4)]
        got = self.in_threads(jobs)
        errors = {k: v for k, v in got.items() if isinstance(v, Exception)}
        self.assertEqual(errors, {})
        for j in jobs:
            wt = os.path.join(self.root, ".wt", "app", j["id"])
            self.assertEqual(got[j["id"]], wt)
            self.assertEqual(out(wt, "rev-parse", "--abbrev-ref", "HEAD"), "ops/%s" % j["id"])
        self.assertEqual(sorted(n for n in os.listdir(self.root) if not n.startswith(".")), ["app"])

    def test_AC_3_2_git_on_one_clone_never_overlaps(self):
        clone = os.path.join(self.root, "app")
        live, peak, guard = [0], [0], threading.Lock()

        def run(argv, **kw):
            mine = kw.get("cwd") == clone or clone in argv
            if mine:
                with guard:
                    live[0] += 1
                    peak[0] = max(peak[0], live[0])
                time.sleep(0.05)
            try:
                return self.real(argv, **kw)
            finally:
                if mine:
                    with guard:
                        live[0] -= 1

        self.P.run = run
        got = self.in_threads([self.job(id="j1"), self.job(id="j2")])
        self.assertEqual({k: v for k, v in got.items() if isinstance(v, Exception)}, {})
        self.assertEqual(peak[0], 1)

    def test_AC_3_2_other_repos_are_not_held_by_the_lock(self):
        both = threading.Barrier(2)
        met = []

        def run(argv, **kw):
            if argv[:2] == ["git", "clone"]:
                try:
                    both.wait(5)  # each repo's clone waits for the other's: a shared lock would never meet
                    met.append(argv[-1])
                except threading.BrokenBarrierError:
                    pass
            return self.real(argv, **kw)

        self.P.run = run
        got = self.in_threads([self.job(id="j1"), self.job(id="j2", repo="me/site")])
        self.assertEqual({k: v for k, v in got.items() if isinstance(v, Exception)}, {})
        self.assertEqual(len(met), 2)

    def test_AC_3_2_the_lock_lives_beside_the_worktrees(self):
        self.P(self.job(), "builder")
        self.assertTrue(os.path.isfile(os.path.join(self.root, ".wt", ".locks", "app")))


class RetryTest(LockCase):
    def flaky(self, stderr, times=1):
        calls = []

        def run(argv, **kw):
            if argv[:2] == ["git", "fetch"]:
                calls.append(argv)
                if len(calls) <= times:
                    return subprocess.CompletedProcess(argv, 1, "", stderr)
            return self.real(argv, **kw)

        return calls, run

    def test_AC_3_3_a_locked_ref_is_retried(self):
        self.P(self.job(id="j1"), "builder")  # the clone exists: the next job fetches
        calls, self.P.run = self.flaky("error: cannot lock ref 'refs/remotes/origin/main': Unable to create "
                                       "'/x/.git/refs/remotes/origin/main.lock': File exists.")
        slept = []
        self.P.sleep = slept.append
        cwd, _ = self.P(self.job(id="j2"), "builder")
        self.assertEqual(cwd, os.path.join(self.root, ".wt", "app", "j2"))
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(slept), 1)

    def test_AC_3_3_other_git_errors_are_not_retried(self):
        self.P(self.job(id="j1"), "builder")
        calls, self.P.run = self.flaky("fatal: could not read from remote repository", times=5)
        self.P.sleep = lambda s: None
        with self.assertRaises(workspace.WorkspaceError):
            self.P(self.job(id="j2"), "builder")
        self.assertEqual(len(calls), 1)

    def test_AC_3_3_retries_give_up(self):
        self.P(self.job(id="j1"), "builder")
        calls, self.P.run = self.flaky("fatal: Unable to create '/x/.git/index.lock': File exists.", times=50)
        self.P.sleep = lambda s: None
        with self.assertRaises(workspace.WorkspaceError):
            self.P(self.job(id="j2"), "builder")
        self.assertLess(len(calls), 10)
        self.assertGreater(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
