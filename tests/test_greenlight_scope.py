"""The CI gitleaks job scans main and the PR's own commits, not every fetched branch. CI runs on ready PRs only."""
import os
import re
import shlex
import subprocess
import unittest

from tests.fakes import git, tmpdir

WORKFLOW = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        ".github", "workflows", "greenlight.yml")


class GreenlightScopeTest(unittest.TestCase):
    def test_step1_scan_lists_main_and_pr_commits_only(self):
        with open(WORKFLOW) as f:
            line = next(x for x in f if "gitleaks git" in x)
        opts = [a.split("=", 1)[1] for a in shlex.split(line) if a.startswith("--log-opts=")]
        self.assertTrue(opts, "the gitleaks step has no --log-opts, so it scans every fetched branch")
        with tmpdir() as repo:
            def commit(msg):
                git(repo, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", msg)

            git(repo, "init", "-q", "-b", "main")
            commit("base")
            for branch in ("pr", "other"):
                git(repo, "checkout", "-q", "-b", branch, "main")
                commit(branch)
            git(repo, "checkout", "-q", "main")
            commit("main-moves")
            git(repo, "checkout", "-q", "--detach", "main")
            git(repo, "-c", "user.email=a@b", "-c", "user.name=a", "merge", "-q", "--no-ff", "-m", "merge-pr", "pr")
            listed = subprocess.run(["git", "log", "--format=%s", *shlex.split(opts[0])], cwd=repo,
                                    capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(sorted(listed), ["base", "main-moves", "merge-pr", "pr"])


class ReadyOnlyTest(unittest.TestCase):
    """No job runs on a draft, a skipped job never takes the name of a required check, a newer push cancels the older
    run of its PR and main's runs are never cancelled."""

    def setUp(self):
        with open(WORKFLOW) as f:
            self.head, jobs = f.read().split("\njobs:\n", 1)
        parts = re.split(r"(?m)^  (\w+):\n", jobs)
        self.jobs = dict(zip(parts[1::2], parts[2::2]))

    def test_175f4879_the_workflow_listens_for_a_pr_that_becomes_ready(self):
        self.assertRegex(self.head, r"(?m)^  pull_request:\n    types: \[opened, reopened, synchronize, ready_for_review\]$")
        self.assertRegex(self.head, r"(?m)^  push:\n    branches: \[main, master\]$")

    def test_175f4879_no_job_runs_on_a_draft(self):
        self.assertEqual(sorted(self.jobs), ["gitleaks", "verify"])
        for name, job in self.jobs.items():
            self.assertRegex(job, r"(?m)^    if: \$\{\{ !github\.event\.pull_request\.draft \}\}$", name)

    def test_175f4879_a_skipped_job_does_not_take_a_required_name(self):
        for name, job in self.jobs.items():  # GitHub expands the matrix only in a job that runs
            self.assertRegex(job, r"(?m)^    name: \$\{\{ matrix\.check \}\}$", name)
            self.assertRegex(job, r"(?m)^        check: \[%s\]$" % name)

    def test_175f4879_a_newer_push_cancels_the_older_run_of_its_pr_only(self):
        self.assertIn("group: greenlight-${{ github.event.pull_request.number || github.sha }}", self.head)
        self.assertIn("cancel-in-progress: ${{ github.event_name == 'pull_request' }}", self.head)


if __name__ == "__main__":
    unittest.main()
