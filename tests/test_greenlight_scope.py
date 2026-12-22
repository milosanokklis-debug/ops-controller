"""The CI gitleaks job scans main and the PR's own commits, not every fetched branch."""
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


if __name__ == "__main__":
    unittest.main()
