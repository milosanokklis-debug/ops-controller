"""hub-lane-controller step 7: each instance's clean stays inside its own work root, state dir and session folders."""
import io
import os
import subprocess
import time
import unittest
from unittest import mock

from opsctl import cleaner, instance
from tests.fakes import git, tmpdir
from tests.memhub3 import World

DAY = 86400


def commit(cwd, msg):
    subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", msg],
                   cwd=cwd, check=True, capture_output=True)


def snapshot(top):
    out = {}
    for d, dirs, files in os.walk(top):
        out[d] = sorted(dirs + files)
        for n in files:
            p = os.path.join(d, n)
            if not os.path.islink(p):
                with open(p, "rb") as f:
                    out[p] = f.read()
    return out


class CleanerInstanceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.h = self.tmp.name
        seed = os.path.join(self.h, "seed")
        os.makedirs(seed)
        git(seed, "init", "-q", "-b", "main")
        commit(seed, "init")
        self.origin = os.path.join(self.h, "origin.git")
        git(self.h, "clone", "-q", "--bare", seed, self.origin)
        self.projects = os.path.join(self.h, ".claude", "projects")
        self.items = {}
        for root, jid in (("code", "jp"), ("code-hub", "jh")):
            self.items[root] = self.job(os.path.join(self.h, root), jid)
        self.legacy = os.path.join(self.h, ".local", "share", "opsctl", "work")
        self.items["legacy"] = self.job(os.path.join(self.legacy, "me"), "jl", wt_root=os.path.join(self.legacy, "me", ".wt"))
        self.w = World(now=time.time())

    def job(self, root, jid, wt_root=None):
        """A managed clone with a merged job worktree and its old Claude session folder."""
        clone = os.path.join(root, "app")
        git(self.h, "clone", "-q", self.origin, clone)
        git(clone, "config", "opsctl.managed", "true")
        wt = os.path.join(wt_root or os.path.join(root, ".wt"), "app", jid)
        os.makedirs(os.path.dirname(wt), exist_ok=True)
        git(clone, "worktree", "add", "-q", "-b", "ops/" + jid, wt, "origin/main")
        commit(wt, "work " + jid)
        git(wt, "push", "-q", "origin", "HEAD:main")
        git(clone, "fetch", "-q", "origin")
        sess = os.path.join(self.projects, cleaner.session_dir_name(wt))
        os.makedirs(sess)
        with open(os.path.join(sess, "s.jsonl"), "w") as f:
            f.write("{}")
        old = time.time() - 8 * DAY
        os.utime(os.path.join(sess, "s.jsonl"), (old, old))
        os.utime(sess, (old, old))
        return wt, sess

    def clean(self, lane, **env):
        env = dict({"HOME": self.h, "PATH": os.environ["PATH"]}, **env)
        instance.apply(env)
        out = io.StringIO()
        with mock.patch("opsctl.hub.CliHub", lambda **kw: self.w.device("d-" + lane, lane)):
            cleaner.main(env, out=out)
        return out.getvalue()

    def gone(self, key):
        return [not os.path.exists(p) for p in self.items[key]]

    def test_hub_clean_touches_only_code_hub(self):
        before = {k: snapshot(os.path.join(self.h, k)) for k in ("code", ".local/share")}
        self.clean("hub", OPSCTL_INSTANCE="hub")
        self.assertEqual(self.gone("code-hub"), [True, True])
        self.assertEqual(self.gone("code"), [False, False])
        self.assertEqual(self.gone("legacy"), [False, False])
        self.assertEqual({k: snapshot(os.path.join(self.h, k)) for k in ("code", ".local/share")}, before)

    def test_personal_clean_leaves_code_hub(self):
        before = snapshot(os.path.join(self.h, "code-hub"))
        self.clean("personal")
        self.assertEqual(self.gone("code"), [True, True])
        self.assertEqual(self.gone("legacy"), [True, True])
        self.assertEqual(self.gone("code-hub"), [False, False])
        self.assertEqual(snapshot(os.path.join(self.h, "code-hub")), before)

    def test_a_worktree_link_out_of_the_root_is_skipped(self):
        """A session folder that resolves outside the projects dir is never removed (realpath check)."""
        outside = os.path.join(self.h, "elsewhere")
        os.makedirs(outside)
        wt, sess = self.items["code-hub"]
        for n in os.listdir(sess):
            os.remove(os.path.join(sess, n))
        os.rmdir(sess)
        os.symlink(outside, sess)
        with open(os.path.join(outside, "keep"), "w") as f:
            f.write("x")
        old = time.time() - 8 * DAY
        os.utime(outside, (old, old))
        os.utime(os.path.join(outside, "keep"), (old, old))
        said = self.clean("hub", OPSCTL_INSTANCE="hub")
        self.assertTrue(os.path.exists(os.path.join(outside, "keep")))
        self.assertIn("outside", said)
        self.assertTrue(os.path.islink(sess))


if __name__ == "__main__":
    unittest.main()
