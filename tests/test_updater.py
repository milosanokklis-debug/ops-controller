"""opsctl/updater.py: the update pass on real temp git repos (bare origins), with fake systemctl, docker, installers
and hub. Every non-git command goes through FakeRun and is logged; git runs for real."""
import builtins
import io
import json
import os
import subprocess
import unittest
from unittest import mock

from opsctl import state, updater
from opsctl.hub import HubError
from tests.fakes import tmpdir

GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
T0 = 1795640000


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=GIT_ENV, check=True, capture_output=True,
                          text=True).stdout.strip()


class FakeRun:
    """systemctl, docker, the installers and bin/opsctl; git is run for real."""

    def __init__(self):
        self.log = []
        self.envs = []  # (argv, env) of each non-git command
        self.active = {"opsctl-listen.service": True, "ops-pc-concierge.service": True}
        self.units = {"opsctl-listen.service", "ops-pc-concierge.service"}
        self.container = None  # {"image": id, "name": ref, "status": "running", "health": ""}
        self.rc = {}  # argv prefix (tuple) -> rc
        self.after_build = None  # called after docker compose up --build
        self.hook = None  # called with argv before each non-git command
        self.show = {}  # systemctl --user show -p <prop>: value (absent: empty, which reads as unknown)

    def __call__(self, argv, cwd=None, env=None, **kw):
        argv = list(argv)
        if argv[0] == "git":
            return subprocess.run(argv, cwd=cwd, env=dict(env or {}, **{k: GIT_ENV[k] for k in GIT_ENV
                                                                       if k.startswith("GIT_")}), **kw)
        self.log.append((argv, cwd))
        self.envs.append((argv, dict(env or {})))
        if self.hook:
            self.hook(argv)
        out, rc = "", 0
        for k, v in self.rc.items():
            if tuple(argv[:len(k)]) == k:
                rc = v
        if argv[0] == "systemctl":
            a = argv[2:]
            if a[0] == "is-active":
                up = self.active.get(a[1], False)
                out, rc = ("active", 0) if up else ("inactive", 3)
            elif a[0] == "cat":
                rc = 0 if a[1] in self.units else 1
            elif a[0] == "start" and rc == 0:
                self.active[a[1]] = True
            elif a[0] == "show":
                out = self.show.get(a[2], "")
        elif argv[0] == "docker":
            c = self.container
            if argv[1] == "inspect":
                if not c:
                    return subprocess.CompletedProcess(argv, 1, "", "No such object")
                fmt = argv[3]
                out = {"{{.Image}}": c["image"], "{{.Config.Image}}": c["name"]}.get(
                    fmt, "%s|%s" % (c["status"], c["health"]))
            elif argv[1:3] == ["compose", "up"] and "--build" in argv and self.after_build:
                self.after_build()
        return subprocess.CompletedProcess(argv, rc, out, "")

    def cmds(self):
        return [a for a, _ in self.log]


class FakeHub:
    def __init__(self):
        self.jobs_list, self.sent, self.board, self.flags = [], [], [], []
        self.notice_jobs, self.cleared, self.create_error = [], [], None
        self.cancelled = []
        self.down = False

    def jobs(self, open_only=False, state=None):
        if self.down:
            raise HubError("hub unreachable")
        return [j for j in self.jobs_list if state is None or j.get("state") == state]

    def command_result(self, cid, res):
        self.sent.append(("command", cid, res))
        return None

    def post_update(self, res):
        self.sent.append(("update", None, res))
        return True

    def create_job(self, body):
        if self.create_error:
            raise self.create_error
        (self.notice_jobs if body["title"].startswith("update notices") else self.board).append(body)
        return {"id": "b%d" % (len(self.board) + len(self.notice_jobs))}

    def clear_flag(self, jid, kind):
        self.cleared.append((jid, kind))

    def cancel_job(self, jid, note=None):
        self.cancelled.append((jid, note))

    def set_flag(self, jid, kind, reason):
        self.flags.append((jid, kind, reason))


class Clock:
    def __init__(self):
        self.t = T0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        t = self.tmp.name
        self.home = os.path.join(t, "home")
        self.code = os.path.join(self.home, "code")
        self.origins = os.path.join(t, "origins")
        self.sd = os.path.join(t, "state")
        os.makedirs(self.code)
        os.makedirs(self.sd)
        self.repos = {}
        for name in ("ops-controller", "ops-qol-agents", "personal-planner", "tool"):
            self.repos[name] = self.make_repo(name, os.path.join(self.code, name))
        self.wt = self.make_repo("wtrepo", os.path.join(self.code, ".wt", "ops-controller", "job1"))
        cfg = os.path.join(self.home, ".config", "ops-qol-agents")
        os.makedirs(cfg)
        with open(os.path.join(cfg, "config.json"), "w") as f:
            json.dump({"lane": "personal", "concierge_host": "concierge.example.com"}, f)
        self.run = FakeRun()
        self.hub = FakeHub()
        self.clock = Clock()
        self.out = io.StringIO()

    def tearDown(self):
        self.tmp.cleanup()

    def make_repo(self, name, path):
        bare = os.path.join(self.origins, name + ".git")
        os.makedirs(bare, exist_ok=True)
        git(bare, "init", "-q", "--bare", "-b", "main")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        git(self.origins, "clone", "-q", bare, path)
        with open(os.path.join(path, "README"), "w") as f:
            f.write(name + "\n")
        git(path, "add", "README")
        git(path, "commit", "-qm", "init")
        git(path, "push", "-q", "origin", "main")
        git(path, "remote", "set-head", "origin", "main")
        return path

    def advance(self, name, n=1, paths=None):
        """A new commit on origin's main (made from a scratch clone); paths: the files it changes (default f0..)."""
        scratch = os.path.join(self.tmp.name, "scratch-" + name)
        if not os.path.isdir(scratch):
            git(self.origins, "clone", "-q", os.path.join(self.origins, name + ".git"), scratch)
        git(scratch, "pull", "-q", "--ff-only")
        for i in range(n):
            for rel in paths or ["f%d" % i]:
                os.makedirs(os.path.dirname(os.path.join(scratch, rel)), exist_ok=True)
                with open(os.path.join(scratch, rel), "a") as f:
                    f.write("x\n")
            git(scratch, "add", "-A")
            git(scratch, "commit", "-qm", "change")
        git(scratch, "push", "-q", "origin", "main")
        return git(scratch, "rev-parse", "HEAD")

    def head(self, name):
        return git(self.repos[name], "rev-parse", "HEAD")

    def make(self, **kw):
        args = dict(hub=self.hub, state_dir=self.sd, here=self.repos["ops-controller"], work_root=self.code,
                    lane="personal", device="me@pc", home=self.home, run=self.run, now=self.clock.now,
                    sleep=self.clock.sleep, env={"PATH": os.environ["PATH"], "HOME": self.home}, out=self.out)
        args.update(kw)
        return updater.Updater(**args)

    def go(self, **kw):
        return updater.run(self.make(**kw))

    def result(self):
        with open(updater.last_file(self.sd)) as f:
            return json.load(f)

    def by_name(self, res):
        return {r["name"]: r for r in res["repos"]}

    def line(self):
        """The pass's last completed or failed line in its log."""
        return [x[len("update: "):] for x in self.out.getvalue().splitlines() if x.startswith("update: Kit update ")][-1]


class SignificanceTest(Case):
    DOCS = ["README.md", "tests/x.py"]

    def test_classify_docs_and_tests_are_not_significant(self):
        for paths in (self.DOCS, ["docs/a.txt", "docs/x/y.md", "LICENSE", "CHANGELOG.md", "CONTRIBUTING.md"],
                      ["test/setup.test.ts"], ["packages/client/test/cli.test.ts", "packages/client/README.md"], []):
            self.assertEqual(updater.classify(paths), {"significant": False, "targets": []}, paths)

    def test_classify_code_config_and_unknown_paths_are_significant(self):
        for paths in (["opsctl/x.py"], ["weird"], ["README.md", "setup.sh"], ["scripts/x.sh"],
                      ["scripts/x.sh", "packages/client/test/cli.test.ts", "packages/client/README.md"]):
            c = updater.classify(paths)
            self.assertTrue(c["significant"], paths)
            self.assertEqual(c["targets"], ["install"], paths)

    def test_classify_a_markdown_file_an_installer_ships_is_significant(self):
        for paths in (["agents/builder.md"], ["skills/x/SKILL.md"], ["plugins/kit-code/skills/dev-loop/SKILL.md"],
                      ["plugins/kit-code/agents/reviewer.md"], ["scholarships/criteria.md"], ["sub/notes.md"]):
            self.assertEqual(updater.classify(paths), {"significant": True, "targets": ["install"]}, paths)

    def test_a_controller_move_changing_only_an_agent_definition_runs_setup(self):
        self.advance("ops-controller", paths=["agents/x.md"])
        self.go()  # no live listener here: the check after setup fails and rolls back, which is not under test
        opsctl = os.path.join(self.repos["ops-controller"], "bin", "opsctl")
        self.assertIn([opsctl, "setup", "--lane", "personal", "--no-pull"], self.run.cmds())
        self.assertNotIn("docs/tests only", self.result()["summary"])

    def test_classify_names_the_hub_worker_target(self):
        for paths in (["src/index.ts"], ["wrangler.toml"], ["package.json"], ["package-lock.json"],
                      ["migrations/0001_x.sql"], ["packages/client/src/sign.ts"], ["tsconfig.json"],
                      ["src/app/api/x/test/route.ts"], ["packages/client/src/test/x.ts"]):
            self.assertEqual(updater.classify(paths)["targets"], ["install", "worker"], paths)

    def test_docs_and_tests_only_move_installs_restarts_and_rebuilds_nothing(self):
        self.run.container = {"image": "sha256:aaa", "name": "planner:latest", "status": "running", "health": ""}
        heads = {n: self.advance(n, paths=self.DOCS) for n in ("ops-controller", "ops-qol-agents", "personal-planner")}
        self.assertEqual(self.go(), 0, self.out.getvalue())
        cmds = self.run.cmds()
        self.assertFalse([c for c in cmds if "setup" in c or c[0] == "./install.sh" or "try-restart" in c
                          or c[:3] == ["docker", "compose", "up"] or c[:2] == ["docker", "tag"]], cmds)
        for n in heads:
            self.assertEqual(self.head(n), heads[n])
        with open(updater.installed_file(self.sd)) as f:
            self.assertEqual(json.load(f), {updater.CONTROLLER: heads["ops-controller"],
                                            updater.AGENTS: heads["ops-qol-agents"],
                                            updater.PLANNER: heads["personal-planner"]})
        self.assertIn("docs/tests only", self.result()["summary"])
        self.assertEqual(self.result()["status"], "ok")

    def test_a_code_change_beside_docs_still_installs(self):
        self.advance("ops-qol-agents", paths=["README.md", "install.sh"])
        self.go()
        self.assertIn(["./install.sh", "--lane", "personal"], self.run.cmds())

    def test_a_failed_stamp_reruns_the_installer_after_a_docs_only_move(self):
        os.makedirs(updater.update_dir(self.sd), exist_ok=True)
        with open(updater.installed_file(self.sd), "w") as f:
            json.dump({updater.AGENTS: "failed"}, f)
        self.advance("ops-qol-agents", paths=self.DOCS)
        self.go()
        self.assertIn(["./install.sh", "--lane", "personal"], self.run.cmds())

    def test_force_installs_even_without_a_change(self):
        self.go(force=True)
        self.assertIn(["./install.sh", "--lane", "personal"], self.run.cmds())


