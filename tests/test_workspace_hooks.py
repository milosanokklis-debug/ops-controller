"""Pushes from a prepared workspace are scanned by gitleaks (a fake one here: it fails on a marker word)."""
import os
import shutil
import subprocess
import unittest

from tests.fakes import git
from tests.test_workspace import Case, out

MARKER = "PLEASE-REFUSE-ME"
FAKE = """#!/bin/sh
[ "$2" = --help ] && exit 0
for a; do case $a in --log-opts=*) range=${a#--log-opts=} ;; esac; done
case $(git log -p "$range") in *%s*) exit 1 ;; esac
""" % MARKER


class HooksCase(Case):
    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.tmp.name, "bin")
        os.makedirs(self.bin)
        for tool in ("git", "bash", "sh"):
            os.symlink(shutil.which(tool), os.path.join(self.bin, tool))
        self.fake_gitleaks()

    def fake_gitleaks(self):
        path = os.path.join(self.bin, "gitleaks")
        with open(path, "w") as f:
            f.write(FAKE)
        os.chmod(path, 0o755)

    def prepare(self):
        return self.P(self.job(), "builder")[0]

    def commit(self, wt, text):
        with open(os.path.join(wt, "f.txt"), "a") as f:
            f.write(text + "\n")
        git(wt, "add", "f.txt")
        git(wt, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "-m", "change")
        return out(wt, "rev-parse", "HEAD")

    def push(self, wt):
        return subprocess.run(["git", "push", "-q", "origin", "HEAD"], cwd=wt, capture_output=True, text=True,
                              env=dict(os.environ, PATH=self.bin))

    def remote_tip(self):
        return out(self.origin, "for-each-ref", "--format=%(objectname)", "refs/heads/ops/j1")

    def test_step2_a_clean_commit_pushes(self):
        wt = self.prepare()
        sha = self.commit(wt, "fine")
        p = self.push(wt)
        self.assertEqual((p.returncode, self.remote_tip()), (0, sha), p.stderr)

    def test_step2_a_finding_on_a_new_branch_is_refused(self):
        wt = self.prepare()
        self.commit(wt, MARKER)
        self.commit(wt, "a later commit does not hide it")
        p = self.push(wt)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self.remote_tip(), "", p.stderr)

    def test_step2_a_finding_on_an_existing_branch_is_refused(self):
        wt = self.prepare()
        clean = self.commit(wt, "fine")
        self.assertEqual(self.push(wt).returncode, 0)
        self.commit(wt, MARKER)
        p = self.push(wt)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self.remote_tip(), clean, p.stderr)

    def test_step2_without_gitleaks_the_push_is_refused(self):
        wt = self.prepare()
        self.commit(wt, "fine")
        os.remove(os.path.join(self.bin, "gitleaks"))
        p = self.push(wt)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("gitleaks is not installed", p.stderr)
        self.assertEqual(self.remote_tip(), "")

    def test_step2_with_a_too_old_gitleaks_the_push_is_refused(self):
        wt = self.prepare()
        self.commit(wt, "fine")
        with open(os.path.join(self.bin, "gitleaks"), "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        p = self.push(wt)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("too old", p.stderr)
        self.assertEqual(self.remote_tip(), "")

    def test_step2_a_clone_with_its_own_hooks_keeps_them(self):
        self.prepare()
        clone = os.path.join(self.root, "app")
        git(clone, "config", "core.hooksPath", ".githooks")
        self.prepare()
        self.assertEqual(out(clone, "config", "--local", "core.hooksPath"), ".githooks")

    def test_step2_a_moved_installs_hooks_dir_is_replaced(self):
        self.prepare()
        clone = os.path.join(self.root, "app")
        now = out(clone, "config", "--local", "core.hooksPath")
        git(clone, "config", "core.hooksPath", "/old/install/opsctl/hooks")
        self.prepare()
        self.assertEqual(out(clone, "config", "--local", "core.hooksPath"), now)

    def test_step2_devops_reusing_an_older_worktree_turns_the_scan_on(self):
        self.prepare()
        clone = os.path.join(self.root, "app")
        now = out(clone, "config", "--local", "core.hooksPath")
        git(clone, "config", "--unset", "core.hooksPath")
        self.P(self.job(), "devops")
        self.assertEqual(out(clone, "config", "--local", "core.hooksPath"), now)


if __name__ == "__main__":
    unittest.main()
