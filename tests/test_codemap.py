"""opsctl/codemap.py: a hub repo's codebase map is built when a worktree is prepared and refreshed after an update,
with a fake CodeGraph in a temp home; git runs for real."""
import os
import subprocess
import time
import unittest
from unittest import mock

from tests import test_updater, test_workspace
from tests.fakes import git

try:
    from opsctl import codemap
except ImportError:  # red: the module does not exist yet
    codemap = None

HUB = "milosanokklis-debug/ops-hub"
FAKE = """#!/bin/sh
echo "$PWD $*" >> "$HOME/calls"
env > "$HOME/env"
case "$(cat "$HOME/mode" 2>/dev/null)" in
  fail) exit 3;;
  hang) sleep 300 & echo $! > "$HOME/child"; wait;;
esac
mkdir -p .codegraph && git ls-files > .codegraph/codegraph.db
"""


def install_fake(home):
    path = os.path.join(home, ".local", "bin", "codegraph")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(FAKE)
    os.chmod(path, 0o755)


def set_mode(home, mode):
    with open(os.path.join(home, "mode"), "w") as f:
        f.write(mode)


def calls(home):
    try:
        with open(os.path.join(home, "calls")) as f:
            return f.read().splitlines()
    except FileNotFoundError:
        return []


def mapped(path):
    """The files the map in path lists; None without a map."""
    try:
        with open(os.path.join(path, ".codegraph", "codegraph.db")) as f:
            return f.read().split()
    except FileNotFoundError:
        return None


def status(path):
    return subprocess.run(["git", "status", "--porcelain"], cwd=path, check=True, capture_output=True, text=True).stdout


def gone(pid):
    """True once pid has ended (a zombie counts: nobody reaps orphans in some containers)."""
    for _ in range(50):
        try:
            with open("/proc/%s/stat" % pid) as f:
                if f.read().rsplit(")", 1)[1].split()[0] == "Z":
                    return True
        except FileNotFoundError:
            return True
        time.sleep(0.1)
    return False


class PreparedWorktreeTest(test_workspace.Case):
    def setUp(self):
        super().setUp()
        self.assertIsNotNone(codemap, "opsctl.codemap is missing")
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(self.home)
        install_fake(self.home)
        self.P.env["HOME"] = self.home
        self.commit("a.py")
        for slug in (HUB, "me/other"):
            bare = os.path.join(self.tmp.name, "origin", slug + ".git")
            os.makedirs(os.path.dirname(bare), exist_ok=True)
            git(self.tmp.name, "clone", "-q", "--bare", self.seed, bare)

    def commit(self, name):
        with open(os.path.join(self.seed, name), "w") as f:
            f.write("x\n")
        git(self.seed, "add", name)
        git(self.seed, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "-m", name)

    def prepare(self, repo=HUB, jid="j1"):
        return self.P(self.job(id=jid, repo=repo), "builder")[0]

    def test_a_new_worktree_has_a_map_and_a_clean_status(self):
        wt = self.prepare()
        self.assertEqual((mapped(wt), status(wt)), (["a.py"], ""))
        self.assertIn("init --local-only", calls(self.home)[0])

    def test_the_tool_never_sees_the_jobs_github_token(self):
        self.prepare()
        with open(os.path.join(self.home, "env")) as f:
            self.assertNotIn("ghp_mapped", f.read())

    def test_a_resumed_worktree_is_refreshed_and_excluded_once(self):
        wt = self.prepare()
        self.prepare()
        self.assertEqual([c.split()[1] for c in calls(self.home)], ["init", "sync"])
        with open(os.path.join(self.root, "ops-hub", ".git", "info", "exclude")) as f:
            self.assertEqual(f.read().split().count("/.codegraph/"), 1)
        self.assertEqual(status(wt), "")

    def test_a_repo_outside_the_hub_gets_no_map(self):
        self.assertIsNone(mapped(self.prepare("me/other")))
        self.assertEqual(calls(self.home), [])

    def test_no_installed_tool_is_no_map_and_no_message(self):
        os.remove(os.path.join(self.home, ".local", "bin", "codegraph"))
        with mock.patch("sys.stderr") as err:
            self.assertIsNone(mapped(self.prepare()))
        err.write.assert_not_called()

    def test_a_failing_tool_leaves_the_job_prepared_and_drops_the_old_map(self):
        wt = self.prepare()
        set_mode(self.home, "fail")
        with mock.patch("sys.stderr") as err:
            self.assertEqual(self.prepare(), wt)
        self.assertIn("exit status 3", "".join(c.args[0] for c in err.write.call_args_list))
        self.assertEqual((mapped(wt), status(wt)), (None, ""))

    def test_a_hanging_tool_is_ended_with_its_children(self):
        set_mode(self.home, "hang")
        with mock.patch.object(codemap, "TIMEOUT", 1), mock.patch("sys.stderr"):
            wt = self.prepare()
        self.assertTrue(os.path.isdir(wt))
        with open(os.path.join(self.home, "child")) as f:
            self.assertTrue(gone(f.read().strip()))

    def test_the_repo_lock_is_free_while_the_map_is_built(self):
        held = []
        real = codemap.refresh

        def refresh(path, slug, env):
            with self.P._repo_lock(os.path.join(self.root, ".wt"), "ops-hub"):
                held.append(path)
            return real(path, slug, env)
        with mock.patch.object(codemap, "refresh", refresh), mock.patch("opsctl.workspace.LOCK_WAIT", 1):
            self.prepare()
        self.assertEqual(len(held), 1)