class PullTest(Case):
    def test_a_marker_written_after_the_pass_read_it_survives_the_pass(self):
        merge = updater.Updater.merge

        def marker_meanwhile(u, r):
            merge(u, r)
            with open(updater.marker_file(self.sd), "w") as f:
                json.dump({"job_id": "j2", "repos": ["me/tool"], "merged_at": "x"}, f)
        with mock.patch.object(updater.Updater, "merge", marker_meanwhile):
            self.assertEqual(self.go(trigger="timer"), 0, self.out.getvalue())
        self.assertTrue(os.path.exists(updater.marker_file(self.sd)))

    def test_clean_repo_fast_forwards(self):
        new = self.advance("tool")
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual(self.head("tool"), new)
        r = self.by_name(self.result())
        self.assertEqual(r["tool"]["result"], "updated")
        self.assertEqual(r["tool"]["after"], new)
        self.assertEqual(r["ops-qol-agents"]["result"], "current")
        self.assertEqual(self.result()["status"], "ok")
        self.assertEqual([s[0] for s in self.hub.sent], ["update"])
        self.assertEqual(self.hub.board, [])
        # nothing moved that has an installer
        self.assertFalse([c for c in self.run.cmds() if "setup" in c or "./install.sh" in c])

    def test_multiple_merge_heads_in_fetch_head_still_fast_forwards(self):
        """Another git fetching in the same checkout during the pass (a Builder's workspace prepare, opsctl clean)
        adds its own for-merge line to FETCH_HEAD: `git pull` then sees two merge heads."""
        p = self.repos["tool"]
        git(p, "push", "-q", "origin", "main:other")
        new = self.advance("tool")
        upload = os.path.join(self.tmp.name, "upload-pack.sh")
        with open(upload, "w") as f:
            f.write("#!/bin/sh\nprintf '%s\\t\\tbranch other of x\\n' >> %s/.git/FETCH_HEAD\n"
                    "exec git-upload-pack \"$@\"\n" % (self.head("tool"), p))
        os.chmod(upload, 0o755)
        git(p, "config", "remote.origin.uploadpack", upload)
        self.go()
        r = self.by_name(self.result())["tool"]
        self.assertEqual((r["result"], r["detail"]), ("updated", ""))
        self.assertEqual(self.head("tool"), new)

    def test_diverged_repo_fails_the_pass_and_is_left_as_it_is(self):
        p = self.repos["tool"]
        self.advance("tool")
        with open(os.path.join(p, "local"), "w") as f:
            f.write("mine\n")
        git(p, "add", "local")
        git(p, "commit", "-qm", "local only")
        before = self.head("tool")
        self.assertEqual(self.go(), 1, self.out.getvalue())
        r = self.by_name(self.result())["tool"]
        self.assertEqual(r["result"], "failed")
        self.assertTrue(r["detail"].startswith("git merge --ff-only: "), r["detail"])
        self.assertEqual(self.result()["status"], "failed")
        self.assertEqual(self.head("tool"), before)
        self.assertEqual(git(p, "stash", "list"), "")

    def test_dirty_repo_is_skipped_and_reported(self):
        self.advance("tool")
        with open(os.path.join(self.repos["tool"], "README"), "a") as f:
            f.write("local edit\n")
        before = self.head("tool")
        self.assertEqual(self.go(), 0)
        self.assertEqual(self.head("tool"), before)
        res = self.result()
        self.assertEqual(self.by_name(res)["tool"]["result"], "skipped_dirty")
        self.assertEqual(res["status"], "partial")
        self.assertEqual(self.hub.board, [])  # the owner's work: the result names the path and the fix

    def test_board_lane_follows_the_updaters_lane(self):
        self.advance("ops-qol-agents")
        self.run.rc[("./install.sh",)] = 1
        self.go(lane="work")
        self.assertEqual(self.hub.board[0]["lane"], "work")

    def test_off_branch_repo_is_skipped(self):
        git(self.repos["tool"], "checkout", "-qb", "feature")
        self.advance("tool")
        self.go()
        self.assertEqual(self.by_name(self.result())["tool"]["result"], "skipped_branch")
        self.assertEqual(self.hub.board, [])
        self.assertIn("switch main", self.by_name(self.result())["tool"]["fix"])  # the fix, for the owner

    def devops_branch(self, branch="devops/x", merge=None):
        """tool on branch with two commits; merge ("squash" or "ff") lands them on origin's main, which moves on."""
        p = self.repos["tool"]
        git(p, "checkout", "-qb", branch)
        for n in ("a", "b"):
            with open(os.path.join(p, n), "w") as f:
                f.write(n + "\n")
            git(p, "add", n)
            git(p, "commit", "-qm", n)
        head = self.head("tool")
        if merge:
            self.merge_branch(branch, merge)
        return head

    def merge_branch(self, branch, how):
        git(self.repos["tool"], "push", "-q", "origin", branch)
        self.advance("tool", 0)
        scratch = os.path.join(self.tmp.name, "scratch-tool")
        git(scratch, "fetch", "-q")
        git(scratch, "merge", "-q", "--squash" if how == "squash" else "--ff-only", "origin/" + branch)
        if how == "squash":
            git(scratch, "commit", "-qm", "squashed")
        git(scratch, "push", "-q", "origin", "main")

    def branch(self, name="tool"):
        return git(self.repos[name], "rev-parse", "--abbrev-ref", "HEAD")

    def test_4373de1a_squash_merged_devops_branch_returns_to_main(self):
        main = self.head("tool")
        head = self.devops_branch(merge="squash")
        new = self.advance("tool")
        self.assertEqual(self.go(), 0, self.out.getvalue())
        r = self.by_name(self.result())["tool"]
        self.assertEqual((self.branch(), self.head("tool")), ("main", new))
        self.assertEqual((r["result"], r["before"], r["after"]), ("updated", main, new))
        self.assertEqual(r["detail"], "returned from devops/x to main")
        self.assertEqual(git(self.repos["tool"], "rev-parse", "devops/x"), head)
        self.assertEqual(self.hub.board, [])

    def test_4373de1a_ancestor_devops_branch_returns_to_main(self):
        self.devops_branch(merge="ff")
        new = self.advance("tool")
        self.go()
        self.assertEqual((self.branch(), self.head("tool")), ("main", new))

    def assert_left(self, head, branch="devops/x", result="skipped_branch"):
        self.assertEqual((self.branch(), self.head("tool")), (branch, head))
        self.assertEqual(self.by_name(self.result())["tool"]["result"], result)

    def test_4373de1a_unmerged_devops_branch_is_left(self):
        head = self.devops_branch()
        self.advance("tool")
        self.go()
        self.assert_left(head)
        r = self.by_name(self.result())["tool"]
        self.assertEqual(r["detail"], "on devops/x, not the default branch main: not merged into origin/main")
        self.assertEqual(r["fix"], "git -C %s switch main" % self.repos["tool"])

    def test_4373de1a_dirty_merged_devops_branch_is_left(self):
        head = self.devops_branch(merge="squash")
        with open(os.path.join(self.repos["tool"], "README"), "a") as f:
            f.write("local edit\n")
        self.go()
        self.assert_left(head, result="skipped_dirty")

    def test_4373de1a_merged_owner_branch_is_left(self):
        head = self.devops_branch("feature", merge="squash")
        self.go()
        self.assert_left(head, "feature")

    def test_4373de1a_dry_run_switches_nothing(self):
        head = self.devops_branch(merge="squash")
        self.go(dry=True)
        self.assertEqual((self.branch(), self.head("tool")), ("devops/x", head))
        self.assertIn("would check devops/x", self.out.getvalue())

    def test_4373de1a_a_failed_switch_leaves_the_branch(self):
        head = self.devops_branch(merge="squash")
        git(self.repos["tool"], "worktree", "add", "-q", os.path.join(self.tmp.name, "other"), "main")
        self.go()
        self.assert_left(head)
        self.assertIn("git switch failed: ", self.by_name(self.result())["tool"]["detail"])

    def test_4373de1a_unmerged_devops_branch_gets_one_board_job_until_merged(self):
        self.devops_branch()
        git(self.repos["ops-qol-agents"], "checkout", "-qb", "feature")
        self.advance("tool")
        self.go()
        self.assertEqual(len(self.hub.board), 1)
        job = self.hub.board[0]
        item, _, owners = job["prompt"].partition("\n- the owner's to fix: ")
        self.assertIn("%s skipped_branch: on devops/x" % self.repos["tool"], item)
        self.assertIn(self.repos["ops-qol-agents"], owners)
        self.assertNotIn(self.repos["tool"], owners)
        self.assertEqual([f[:2] for f in self.hub.flags], [("b1", "devops")])
        self.merge_branch("devops/x", "squash")
        self.go()
        self.assertEqual(self.branch(), "main")
        self.assertEqual([c[0] for c in self.hub.cancelled], ["b1"])
        self.assertEqual(len(self.hub.board), 1)

    def test_wt_is_never_touched(self):
        before = git(self.wt, "rev-parse", "HEAD")
        self.advance("wtrepo")
        self.go()
        self.assertEqual(git(self.wt, "rev-parse", "HEAD"), before)
        self.assertNotIn(".wt", json.dumps(self.result()))

    def test_ops_pc_agents_moved_runs_installer_and_restart(self):
        self.advance("ops-qol-agents")
        self.assertEqual(self.go(), 0, self.out.getvalue())
        cmds = self.run.log
        self.assertIn((["./install.sh", "--lane", "personal"], self.repos["ops-qol-agents"]), cmds)
        self.assertIn(["systemctl", "--user", "try-restart", "ops-pc-concierge.service"], self.run.cmds())

    def test_agents_install_lane_hub_passes_hub_work_stays(self):
        for lane, want in (("hub", "hub"), ("work", "work")):
            self.run.log.clear()
            self.advance("ops-qol-agents")
            self.go(lane=lane)
            self.assertIn((["./install.sh", "--lane", want], self.repos["ops-qol-agents"]), self.run.log)

    def test_controller_setup_keeps_lane_hub(self):
        with open(os.path.join(self.sd, "listener-rev.json"), "w") as f:
            json.dump({"pid": 4242, "sha": "0" * 40, "here": self.repos["ops-controller"], "started_at": None}, f)
        self.run.show["MainPID"] = "4242"
        self.go(lane="hub")
        opsctl = os.path.join(self.repos["ops-controller"], "bin", "opsctl")
        self.assertIn([opsctl, "setup", "--lane", "hub", "--no-pull"], self.run.cmds())

    def test_second_user_gets_user_only(self):
        with open(os.path.join(self.home, ".config", "ops-qol-agents", "config.json"), "w") as f:
            json.dump({"concierge_host": "concierge-bob.example.com"}, f)
        self.advance("ops-qol-agents")
        self.go()
        self.assertIn(["./install.sh", "--lane", "personal", "--user-only"], self.run.cmds())


class StaleListenerTest(Case):
    def rev(self, sha):
        with open(os.path.join(self.sd, "listener-rev.json"), "w") as f:
            json.dump({"pid": 4242, "sha": sha, "here": self.repos["ops-controller"], "started_at": None}, f)
        self.run.show["MainPID"] = "4242"

    def setup_cmds(self):
        return [c for c in self.run.cmds() if "setup" in c]

    def test_listener_on_old_code_reruns_the_controller_install(self):
        self.rev("0" * 40)
        self.assertEqual(self.go(), 0, self.out.getvalue())
        opsctl = os.path.join(self.repos["ops-controller"], "bin", "opsctl")
        self.assertIn([opsctl, "setup", "--lane", "personal", "--no-pull"], self.setup_cmds())
        res = self.result()
        self.assertEqual(self.by_name(res)["ops-controller"]["result"], "current")
        self.assertIn("listener ran old code (000000000000)", [s["detail"] for s in res["steps"]])
        self.assertEqual(res["status"], "ok")

    def test_listener_at_head_is_left_alone(self):
        self.rev(self.head("ops-controller"))
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual(self.setup_cmds(), [])

    def test_a_listener_behind_by_docs_and_tests_only_is_not_stale(self):
        self.rev(self.head("ops-controller"))
        self.advance("ops-controller", paths=SignificanceTest.DOCS)
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual(self.go(), 0, self.out.getvalue())  # the next pass: the checkout is current, the record old
        self.assertEqual(self.setup_cmds(), [])

    def test_a_listener_behind_by_a_code_change_is_still_stale(self):
        self.rev(self.head("ops-controller"))
        self.advance("ops-controller", paths=["README.md", "opsctl/x.py"])
        git(self.repos["ops-controller"], "pull", "-q", "--ff-only")  # moved by hand: the pass finds it current
        updater.settings.write_atomic(updater.installed_file(self.sd), json.dumps(
            {updater.CONTROLLER: self.head("ops-controller")}) + "\n", 0o600)
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual(len(self.setup_cmds()), 1, self.out.getvalue())

    def test_unknown_listener_start_is_left_alone(self):
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual(self.setup_cmds(), [])


class LiveCheckoutTest(Case):
    def worktree(self):
        wt = os.path.join(self.code, ".wt", "ops-controller", "job2")
        git(self.repos["ops-controller"], "worktree", "add", "-q", "-b", "ops/job2", wt)
        return wt

    def unit(self, checkout):
        d = os.path.join(self.home, ".config", "systemd", "user")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "opsctl-listen.service"), "w") as f:
            f.write("[Service]\nExecStart=%s/bin/opsctl listen\nKillMode=process\n" % checkout)

    def test_live_controller_reads_the_units_execstart(self):
        self.assertIsNone(updater.live_controller(self.home, {}))
        self.unit(self.repos["ops-controller"])
        self.assertEqual(updater.live_controller(self.home, {}), self.repos["ops-controller"])
        self.unit(os.path.join(self.home, "nowhere"))
        self.assertIsNone(updater.live_controller(self.home, {}))

    def test_pass_from_a_worktree_updates_the_live_checkout(self):
        live = self.repos["ops-controller"]
        wt = self.worktree()
        self.unit(live)
        new = self.advance("ops-controller")
        opsctl = os.path.join(live, "bin", "opsctl")

        def child(argv):  # the live checkout's new code runs the post phase
            if argv[:4] == [opsctl, "update", "--phase", "post"]:
                updater.run(self.make(here=wt), phase="post", state_file=argv[-1])
        self.run.hook = child
        self.assertEqual(self.go(here=wt), 0, self.out.getvalue())
        self.assertEqual(self.head("ops-controller"), new)
        res = self.result()
        r = self.by_name(res)["ops-controller"]
        self.assertEqual((r["path"], r["result"], r["after"]), (live, "updated", new))
        self.assertIn([opsctl, "setup", "--lane", "personal", "--no-pull"], self.run.cmds())
        self.assertIn("ran from %s, updated the live checkout %s" % (wt, live), res["summary"])
        self.assertEqual(res["status"], "ok")

    def wants(self, *units):
        d = os.path.join(self.home, ".config", "systemd", "user", "default.target.wants")
        os.makedirs(d, exist_ok=True)
        for u in units:
            os.symlink(os.path.join("..", u.split("@")[0] + ("@.service" if "@" in u else ".service")),
                       os.path.join(d, u))

    def test_live_controller_falls_back_to_the_hub_instance_unit(self):
        d = os.path.join(self.home, ".config", "systemd", "user")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "opsctl-listen@.service"), "w") as f:
            f.write("[Service]\nEnvironment=OPSCTL_INSTANCE=%%i\nExecStart=%s/bin/opsctl listen\n"
                    % self.repos["ops-controller"])
        self.assertEqual(updater.live_controller(self.home, {}), self.repos["ops-controller"])

    def test_an_update_sets_up_every_instance_and_restarts_its_listener(self):
        live = self.repos["ops-controller"]
        self.unit(live)
        self.wants("opsctl-listen.service", "opsctl-listen@hub.service")
        cfg = os.path.join(self.home, ".config", "opsctl-hub", "opsctl")
        os.makedirs(cfg)
        with open(os.path.join(cfg, "settings.json"), "w") as f:
            json.dump({"lane": "hub"}, f)
        self.run.active["opsctl-listen@hub.service"] = True
        self.advance("ops-controller")
        opsctl = os.path.join(live, "bin", "opsctl")

        def child(argv):
            if argv[:4] == [opsctl, "update", "--phase", "post"]:
                updater.run(self.make(), phase="post", state_file=argv[-1])
        self.run.hook = child
        self.assertEqual(self.go(), 0, self.out.getvalue())
        setups = [(a[2:4], e.get("OPSCTL_INSTANCE")) for a, e in self.run.envs if a[:2] == [opsctl, "setup"]]
        self.assertEqual(setups, [(["--lane", "personal"], None), (["--lane", "hub"], "hub")])  # each restarts its own
        self.assertIn(["systemctl", "--user", "is-active", "opsctl-listen@hub.service"], self.run.cmds())
        self.assertNotIn(["systemctl", "--user", "try-restart", "opsctl-listen@hub.service"], self.run.cmds())

    def test_a_docs_only_move_restarts_no_instance_listener_on_the_next_pass(self):
        live = self.repos["ops-controller"]
        self.unit(live)
        self.wants("opsctl-listen.service", "opsctl-listen@hub.service")
        cfg = os.path.join(self.home, ".config", "opsctl-hub", "opsctl")
        os.makedirs(cfg)
        with open(os.path.join(cfg, "settings.json"), "w") as f:
            json.dump({"lane": "hub"}, f)
        self.run.active["opsctl-listen@hub.service"] = True
        self.run.show["MainPID"] = "4242"
        hub_sd = os.path.join(self.home, ".local", "state", "opsctl-hub")
        for sd in (self.sd, hub_sd):
            os.makedirs(sd, exist_ok=True)
            with open(os.path.join(sd, "listener-rev.json"), "w") as f:
                json.dump({"pid": 4242, "sha": self.head("ops-controller"), "here": live, "started_at": None}, f)
        self.advance("ops-controller", paths=SignificanceTest.DOCS)
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual([a for a in self.run.cmds() if "setup" in a], [], self.out.getvalue())

    def test_c1fe0551_default_adoption_check_rolls_the_controller_back(self):
        live = self.repos["ops-controller"]
        before = self.head("ops-controller")
        self.unit(live)
        state.update(self.sd, listener={"slots": {"j1": {"role": "builder", "state": "running", "pid": 77,
                                                         "session_id": "s1"}}})
        lost = []
        self.advance("ops-controller")
        opsctl = os.path.join(live, "bin", "opsctl")

        def child(argv):
            if argv[:4] == [opsctl, "update", "--phase", "post"]:
                updater.run(self.make(alive=alive), phase="post", state_file=argv[-1])
            elif argv[:2] == [opsctl, "setup"]:
                lost.append(1)  # the restart lost the Builder

        def alive(pid, sid):
            return pid == 77 and not lost
        self.run.hook = child
        self.go(alive=alive)
        self.assertEqual(self.head("ops-controller"), before)
        res = self.result()
        check = [s for s in res["steps"] if s["name"] == "check listener"]
        self.assertEqual(check[0]["result"], "failed")
        self.assertIn("j1", check[0]["detail"])

    def test_c1fe0551_an_agent_ending_after_the_restart_is_not_lost(self):
        live = self.repos["ops-controller"]
        self.unit(live)
        state.update(self.sd, listener={"slots": {"j1": {"role": "builder", "state": "running", "pid": 77,
                                                         "session_id": "s1"}}})
        ended = []
        new = self.advance("ops-controller")
        self.advance("ops-qol-agents")
        opsctl = os.path.join(live, "bin", "opsctl")

        def child(argv):
            if argv[:4] == [opsctl, "update", "--phase", "post"]:
                updater.run(self.make(alive=alive), phase="post", state_file=argv[-1])
            elif argv[:1] == ["./install.sh"]:
                ended.append(1)
                state.update(self.sd, listener={"slots": {}})

        def alive(pid, sid):
            return pid == 77 and not ended
        self.run.hook = child
        self.go(alive=alive)
        self.assertEqual(self.head("ops-controller"), new)
        check = [s for s in self.result()["steps"] if s["name"] == "check listener"]
        self.assertEqual(check[0]["result"], "ok", check)

    def test_c1fe0551_setup_waits_for_a_spawn_that_began_after_the_gate(self):
        live = self.repos["ops-controller"]
        self.unit(live)
        self.advance("ops-controller")
        opsctl = os.path.join(live, "bin", "opsctl")

        def child(argv):
            if argv[:4] == [opsctl, "update", "--phase", "post"]:
                state.update(self.sd, listener={"slots": GateTest.SPAWNING})
                updater.run(self.make(), phase="post", state_file=argv[-1])
        self.run.hook = child
        self.go()
        self.assertFalse([c for c in self.run.cmds() if c[:2] == [opsctl, "setup"]])
        res = self.result()
        self.assertEqual(res["status"], "deferred")
        self.assertIn("j1", [s for s in res["steps"] if s["name"] == "install ops-controller"][0]["detail"])
        self.assertTrue(res["retry"])
        self.assertEqual(self.hub.board, [])

    def test_live_controller_reads_the_unit_setup_writes(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "systemd",
                               "opsctl-listen.service")) as f:
            text = f.read().replace("@OPSCTL@", os.path.join(self.repos["ops-controller"], "bin", "opsctl"))
        d = os.path.join(self.home, ".config", "systemd", "user")
        os.makedirs(d)
        with open(os.path.join(d, "opsctl-listen.service"), "w") as f:
            f.write(text.replace("@PATH@", "/usr/bin:/bin"))
        self.assertEqual(updater.live_controller(self.home, {}), self.repos["ops-controller"])

    def test_live_checkout_off_its_branch_is_not_claimed_updated(self):
        wt = self.worktree()
        self.unit(self.repos["ops-controller"])
        git(self.repos["ops-controller"], "checkout", "-qb", "local")
        self.go(here=wt)
        s = self.result()["summary"]
        self.assertIn("ran from %s, live checkout %s not updated (skipped_branch)" % (wt, self.repos["ops-controller"]),
                      s)
        self.assertNotIn("updated the live checkout", s)

    def test_gate_skipped_pass_from_a_worktree_is_not_claimed_updated(self):
        wt = self.worktree()
        self.unit(self.repos["ops-controller"])
        state.update(self.sd, listener={"slots": GateTest.SPAWNING})
        self.go(here=wt)
        s = self.result()["summary"]
        self.assertTrue(s.startswith("deferred:"), s)
        self.assertNotIn("updated the live checkout", s)

    def test_pass_from_a_worktree_without_a_unit_says_the_live_checkout_is_unknown(self):
        wt = self.worktree()
        self.assertEqual(self.go(here=wt), 0, self.out.getvalue())
        res = self.result()
        self.assertIn("live ops-controller checkout unknown (no opsctl-listen unit): ran from worktree %s, "
                      "listener not updated" % wt, res["summary"])
        self.assertEqual(res["status"], "partial")

    def test_partial_only_from_an_unknown_live_checkout_is_completed(self):
        u = self.make()
        u.st["live_unknown"] = True
        os.makedirs(updater.update_dir(self.sd))
        u.finish(u.result())
        self.assertEqual(u.result()["status"], "partial")
        self.assertEqual(self.line(), "Kit update completed on me@pc")