class UpdatePassTest(test_updater.Case):
    def setUp(self):
        super().setUp()
        self.assertIsNotNone(codemap, "opsctl.codemap is missing")
        install_fake(self.home)
        self.slug(self.repos["personal-planner"], "milosanokklis-debug/personal-planner")

    def slug(self, path, slug):
        bare = test_updater.git(path, "remote", "get-url", "origin")
        url = "https://github.com/%s.git" % slug
        test_updater.git(path, "config", "remote.origin.url", url)
        test_updater.git(path, "config", "url.%s.insteadOf" % bare, url)

    def test_a_fast_forwarded_hub_checkout_is_refreshed_and_stays_clean(self):
        web = self.repos["personal-planner"]
        self.advance("personal-planner", paths=["one.py"])
        self.advance("tool")
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual((mapped(web), status(web)), (["README", "one.py"], ""))
        self.advance("personal-planner", paths=["two.py"])
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual((mapped(web), status(web)), (["README", "one.py", "two.py"], ""))
        self.assertEqual([c.split()[1] for c in calls(self.home)], ["init", "sync"])
        self.assertIsNone(mapped(self.repos["tool"]))

    def test_an_unmoved_checkout_costs_nothing(self):
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual(calls(self.home), [])

    def test_a_failing_tool_leaves_the_pass_ok_and_is_named_in_its_log(self):
        set_mode(self.home, "fail")
        self.advance("personal-planner")
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual(self.result()["status"], "ok")
        self.assertEqual((self.hub.board, self.hub.flags), ([], []))
        self.assertIn("exit status 3", self.out.getvalue())

    def test_another_instances_checkout_is_refreshed_too(self):
        cfg = os.path.join(self.home, ".config", "opsctl-hub", "opsctl")
        os.makedirs(cfg)
        with open(os.path.join(cfg, "settings.json"), "w") as f:
            f.write('{"lane": "hub"}')
        path = self.make_repo("ops-hub", os.path.join(self.home, "code-hub", "ops-hub"))
        self.slug(path, HUB)
        self.advance("ops-hub", paths=["one.py"])
        test_updater.LiveCheckoutTest.wants(self, "opsctl-listen@hub.service")
        self.run.active["opsctl-listen@hub.service"] = True
        self.go()
        self.assertEqual((mapped(path), status(path)), (["README", "one.py"], ""), self.out.getvalue())


class HubNeverCalledTest(unittest.TestCase):
    def test_the_helper_has_no_hub_client(self):
        self.assertIsNotNone(codemap, "opsctl.codemap is missing")
        self.assertEqual([n for n in ("hub", "HubError", "Hub", "urllib") if hasattr(codemap, n)], [])