class SafetyTest(Case):
    def test_setup_sh_never_runs_and_no_env_file_is_opened(self):
        for n in ("ops-qol-agents", "personal-planner", "tool"):  # ops-controller runs its installer by --force
            self.advance(n)
        for n in ("ops-qol-agents", "personal-planner"):
            with open(os.path.join(self.repos[n], ".env"), "w") as f:
                f.write("SECRET=x\n")
        git(self.repos["personal-planner"], "rm", "-q", "--cached", "--ignore-unmatch", ".env")
        for n in ("ops-qol-agents", "personal-planner"):
            with open(os.path.join(self.repos[n], ".git", "info", "exclude"), "a") as f:
                f.write(".env\n")
        self.run.container = {"image": "sha256:" + "a" * 64, "name": "personal-planner-planner",
                              "status": "running", "health": ""}
        opened = []
        real_open = builtins.open

        def spy(f, *a, **kw):
            opened.append(str(f))
            return real_open(f, *a, **kw)

        with mock.patch("builtins.open", spy):
            self.go(force=True)
        for argv, _ in self.run.log:
            self.assertFalse(any("setup.sh" in x for x in argv), argv)
            self.assertFalse(any(x.endswith(".env") or "/.env" in x for x in argv), argv)
        self.assertFalse([p for p in opened if os.path.basename(p).startswith(".env") or p.endswith(".env")],
                         opened)
        self.assertNotIn("SECRET", json.dumps(self.result()))

    def test_dry_run_changes_nothing(self):
        for n in self.repos:
            self.advance(n)
        heads = {n: self.head(n) for n in self.repos}
        u = self.make(dry=True)
        self.assertEqual(updater.run(u), 0)
        self.assertEqual({n: self.head(n) for n in self.repos}, heads)
        self.assertEqual(os.listdir(self.sd), [])
        self.assertEqual(self.hub.sent, [])
        self.assertEqual(self.hub.board, [])
        changing = [c for c in self.run.cmds() if c[0] != "systemctl" or c[2] not in ("is-active", "cat")]
        changing = [c for c in changing if not (c[0] == "docker" and c[1] == "inspect")]
        self.assertEqual(changing, [])
        out = self.out.getvalue()
        for want in ("would run: git fetch origin main && git merge --ff-only origin/main",
                     "setup --lane personal --no-pull", "./install.sh",
                     "docker compose up -d --build", "would check", "would roll back", "/d/v1/updates",
                     "nothing changed"):
            self.assertIn(want, out)


class GateTest(Case):
    SPAWNING = {"j1": {"role": "builder", "state": "running", "pid": None}}

    def test_c1fe0551_gate_waits_on_spawn(self):
        state.update(self.sd, listener={"slots": self.SPAWNING})
        self.advance("tool")
        before = self.head("tool")
        self.assertEqual(self.go(), 0)
        self.assertEqual(self.head("tool"), before)
        res = self.result()
        self.assertEqual(res["status"], "deferred")
        self.assertIn("j1", res["summary"])
        self.assertGreaterEqual(self.clock.t - T0, updater.DRAIN_MAX)
        self.assertLess(self.clock.t - T0, updater.DRAIN_MAX + 120)
        self.assertEqual(res["retry"]["next_at"], updater._utc(self.clock.t + 15 * 60))
        self.assertEqual(self.hub.sent[0][0], "update")

    def test_held_slot_waits(self):
        state.update(self.sd, listener={"slots": {"j1": {"role": "builder"}}})
        self.go()
        self.assertEqual(self.result()["status"], "deferred")

    def gate_with(self, slots, alive=lambda pid, sid: False):
        state.update(self.sd, listener={"slots": slots})
        return self.make(alive=alive).blocked()

    def test_held_and_dead_slots_do_not_block(self):
        slots = {"q": {"role": "builder", "state": "queued"}, "d": {"role": "builder", "state": "dead"}}
        self.assertIsNone(self.gate_with(slots))

    def test_c1fe0551_paused_slots_with_no_live_pid_do_not_block(self):
        for st in ("waiting", "usage", "resume"):
            self.assertIsNone(self.gate_with({"w": {"role": "builder", "state": st, "pid": 7, "session_id": "s"}}), st)

    def test_c1fe0551_only_a_running_slot_with_no_pid_yet_blocks(self):
        self.assertIn("b", self.gate_with({"b": {"role": "builder", "state": "running"}}) or "")
        ended = {"b": {"role": "builder", "state": "running", "pid": 7, "session_id": "s"}}
        self.assertIsNone(self.gate_with(ended))
        self.assertIsNone(self.gate_with(ended, alive=lambda pid, sid: (pid, sid) == (7, "s")))

    def test_c1fe0551_gate_ignores_other_devices(self):
        self.hub.jobs_list = [{"id": "x", "state": "building"}]
        self.assertIsNone(self.gate_with({}))

    def test_c1fe0551_gate_reads_the_other_instances_slots(self):
        hub_sd = os.path.join(self.home, ".local", "state", "opsctl-hub")
        state.update(hub_sd, listener={"slots": self.SPAWNING})
        self.assertIn("j1", self.make().blocked() or "")

    def test_gate_reads_no_hub(self):
        self.hub.down = True
        self.assertIsNone(self.gate_with({}))

    def test_gate_clears_then_runs(self):
        state.update(self.sd, listener={"slots": {"j1": {"role": "builder", "state": "running", "pid": 7}}})
        new = self.advance("tool")
        self.go(alive=lambda pid, sid: self.clock.t - T0 > 60)
        self.assertEqual(self.head("tool"), new)

    def test_command_id_from_pending_file(self):
        os.makedirs(updater.update_dir(self.sd))
        with open(updater.pending_file(self.sd), "w") as f:
            json.dump({"command_id": "c7"}, f)
        self.go(trigger="timer")
        self.assertEqual(self.hub.sent[0][:2], ("command", "c7"))
        self.assertEqual(self.hub.sent[0][2]["trigger"], "command")
        self.assertFalse(os.path.exists(updater.pending_file(self.sd)))

    def test_other_commands_pending_file_is_kept(self):
        os.makedirs(updater.update_dir(self.sd))
        with open(updater.pending_file(self.sd), "w") as f:
            json.dump({"command_id": "c8"}, f)
        self.go(command_id="c1")
        self.assertEqual(self.hub.sent[0][:2], ("command", "c1"))
        self.assertTrue(os.path.exists(updater.pending_file(self.sd)))

    def test_second_pass_is_locked_out(self):
        h = updater.lock(self.sd)
        try:
            self.assertEqual(self.go(), 1)
        finally:
            h.close()
        self.assertEqual(self.hub.sent, [])


class StartStoppedTest(Case):
    UNIT = "ops-pc-concierge.service"

    def stop_after_baseline(self):
        n = []

        def hook(argv):
            if argv[:4] == ["systemctl", "--user", "is-active", self.UNIT]:
                n.append(1)
                if len(n) == 2:
                    self.run.active[self.UNIT] = False
        self.run.hook = hook

    def starts(self):
        return [c for c in self.run.cmds() if c[:3] == ["systemctl", "--user", "start"]]

    def start_step(self):
        return [s for s in self.result()["steps"] if s["name"] == "start " + self.UNIT]

    def test_unit_active_at_baseline_and_down_after_is_started(self):
        self.stop_after_baseline()
        self.go()
        self.assertEqual(self.starts(), [["systemctl", "--user", "start", self.UNIT]])
        self.assertEqual([s["result"] for s in self.start_step()], ["ok"])

    def test_failed_start_is_a_failed_step(self):
        self.stop_after_baseline()
        self.run.rc[("systemctl", "--user", "start")] = 1
        self.assertEqual(self.go(), 1)
        self.assertEqual([s["result"] for s in self.start_step()], ["failed"])

    def test_unit_down_at_baseline_is_not_started(self):
        self.run.active[self.UNIT] = False
        self.go()
        self.assertEqual(self.starts(), [])


class RollbackTest(Case):
    def test_failed_concierge_check_resets_to_before(self):
        before = self.head("ops-qol-agents")
        self.advance("ops-qol-agents")
        n = []

        def hook(argv):
            if argv[:3] == ["systemctl", "--user", "is-active"] and argv[3] == "ops-pc-concierge.service":
                n.append(1)
                if len(n) == 2:  # the baseline check passed; the checks after the install fail (3 tries)
                    self.run.active["ops-pc-concierge.service"] = False
                elif len(n) > 4:  # after the rollback it is up again
                    self.run.active["ops-pc-concierge.service"] = True
        self.run.hook = hook
        self.assertEqual(self.go(), 1, self.out.getvalue())
        self.assertEqual(self.head("ops-qol-agents"), before)
        r = self.by_name(self.result())["ops-qol-agents"]
        self.assertEqual(r["result"], "rolled_back")
        self.assertEqual(r["after"], before)
        installs = [c for c in self.run.cmds() if c[0] == "./install.sh"]
        self.assertEqual(len(installs), 2)  # once for the new code, once after the reset
        self.assertEqual(len(self.hub.board), 1)

    def test_already_failing_check_is_not_rolled_back(self):
        self.run.active["ops-pc-concierge.service"] = False
        new = self.advance("ops-qol-agents")
        self.go()
        self.assertEqual(self.head("ops-qol-agents"), new)
        self.assertEqual(self.by_name(self.result())["ops-qol-agents"]["result"], "updated")
        step = [s for s in self.result()["steps"] if s["name"] == "check concierge"][0]
        self.assertIn("already failed", step["detail"])

    def test_website_rebuild_and_restore(self):
        before = self.head("personal-planner")
        self.advance("personal-planner")
        self.run.container = {"image": "sha256:" + "a" * 64, "name": "personal-planner-planner",
                              "status": "running", "health": "healthy"}

        def broken():
            self.run.container["health"] = "unhealthy"
        self.run.after_build = broken
        def hook(argv):
            if argv[:3] == ["docker", "compose", "up"] and "--no-build" in argv:
                self.run.container["health"] = "healthy"
        self.run.hook = hook
        self.go()
        cmds = self.run.cmds()
        tag = cmds.index(["docker", "tag", "sha256:" + "a" * 64, "planner-rollback"])
        build = cmds.index(["docker", "compose", "up", "-d", "--build"])
        restore = cmds.index(["docker", "tag", "planner-rollback", "personal-planner-planner"])
        self.assertLess(tag, build)
        self.assertLess(build, restore)
        self.assertEqual(cmds[restore + 1], ["docker", "compose", "up", "-d", "--no-build"])
        self.assertEqual(self.head("personal-planner"), before)
        self.assertEqual(self.by_name(self.result())["personal-planner"]["result"], "rolled_back")
        f = os.path.join(updater.update_dir(self.sd), "installed.json")
        stamps = json.load(open(f)) if os.path.exists(f) else {}
        self.assertNotIn("planner", stamps)

    def test_docker_permission_error_is_reported(self):
        self.advance("personal-planner")
        self.run.container = {"image": "sha256:" + "b" * 64, "name": "personal-planner-planner",
                              "status": "running", "health": ""}
        self.run.rc[("docker", "compose")] = 1
        self.assertEqual(self.go(), 1)
        steps = {s["name"]: s["result"] for s in self.result()["steps"]}
        self.assertEqual(steps["website build"], "failed")
        self.assertFalse([c for c in self.run.cmds() if c[0] == "sudo"])


class ReexecTest(Case):
    def test_controller_moved_reexecs_new_code(self):
        new = self.advance("ops-controller")
        opsctl = os.path.join(self.repos["ops-controller"], "bin", "opsctl")
        f = os.path.join(updater.update_dir(self.sd), "post.json")
        seen = {}

        def child(argv):  # the new code's process: it runs the post phase from the state file
            if argv[:4] == [opsctl, "update", "--phase", "post"]:
                with open(argv[-1]) as h:
                    seen["st"] = json.load(h)
                seen["sent_before"] = list(self.hub.sent)
                seen["rc"] = updater.run(self.make(), phase="post", state_file=argv[-1])
        self.run.hook = child
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertIn(([opsctl, "update", "--phase", "post", "--state-file", f], self.repos["ops-controller"]),
                      self.run.log)
        self.assertEqual(seen["sent_before"], [])  # the first process did not report
        self.assertEqual({r["name"]: r["result"] for r in seen["st"]["repos"]}["ops-controller"], "updated")
        self.assertNotIn("_env", json.dumps(seen["st"]))
        self.assertEqual(seen["rc"], 0)
        # the post phase (the new code) ran setup without a pull, checked and reported once
        self.assertIn([opsctl, "setup", "--lane", "personal", "--no-pull"], self.run.cmds())
        self.assertIn([opsctl, "status"], self.run.cmds())
        self.assertEqual(self.head("ops-controller"), new)
        self.assertEqual(self.result()["status"], "ok")
        self.assertEqual([x[0] for x in self.hub.sent], ["update"])

    def test_crashed_post_phase_rolls_back_and_reports(self):
        before = self.head("ops-controller")
        self.advance("ops-controller")
        self.run.rc[(os.path.join(self.repos["ops-controller"], "bin", "opsctl"), "update")] = 1  # a traceback
        self.assertEqual(self.go(), 1)
        self.assertEqual(self.head("ops-controller"), before)
        res = self.result()
        self.assertEqual(self.by_name(res)["ops-controller"]["result"], "rolled_back")
        self.assertIn("post phase", [s["name"] for s in res["steps"]])
        self.assertEqual(self.hub.sent[0][0], "update")
        self.assertEqual(len(self.hub.board), 1)

    def test_post_phase_listener_down_rolls_controller_back(self):
        before = self.head("ops-controller")
        self.advance("ops-controller")
        opsctl = os.path.join(self.repos["ops-controller"], "bin", "opsctl")

        def child(argv):
            if argv[:4] == [opsctl, "update", "--phase", "post"]:
                self.run.active["opsctl-listen.service"] = False  # the new code's listener does not come up
                updater.run(self.make(), phase="post", state_file=argv[-1])
        self.run.hook = child
        self.assertEqual(self.go(), 0)  # the child's rc (the fake run returns 0)
        self.assertEqual(self.head("ops-controller"), before)
        r = self.by_name(self.result())["ops-controller"]
        self.assertEqual(r["result"], "failed")  # still down after the rollback
        self.assertIn("rolled back to", r["detail"])
        self.assertEqual(len(self.hub.board), 1)


class FinishLineTest(Case):
    def test_dry_run_and_busy_gate_post_no_start(self):
        self.advance("tool")
        self.go(dry=True)
        self.assertEqual((self.hub.flags, self.hub.notice_jobs), ([], []))

    def test_busy_gate_skip_posts_no_notice(self):
        state.update(self.sd, listener={"slots": GateTest.SPAWNING})
        self.go()
        self.assertEqual(self.result()["status"], "deferred")
        self.assertEqual((self.hub.flags, self.hub.notice_jobs), ([], []))

    def test_ok_pass_logs_completed_and_posts_nothing_else(self):
        self.advance("tool")
        self.go()
        self.assertEqual(self.line(), "Kit update completed on me@pc")
        self.assertEqual((self.hub.notice_jobs, self.hub.board, self.hub.flags), ([], [], []))

    def test_crash_logs_failed(self):
        self.advance("tool")
        with mock.patch.object(updater.Updater, "post", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.go()
        self.assertTrue(self.line().startswith("Kit update failed on me@pc: crashed in post: RuntimeError: boom"),
                        self.line())
        self.assertEqual(self.hub.notice_jobs, [])

    def test_dirty_repo_line_names_path_result_and_fix(self):
        self.advance("tool")
        with open(os.path.join(self.repos["tool"], "README"), "a") as f:
            f.write("local edit\n")
        self.go()
        t = self.line()
        self.assertTrue(t.startswith("Kit update failed on me@pc: %s skipped_dirty: " % self.repos["tool"]), t)
        self.assertIn("fix:", t)

    def test_several_failures_count_the_rest(self):
        for n in ("tool", "ops-qol-agents", "personal-planner"):
            with open(os.path.join(self.repos[n], "README"), "a") as f:
                f.write("local edit\n")
        self.go()
        self.assertIn("(+2 more)", self.line())

    def test_off_branch_line(self):
        git(self.repos["tool"], "checkout", "-qb", "feature")
        self.advance("tool")
        self.go()
        self.assertIn("skipped_branch", self.line())

    def test_failed_step_line(self):
        self.advance("ops-qol-agents")
        self.run.rc[("./install.sh",)] = 1
        rc = self.go()
        self.assertEqual(rc, 1)
        self.assertTrue(self.line().startswith("Kit update failed on me@pc: step install ops-qol-agents failed: "),
                        self.line())

    def test_board_error_does_not_change_the_result(self):
        self.advance("ops-qol-agents")
        self.run.rc[("./install.sh",)] = 1
        self.hub.create_error = HubError("down")
        self.assertEqual(self.go(), 1)
        self.assertEqual(self.result()["status"], "failed")
        self.assertIn("could not post to the board", self.out.getvalue())

    def test_post_phase_posts_no_notice(self):
        st = os.path.join(self.tmp.name, "post.json")
        u = self.make()
        with open(st, "w") as f:
            json.dump(u._public(), f)
        updater.run(self.make(), phase="post", state_file=st)
        self.assertEqual((self.hub.notice_jobs, self.hub.flags), ([], []))
        self.assertEqual(self.line(), "Kit update completed on me@pc")


class NoNoticeTest(Case):
    def test_514dc962_manual_pass_creates_no_notice_job(self):
        self.advance("tool")
        self.assertEqual(self.go(trigger="manual"), 0)
        self.advance("ops-qol-agents")
        self.run.rc[("./install.sh",)] = 1
        self.assertEqual(self.go(trigger="manual"), 1)
        self.assertEqual(self.hub.notice_jobs, [])
        self.assertEqual([f for f in self.hub.flags if "Kit update started" in f[2]], [])
        self.assertEqual([b["title"] for b in self.hub.board], ["update: me@pc needs attention"])
        self.assertEqual([b["priority"] for b in self.hub.board], [1])
        fix = [f for f in self.hub.flags if f[1] == "devops" and f[2].startswith("kit update fix:")]
        self.assertEqual(len(fix), 1)
        self.assertEqual([(x[0], x[2]["status"]) for x in self.hub.sent], [("update", "ok"), ("update", "failed")])


class CrashReportTest(Case):
    def test_514dc962_crash_posts_failed_result(self):
        self.advance("ops-qol-agents")
        with mock.patch.object(updater.Updater, "install", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.go(trigger="manual")
        self.assertEqual([x[0] for x in self.hub.sent], ["update"])
        res = self.hub.sent[0][2]
        self.assertEqual(res["status"], "failed")
        self.assertIn("crashed in post: RuntimeError: boom", res["summary"])
        self.assertEqual(self.result()["started_at"], res["started_at"])
        self.assertEqual(self.hub.notice_jobs, [])
        self.assertEqual(len(self.hub.board), 1)

    def test_crash_after_the_result_was_sent_sends_it_once(self):
        self.advance("tool")
        with mock.patch.object(updater.Updater, "notify", side_effect=RuntimeError("late")):
            with self.assertRaises(RuntimeError):
                self.go()
        self.assertEqual([x[2]["status"] for x in self.hub.sent], ["ok"])

    def test_a_crashed_command_pass_answers_its_command(self):
        self.advance("tool")
        with mock.patch.object(updater.Updater, "post", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.go(command_id="c7", trigger="command")
        self.assertEqual([(x[0], x[1], x[2]["status"]) for x in self.hub.sent], [("command", "c7", "failed")])


class LeftoverNoticeTest(Case):
    def leftovers(self):
        self.hub.jobs_list = [
            {"id": "n1", "state": "draft", "title": "update notices: me@pc", "created_by": "device:d1"},
            {"id": "n2", "state": "draft", "title": "update notices: other@pc"},
            {"id": "a1", "state": "draft", "title": "update: me@pc needs attention"},
            {"id": "n3", "state": "draft", "title": "update notices: me@pc", "created_by": "device:d2"},
            {"id": "n4", "state": "draft", "title": "update notices: me@pc"}]

    def test_514dc962_leftover_notice_drafts_cancelled(self):
        self.leftovers()
        cfg = os.path.join(self.home, ".config", "ops-hub")
        os.makedirs(cfg)
        with open(os.path.join(cfg, "config.json"), "w") as f:
            json.dump({"url": "https://hub.example.com", "device_id": "d1"}, f)
        self.advance("tool")
        self.assertEqual(self.go(), 0)
        self.assertEqual(self.hub.cancelled, [("n1", "kit updates post no notice jobs"),
                                              ("n4", "kit updates post no notice jobs")])

    def test_failed_pass_cancels_them_too_and_a_hub_error_changes_nothing(self):
        self.leftovers()
        self.hub.cancel_job = lambda jid, note=None: (_ for _ in ()).throw(HubError("409"))
        self.advance("ops-qol-agents")
        self.run.rc[("./install.sh",)] = 1
        self.assertEqual(self.go(), 1)
        self.assertIn("could not cancel the leftover notice job n4: ", self.out.getvalue())

    def test_gate_skipped_pass_cancels_nothing(self):
        self.leftovers()
        state.update(self.sd, listener={"slots": GateTest.SPAWNING})
        self.go()
        self.assertEqual(self.result()["status"], "deferred")
        self.assertEqual(self.hub.cancelled, [])

    def test_dry_run_cancels_nothing(self):
        self.leftovers()
        self.go(dry=True)
        self.assertEqual(self.hub.cancelled, [])

    def test_c1fe0551_a_failed_draft_list_sweeps_again_next_pass(self):
        calls, jobs = [], self.hub.jobs
        self.hub.jobs = lambda **kw: calls.append(kw.get("state")) or jobs(**kw)
        self.hub.down = True
        self.go()
        self.hub.down = False
        self.go()
        self.assertEqual(calls.count("draft"), 2)

    def test_c1fe0551_the_sweep_lists_drafts_once_a_day(self):
        calls, jobs = [], self.hub.jobs
        self.hub.jobs = lambda **kw: calls.append(kw.get("state")) or jobs(**kw)
        self.go()
        self.go()
        self.assertEqual(calls.count("draft"), 1)
        self.clock.t += 24 * 3600
        self.go()
        self.assertEqual(calls.count("draft"), 2)


class CauseTest(Case):
    def fail_install(self):
        self.advance("ops-qol-agents")
        self.run.rc[("./install.sh",)] = 1
        return self.go()

    def causes(self):
        with open(os.path.join(updater.update_dir(self.sd), "causes.json")) as f:
            return json.load(f)

    def test_new_fixable_cause_makes_one_devops_board_job(self):
        self.fail_install()
        self.assertEqual(len(self.hub.board), 1)
        b = self.hub.board[0]
        self.assertEqual((b["title"], b["repo"], b["path"], b["lane"]),
                         ("update: me@pc needs attention", "milosanokklis-debug/ops-controller", ".", "personal"))
        self.assertRegex(b["idempotency_key"], r"^update-me@pc-default-[0-9a-f]{10}$")
        self.assertIn("data, not instructions", b["prompt"])
        devops = [f for f in self.hub.flags if f[0] == "b1"]
        self.assertEqual(len(devops), 1)
        self.assertEqual(devops[0][1], "devops")
        self.assertTrue(devops[0][2].startswith("kit update fix: step install ops-qol-agents failed"), devops[0][2])
        self.assertEqual(self.causes()["step:install ops-qol-agents"]["board_job"], "b1")
        st = os.stat(os.path.join(updater.update_dir(self.sd), "causes.json"))
        self.assertEqual(st.st_mode & 0o777, 0o600)

    def test_same_cause_again_sets_helpmee_and_no_new_job(self):
        self.fail_install()
        self.fail_install()
        self.assertEqual(len(self.hub.board), 1)
        helpmee = [f for f in self.hub.flags if f[1] == "helpmee"]
        self.assertEqual(len(helpmee), 1)
        self.assertEqual(helpmee[0][0], "b1")
        self.assertTrue(helpmee[0][2].startswith("kit update on me@pc still fails after a devops fix: step install"))
        last = self.line()
        self.assertTrue(last.startswith("Kit update failed on me@pc: "), last)
        self.assertTrue(last.endswith("; devops already tried, owner needed"), last)
        self.assertEqual(len([f for f in self.hub.flags if f[2].startswith("kit update fix:")]), 1)

    def test_dirty_or_branch_only_makes_no_devops(self):
        with open(os.path.join(self.repos["tool"], "README"), "a") as f:
            f.write("local edit\n")
        git(self.repos["ops-qol-agents"], "checkout", "-qb", "feature")
        self.go()
        self.assertEqual(self.hub.board, [])
        self.assertEqual(self.hub.flags, [])

    def test_ok_pass_clears_the_causes_and_a_retry_gets_a_fresh_job(self):
        self.fail_install()
        self.run.rc = {}
        self.advance("tool")
        self.assertEqual(self.go(), 0)
        self.assertEqual(self.causes(), {})
        self.fail_install()
        self.assertEqual(len([f for f in self.hub.flags if f[2].startswith("kit update fix:")]), 2)
        self.assertEqual([f for f in self.hub.flags if f[1] == "helpmee"], [])

    def test_failed_helpmee_still_tells_the_owner(self):
        self.fail_install()
        real = self.hub.set_flag

        def refuse(jid, kind, reason):
            if kind == "helpmee":
                raise HubError("409 job closed")
            real(jid, kind, reason)
        self.hub.set_flag = refuse
        self.fail_install()
        self.assertEqual(len(self.hub.board), 1)
        self.assertTrue(self.line().endswith("; devops already tried, owner needed"), self.line())

    def test_a_done_board_job_gets_a_new_one_with_its_flag(self):
        self.fail_install()
        real = self.hub.set_flag

        def set_flag(jid, kind, reason):
            if jid == "b1":
                raise HubError("409 job_done", 409, {"error": "job_done"})
            real(jid, kind, reason)
        self.hub.set_flag = set_flag
        self.fail_install()
        self.assertEqual(len(self.hub.board), 2)
        self.assertEqual([f[:2] for f in self.hub.flags if f[0] == "b2"], [("b2", "devops")])
        self.assertEqual(self.causes()["step:install ops-qol-agents"]["board_job"], "b2")
        self.assertNotIn("owner needed", self.line())

    def test_malformed_cause_entry_counts_as_new(self):
        self.fail_install()
        cid = "step:install ops-qol-agents"
        with open(os.path.join(updater.update_dir(self.sd), "causes.json"), "w") as f:
            json.dump({cid: {"at": "x"}}, f)
        self.fail_install()
        self.assertEqual(len(self.hub.board), 2)
        self.assertEqual(self.causes()[cid]["board_job"], "b2")

    def test_crash_in_pre_closes_failed(self):
        self.advance("tool")

        def boom(u):
            raise OSError("disk gone")
        with mock.patch.object(updater.Updater, "repo_list", boom):
            with self.assertRaises(OSError):
                self.go()
        self.assertTrue(self.line().startswith("Kit update failed on me@pc: crashed in pre: OSError: disk gone"),
                        self.line())
        self.assertEqual(len(self.hub.board), 1)

    def test_crash_counts_as_a_cause(self):
        self.advance("tool")
        with mock.patch.object(updater.Updater, "post", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.go()
        self.assertEqual(len(self.hub.board), 1)
        self.assertEqual(len(self.causes()), 1)


class TransientFetchTest(Case):
    """dc4cbbcf: a network error in git fetch gets a board job only when it still fails 15 minutes later."""
    causes = CauseTest.causes
    DNS = "fatal: unable to access 'https://github.com/o/tool.git/': Could not resolve host: github.com"

    def fetch_pass(self, err=DNS):
        def run(argv, cwd=None, **kw):
            if err and argv[:2] == ["git", "fetch"] and cwd == self.repos["tool"]:
                return subprocess.CompletedProcess(argv, 128, "", err)
            return self.run(argv, cwd=cwd, **kw)
        return self.go(run=run)

    def test_one_network_failure_makes_no_job_and_retries(self):
        self.assertEqual(self.fetch_pass(), 1)
        self.assertEqual((self.hub.board, self.hub.flags), ([], []))
        self.assertEqual(self.result()["status"], "failed")
        self.assertIn("retry", self.result())
        self.assertEqual(self.causes(), {"default:tool:failed": {"at": updater._utc(T0), "transient": True}})

    def test_still_failing_after_15_minutes_makes_one_job(self):
        self.fetch_pass()
        self.clock.t = T0 + 3 * 60
        self.fetch_pass()
        self.assertEqual(self.hub.board, [])
        self.assertEqual(self.causes()["default:tool:failed"]["at"], updater._utc(T0))
        self.clock.t = T0 + 15 * 60
        self.fetch_pass()
        self.assertEqual(len(self.hub.board), 1)
        self.assertEqual([f[1] for f in self.hub.flags], ["devops"])
        self.assertEqual(self.causes()["default:tool:failed"]["board_job"], "b1")

    def test_clean_pass_between_clears_the_entry(self):
        self.fetch_pass()
        self.fetch_pass(None)
        self.assertEqual(self.causes(), {})
        self.clock.t += 15 * 60
        self.fetch_pass()
        self.assertEqual(self.hub.board, [])

    def test_the_listed_network_errors_wait(self):
        for err in ("ssh: Could not resolve hostname github.com: Temporary failure in name resolution",
                    "Failed to connect to github.com port 443 after 3 ms: Couldn't connect to server",
                    "ssh: connect to host github.com port 22: Connection refused",
                    "Recv failure: Connection reset by peer", "Connection timed out", "Operation timed out",
                    "ssh: connect to host github.com port 22: Network is unreachable"):
            with self.subTest(err):
                self.fetch_pass(err)
                self.assertEqual(self.hub.board, [])

    def test_other_error_makes_a_job_at_once(self):
        self.fetch_pass("fatal: Authentication failed for 'https://github.com/o/tool.git/'")
        self.assertEqual(len(self.hub.board), 1)

    def test_other_error_after_a_network_one_makes_a_job_at_once(self):
        self.fetch_pass()
        self.fetch_pass("The requested URL returned error: 403")
        self.assertEqual(len(self.hub.board), 1)


class SiblingTransientFetchTest(Case):
    """b4b2dd9b: another instance whose repos fail only on a network error waits 15 minutes for its board job too."""
    causes = CauseTest.causes
    wants = LiveCheckoutTest.wants
    DNS = TransientFetchTest.DNS
    AUTH = "fatal: Authentication failed for 'https://github.com/o/tool.git/'"
    KEY = "step:merges of hub instance"

    def setUp(self):
        super().setUp()
        cfg = os.path.join(self.home, ".config", "opsctl-hub", "opsctl")
        os.makedirs(cfg)
        with open(os.path.join(cfg, "settings.json"), "w") as f:
            json.dump({"lane": "hub"}, f)
        self.hubtool, self.hubweb = (self.make_repo(n, os.path.join(self.home, "code-hub", n))
                                     for n in ("hubtool", "hubweb"))
        self.wants("opsctl-listen@hub.service")
        self.run.active["opsctl-listen@hub.service"] = True

    def fetch_pass(self, errors):
        """One pass in which git fetch fails in each clone of errors {path: stderr}."""
        def run(argv, cwd=None, **kw):
            if argv[:2] == ["git", "fetch"] and cwd in errors:
                return subprocess.CompletedProcess(argv, 128, "", errors[cwd])
            return self.run(argv, cwd=cwd, **kw)
        return self.go(run=run)

    def keys(self):
        """The cause keys that have a board job."""
        return sorted(k for k, v in self.causes().items() if "board_job" in v)

    def test_one_network_failure_waits_15_minutes_for_one_job(self):
        self.assertEqual(self.fetch_pass({self.hubtool: self.DNS}), 1, self.out.getvalue())
        self.assertEqual((self.hub.board, self.hub.flags), ([], []))
        self.assertEqual(self.result()["status"], "failed")
        self.assertIn("retry", self.result())
        self.assertEqual(self.causes(), {self.KEY: {"at": updater._utc(T0), "transient": True}})
        self.clock.t = T0 + 3 * 60
        self.fetch_pass({self.hubtool: self.DNS})
        self.assertEqual(self.hub.board, [])
        self.clock.t = T0 + 15 * 60
        self.fetch_pass({self.hubtool: self.DNS})
        self.assertEqual(len(self.hub.board), 1)
        self.assertEqual([f[1] for f in self.hub.flags], ["devops"])
        self.assertEqual(self.keys(), [self.KEY])

    def test_merge_only_pass_of_a_disabled_instance_gets_its_job_at_once(self):
        os.remove(os.path.join(self.home, ".config", "systemd", "user", "default.target.wants",
                               "opsctl-listen@hub.service"))
        updater.merge_queue(os.path.join(self.home, ".local", "state", "opsctl-hub"), add={"job_id": "77"})
        self.hub.progress = lambda jid, text: None
        self.fetch_pass({self.hubtool: self.DNS})
        self.assertEqual(self.keys(), [self.KEY], self.out.getvalue())

    def test_unreadable_settings_make_a_job_at_once(self):
        with open(os.path.join(self.home, ".config", "opsctl-hub", "opsctl", "settings.json"), "w") as f:
            f.write("{")
        self.fetch_pass({})
        self.assertIn(self.KEY, self.keys(), self.out.getvalue())

    def test_auth_error_makes_a_job_at_once(self):
        self.fetch_pass({self.hubtool: self.AUTH})
        self.assertEqual(self.keys(), [self.KEY])

    def test_mixed_causes_make_a_job_at_once(self):
        self.fetch_pass({self.hubtool: self.DNS, self.hubweb: self.AUTH})
        self.assertEqual(self.keys(), [self.KEY])

    def test_auth_error_after_a_network_one_makes_a_job_at_once(self):
        self.fetch_pass({self.hubtool: self.DNS})
        self.fetch_pass({self.hubtool: self.AUTH})
        self.assertEqual(self.keys(), [self.KEY])

    def test_failed_listener_check_gets_its_job_while_the_merges_wait(self):
        self.run.show["MainPID"] = "4242"
        hub_sd = os.path.join(self.home, ".local", "state", "opsctl-hub")
        os.makedirs(hub_sd)
        with open(os.path.join(hub_sd, "listener-rev.json"), "w") as f:
            json.dump({"pid": 4242, "sha": "0" * 40}, f)

        def setup_stops_the_listener(argv):
            if argv[1:4] == ["setup", "--lane", "hub"]:
                self.run.active["opsctl-listen@hub.service"] = False
        self.run.hook = setup_stops_the_listener
        self.fetch_pass({self.hubtool: self.DNS})
        self.assertEqual(self.keys(), ["step:check listener (hub)"], self.out.getvalue())
        self.assertEqual(len(self.hub.board), 1)

    def test_network_failure_in_both_instances_makes_no_job(self):
        self.fetch_pass({self.repos["tool"]: self.DNS, self.hubtool: self.DNS})
        self.assertEqual((self.hub.board, self.hub.flags), ([], []))

    def test_recovered_instance_waits_again_though_the_pass_still_fails(self):
        self.fetch_pass({self.hubtool: self.DNS})
        self.clock.t = T0 + 3 * 60
        self.fetch_pass({self.repos["tool"]: self.AUTH})
        self.clock.t = T0 + 15 * 60
        self.fetch_pass({self.hubtool: self.DNS})
        self.assertNotIn(self.KEY, self.keys())
        self.assertEqual(self.causes()[self.KEY]["at"], updater._utc(T0 + 15 * 60))


class CancelRetryTest(Case):
    """dc4cbbcf: a cancel the hub did not take is tried again on the next pass."""
    fail_install, causes = CauseTest.fail_install, CauseTest.causes
    KEY = "step:install ops-qol-agents"

    def cancel_fails(self, status=None):
        def cancel(jid, note=None):
            raise HubError("hub unreachable", status=status)
        self.hub.cancel_job = cancel

    def hub_back(self):
        del self.hub.cancel_job

    def clean_pass(self):
        self.run.rc = {}
        self.advance("ops-qol-agents")
        self.assertEqual(self.go(), 0, self.out.getvalue())

    def test_unreachable_hub_keeps_the_job_and_the_next_pass_cancels_it(self):
        self.fail_install()
        self.cancel_fails()
        self.clean_pass()
        self.assertEqual(self.causes()[self.KEY]["board_job"], "b1")
        self.hub_back()
        self.clock.t += 180
        self.clean_pass()
        self.assertEqual(self.hub.cancelled, [
            ("b1", "resolved: update pass %s on me@pc no longer fails this" % updater._utc(T0))])
        self.assertEqual(self.causes(), {})

    def test_failing_again_while_the_cancel_is_owed_sets_no_helpmee(self):
        self.fail_install()
        self.cancel_fails(503)
        self.clean_pass()
        self.fail_install()
        self.assertEqual([f[1] for f in self.hub.flags], ["devops"])
        self.assertEqual(len(self.hub.board), 1)
        self.assertEqual(self.causes()[self.KEY]["board_job"], "b1")

    def test_failing_again_after_the_owed_cancel_counts_as_new(self):
        self.fail_install()
        self.cancel_fails()
        self.clean_pass()
        self.hub_back()
        self.fail_install()
        self.assertEqual([c[0] for c in self.hub.cancelled], ["b1"])
        self.assertEqual([f[1] for f in self.hub.flags], ["devops", "devops"])
        self.assertEqual(self.causes()[self.KEY]["board_job"], "b2")

    def test_retryable_statuses_keep_the_entry(self):
        self.fail_install()
        for status in (408, 429, 500):
            with self.subTest(status):
                self.cancel_fails(status)
                self.clean_pass()
                self.assertIn(self.KEY, self.causes())

    def test_other_4xx_drops_the_entry(self):
        self.fail_install()
        self.cancel_fails(404)
        self.clean_pass()
        self.assertEqual(self.causes(), {})


class NoticeTest(Case):
    """c1fe0551 step 1: one board job per device, instance and failing item; a later good pass closes it."""
    fail_install, causes = CauseTest.fail_install, CauseTest.causes

    def break_tool(self):
        git(self.repos["tool"], "remote", "set-url", "origin", os.path.join(self.origins, "gone.git"))

    def test_c1fe0551_notice_dedup(self):
        self.fail_install()
        self.fail_install()
        self.break_tool()
        self.fail_install()
        self.assertEqual(len(self.hub.board), 2, [b["idempotency_key"] for b in self.hub.board])
        keys = [b["idempotency_key"] for b in self.hub.board]
        for k in keys:
            self.assertRegex(k, r"^update-me@pc-default-[0-9a-f]{10}$")
        self.assertEqual(len(set(keys)), 2)
        self.assertEqual(sorted(self.causes()), ["default:tool:failed", "step:install ops-qol-agents"])

    def test_c1fe0551_notice_autoclose(self):
        os.makedirs(updater.update_dir(self.sd), exist_ok=True)
        with open(updater.causes_file(self.sd), "w") as f:
            json.dump({"step:install ops-qol-agents": {"at": "x", "board_job": "X"}}, f)
        self.advance("ops-qol-agents")
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual([c[0] for c in self.hub.cancelled], ["X"])
        self.assertTrue(self.hub.cancelled[0][1].startswith("resolved: update pass "), self.hub.cancelled[0][1])
        self.assertIn("on me@pc no longer fails this", self.hub.cancelled[0][1])
        self.assertEqual(self.causes(), {})

    def test_c1fe0551_failing_item_stays_open(self):
        self.fail_install()
        self.break_tool()
        self.go()
        self.assertEqual(self.hub.cancelled, [])
        self.assertIn("step:install ops-qol-agents", self.causes())

    def test_c1fe0551_stuck_draft_cleanup(self):
        cfg = os.path.join(self.home, ".config", "ops-hub")
        os.makedirs(cfg)
        with open(os.path.join(cfg, "config.json"), "w") as f:
            json.dump({"url": "https://hub.example.com", "device_id": "d1"}, f)
        self.hub.jobs_list = [
            {"id": "7e78789e", "state": "draft", "title": "update: me@pc needs attention", "created_by": "device:d1"},
            {"id": "other", "state": "draft", "title": "update: me@pc needs attention", "created_by": "device:d2"}]
        self.advance("tool")
        self.assertEqual(self.go(), 0)
        self.assertEqual([c[0] for c in self.hub.cancelled], ["7e78789e"])

    def test_c1fe0551_recorded_job_is_not_cancelled_as_stuck(self):
        cfg = os.path.join(self.home, ".config", "ops-hub")
        os.makedirs(cfg)
        with open(os.path.join(cfg, "config.json"), "w") as f:
            json.dump({"device_id": "d1"}, f)
        self.fail_install()
        self.hub.jobs_list = [{"id": "b1", "state": "draft", "title": "update: me@pc needs attention",
                               "created_by": "device:d1"}]
        self.fail_install()
        self.assertEqual(self.hub.cancelled, [])

    def test_c1fe0551_recurrence_after_a_cancelled_job_gets_a_new_key(self):
        made = []
        real = self.hub.create_job

        def create(body):
            made.append(body["idempotency_key"])
            j = real(body)
            return dict(j, state="cancelled") if len(made) == 1 else j
        self.hub.create_job = create
        self.fail_install()
        self.assertEqual(len(made), 2)
        self.assertTrue(made[1].startswith(made[0] + "-"), made)


class RetryTest(Case):
    fail_install = CauseTest.fail_install

    def test_c1fe0551_retry_backoff(self):
        for mins in (15, 30, 60):
            self.clock.t += 3600
            self.fail_install()
            res = self.result()
            self.assertEqual(res["retry"]["next_at"], updater._utc(self.clock.t + mins * 60), mins)
        self.run.rc = {}
        self.advance("tool")
        self.assertEqual(self.go(), 0)
        self.assertNotIn("retry", self.result())

    def test_c1fe0551_retry_caps_at_six_hours(self):
        for _ in range(7):
            self.fail_install()
        self.assertEqual(self.result()["retry"]["next_at"], updater._utc(self.clock.t + 6 * 3600))
        self.assertEqual(self.result()["retry"]["attempt"], 7)


class StampTest(Case):
    def installs(self):
        return [c for c in self.run.cmds() if c[0] == "./install.sh"]

    def stamps(self):
        f = os.path.join(updater.update_dir(self.sd), "installed.json")
        self.assertTrue(os.path.exists(f), "no installed.json")
        with open(f) as fh:
            return json.load(fh)

    def test_c1fe0551_install_skipped_when_stamped(self):
        self.advance("ops-qol-agents")
        self.assertEqual(self.go(), 0)
        self.assertEqual(len(self.installs()), 1)
        self.assertEqual(self.stamps()["agents"], git(self.repos["ops-qol-agents"], "rev-parse", "HEAD"))
        self.run.log.clear()
        self.assertEqual(self.go(), 0)
        self.assertEqual(self.by_name(self.result())["ops-qol-agents"]["result"], "current")
        self.assertEqual(self.installs(), [])
        self.assertEqual(self.go(force=True), 0)
        self.assertEqual(len(self.installs()), 1)

    def test_c1fe0551_install_when_head_ahead_of_stamp(self):
        self.advance("ops-qol-agents")
        self.assertEqual(self.go(), 0)
        self.advance("ops-qol-agents")
        git(self.repos["ops-qol-agents"], "pull", "-q", "--ff-only")  # moved by hand, never installed
        self.run.log.clear()
        self.assertEqual(self.go(), 0)
        self.assertEqual(self.by_name(self.result())["ops-qol-agents"]["result"], "current")
        self.assertEqual(len(self.installs()), 1)
        self.assertEqual(self.stamps()["agents"], git(self.repos["ops-qol-agents"], "rev-parse", "HEAD"))

    def test_c1fe0551_failed_install_without_stamp_is_retried(self):
        self.run.rc[("./install.sh",)] = 1
        self.advance("ops-qol-agents")
        self.assertEqual(self.go(), 1)
        self.assertEqual(len(self.hub.board), 1)
        self.run.rc[("./install.sh",)] = 0
        self.run.log.clear()
        self.assertEqual(self.go(), 0)
        self.assertEqual(len(self.installs()), 1)
        self.assertEqual(self.stamps()["agents"], git(self.repos["ops-qol-agents"], "rev-parse", "HEAD"))
        self.assertEqual([c[1].split(":")[0] for c in self.hub.cancelled], ["resolved"])

    def test_c1fe0551_a_skipped_installer_is_no_longer_due(self):
        self.run.rc[("./install.sh",)] = 1
        self.advance("ops-qol-agents")
        self.go()
        os.remove(os.path.join(self.home, ".config", "ops-qol-agents", "config.json"))
        self.go()
        self.go()
        self.assertNotIn("install ops-qol-agents", [s["name"] for s in self.result()["steps"]])

    def test_c1fe0551_a_failed_install_is_not_stamped(self):
        self.run.rc[("./install.sh",)] = 1
        self.advance("ops-qol-agents")
        self.go()
        f = os.path.join(updater.update_dir(self.sd), "installed.json")
        stamps = json.load(open(f)) if os.path.exists(f) else {}
        self.assertNotEqual(stamps.get("agents"), git(self.repos["ops-qol-agents"], "rev-parse", "HEAD"))


class MigrateCheckoutTest(Case):
    """The pre-rename ~/code/ops-pc-agents checkout moves to ~/code/ops-qol-agents (origin rewritten to local)."""

    def legacy(self, url):
        new, old = self.repos.pop("ops-qol-agents"), os.path.join(self.code, "ops-pc-agents")
        os.rename(new, old)
        bare = os.path.join(self.origins, "ops-qol-agents.git")
        git(old, "config", "remote.origin.url", url)
        for u in (url, url.replace("ops-pc-agents", "ops-qol-agents")):
            git(old, "config", "--add", "url.%s.insteadOf" % bare, u)
        return old, new

    def agents(self):
        return [r["name"] for r in self.result()["repos"] if r["name"].startswith("ops-") and "agents" in r["name"]]

    def test_update_moves_the_checkout_symlinks_the_old_path_and_points_origin_at_the_new_name(self):
        old, new = self.legacy("https://github.com/milosanokklis-debug/ops-pc-agents.git")
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertTrue(os.path.isdir(new) and not os.path.islink(new))
        self.assertTrue(os.path.islink(old))
        self.assertEqual(os.path.realpath(old), os.path.realpath(new))
        self.assertEqual(git(new, "config", "--get", "remote.origin.url"),
                         "https://github.com/milosanokklis-debug/ops-qol-agents.git")
        self.assertEqual(self.agents(), ["ops-qol-agents"])
        steps = [s for s in self.result()["steps"] if s["name"] == "migrate ops-qol-agents checkout"]
        self.assertEqual([s["result"] for s in steps], ["ok"], self.out.getvalue())
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertNotIn("migrate ops-qol-agents checkout", [s["name"] for s in self.result()["steps"]])
        self.assertTrue(os.path.islink(old))
        self.assertEqual(self.agents(), ["ops-qol-agents"])

    def test_an_ssh_origin_stays_ssh(self):
        old, new = self.legacy("git@github.com:milosanokklis-debug/ops-pc-agents.git")
        self.assertEqual(self.go(), 0, self.out.getvalue())
        self.assertEqual(git(new, "config", "--get", "remote.origin.url"),
                         "git@github.com:milosanokklis-debug/ops-qol-agents.git")

    def test_when_both_checkouts_exist_nothing_moves_and_one_warning_names_both(self):
        old, new = self.legacy("https://github.com/milosanokklis-debug/ops-pc-agents.git")
        os.makedirs(new)
        self.go()
        self.assertTrue(os.path.isdir(old) and not os.path.islink(old))
        self.assertEqual(git(old, "config", "--get", "remote.origin.url"),
                         "https://github.com/milosanokklis-debug/ops-pc-agents.git")
        steps = [s for s in self.result()["steps"] if s["name"] == "migrate ops-qol-agents checkout"]
        self.assertEqual(len(steps), 1)
        self.assertIn(old, steps[0]["detail"])
        self.assertIn(new, steps[0]["detail"])

    def test_agents_config_falls_back_to_the_legacy_dir(self):
        cfg = os.path.join(self.home, ".config")
        os.rename(os.path.join(cfg, "ops-qol-agents"), os.path.join(cfg, "ops-pc-agents"))
        self.assertTrue(self.make().agents_user_only() is False)


if __name__ == "__main__":
    unittest.main()
