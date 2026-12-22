"""lane-sweep-controller: `opsctl sweep` plans, then removes only the safe kinds; live jobs, the other instance's
folders and the owner's processes are never touched."""
import fcntl
import glob
import io
import json
import os
import re
import shutil
import signal
import subprocess
import time
import unittest

from opsctl import state
from opsctl.hub import HubError
from tests.fakes import git, tmpdir

try:
    from opsctl import sweep
except ImportError:  # red: the module does not exist yet
    sweep = None

DAY = 86400
LIVE, DONE, DONE2 = "11111111-live", "22222222-done", "33333333-done"


class Hub:
    """The two hub calls a sweep reads, and what it posts."""

    def __init__(self, jobs):
        self.all, self.down, self.sweeps, self.findings = jobs, False, [], []

    def jobs(self, open_only=False, **_):
        if self.down:
            raise HubError("hub unreachable: fetch failed")
        return [dict(j) for j in self.all if not (open_only and j["state"] in ("done", "failed", "dead"))]

    def post_sweep(self, body):
        self.sweeps.append(json.loads(json.dumps(body)))
        return dict(body, id="s1")

    def post_finding(self, body):
        self.findings.append(body)
        return 201, {"id": "f1"}


def no_tools(argv, **_):
    return subprocess.CompletedProcess(argv, 1, "", "not here")


def age(path, days, now):
    """Set path and everything under it to be days old (symlinks themselves, never their targets)."""
    t = now - days * DAY
    for d, dirs, files in os.walk(path, topdown=False):
        for n in dirs + files:
            os.utime(os.path.join(d, n), (t, t), follow_symlinks=False)
    os.utime(path, (t, t), follow_symlinks=False)


class Base(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(sweep, "opsctl.sweep is missing")
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        h = self.h = os.path.realpath(self.tmp.name)
        self.now = time.time()
        self.sd = os.path.join(h, ".local", "state", "opsctl")
        self.root = os.path.join(h, "code")
        self.other_sd = os.path.join(h, ".local", "state", "opsctl-hub")
        self.other_root = os.path.join(h, "code-hub")
        self.tmpd = os.path.join(h, "tmp")
        self.proc = os.path.join(h, "proc")
        for d in (self.sd, self.root, self.other_sd, self.other_root, self.tmpd, self.proc):
            os.makedirs(d)
        self.hub = Hub([{"id": LIVE, "state": "building"}, {"id": DONE, "state": "done"},
                        {"id": DONE2, "state": "dead"}])
        self.out = io.StringIO()
        self.kills = []
        self.tools = no_tools

    def folder(self, path, days, files=("f",)):
        os.makedirs(path, exist_ok=True)
        for n in files:
            with open(os.path.join(path, n), "w") as f:
                f.write("x" * 1024)
        age(path, days, self.now)
        return path

    def sweep(self, dry_run=False, **kw):
        args = dict(out=self.out, run=lambda argv, **k: self.tools(argv, **k), proc_root=self.proc,
                    kill=lambda pid, sig: self.kills.append((pid, sig)),
                    other_roots=[self.other_sd, self.other_root], home=self.h, tmp_dir=self.tmpd, lane="personal",
                    stop_wait=0)
        args.update(kw)
        return sweep.run(self.hub, self.sd, self.root, self.now, dry_run=dry_run, **args)

    def plans(self):
        return sorted(glob.glob(os.path.join(self.sd, "sweep", "plan-*.json")))


class QualifyTmpTest(Base):
    def qualify(self):
        q = os.path.join(self.sd, "qualify")
        other = self.folder(os.path.join(self.other_sd, "qualify", DONE2), 5)
        return {"old_done": self.folder(os.path.join(q, DONE), 3), "old_live": self.folder(os.path.join(q, LIVE), 3),
                "new_done": self.folder(os.path.join(q, "44444444-done"), 1), "other": other}

    def test_only_an_old_qualify_folder_of_a_job_not_live_goes(self):
        self.hub.all.append({"id": "44444444-done", "state": "done"})
        f = self.qualify()
        link = os.path.join(self.sd, "qualify", DONE2)
        os.symlink(f["other"], link)
        self.assertEqual(self.sweep(), 0)
        self.assertFalse(os.path.exists(f["old_done"]))
        for k in ("old_live", "new_done", "other"):
            self.assertTrue(os.path.isdir(f[k]), k)
        self.assertTrue(os.path.islink(link))

    def test_newest_file_within_two_levels_sets_the_age(self):
        d = self.folder(os.path.join(self.sd, "qualify", DONE), 3)
        sub = self.folder(os.path.join(d, "a"), 3)
        with open(os.path.join(sub, "fresh"), "w") as f:
            f.write("x")
        self.sweep()
        self.assertTrue(os.path.isdir(d))

    def test_listener_slot_keeps_a_job_the_hub_calls_done(self):
        d = self.folder(os.path.join(self.sd, "qualify", DONE), 3)
        state.save(self.sd, {"listener": {"slots": {DONE: {"role": "qualifier", "pid": None}}}})
        self.sweep()
        self.assertTrue(os.path.isdir(d))

    def test_dry_run_removes_nothing_and_writes_the_plan(self):
        f = self.qualify()
        self.assertEqual(self.sweep(dry_run=True), 0)
        self.assertTrue(os.path.isdir(f["old_done"]))
        plan = json.load(open(self.plans()[-1]))
        targets = [i["target"] for i in plan["items"]]
        self.assertIn(f["old_done"], targets)
        self.assertNotIn(f["old_live"], targets)
        item = [i for i in plan["items"] if i["target"] == f["old_done"]][0]
        self.assertEqual(item["kind"], "qualify")
        self.assertGreater(item["size_mb"], 0)
        self.assertTrue(item["reason"])

    def test_hub_down_removes_nothing(self):
        f = self.qualify()
        self.hub.down = True
        self.sweep()
        self.assertTrue(os.path.isdir(f["old_done"]))
        self.assertIn("hub", self.out.getvalue())

    def test_tmp_entries(self):
        uid = os.getuid()
        keep = [self.folder(os.path.join(self.sd, "tmp", "new"), 0.5),
                self.folder(os.path.join(self.tmpd, "other-x"), 3),
                self.folder(os.path.join(self.tmpd, "claude-%d" % uid), 3),
                self.folder(os.path.join(self.tmpd, "claude-" + LIVE), 3),
                self.folder(os.path.join(self.tmpd, "opsctl-new"), 1 / 24)]
        gone = [self.folder(os.path.join(self.sd, "tmp", "old"), 2),
                self.folder(os.path.join(self.tmpd, "opsctl-x"), 2),
                self.folder(os.path.join(self.tmpd, "playwright123"), 2)]
        log = os.path.join(self.tmpd, "claude-lint.log")
        with open(log, "w") as f:
            f.write("x")
        age(log, 2, self.now)
        gone.append(log)
        self.sweep()
        for p in keep:
            self.assertTrue(os.path.exists(p), p)
        for p in gone:
            self.assertFalse(os.path.exists(p), p)

    def test_tmp_kit_prefixes_go_after_two_hours(self):
        hours = 3 / 24
        kit = [self.folder(os.path.join(self.tmpd, n), hours)
               for n in ("uiforge-x", "ui-forge-J2", "node-compile-cache", "ops-hub-y")]
        bundle = self.folder(os.path.join(self.tmpd, "bundle"), hours)
        self.sweep(dry_run=True)
        targets = [i["target"] for i in json.load(open(self.plans()[-1]))["items"]]
        for p in kit:
            self.assertIn(p, targets)
        self.assertNotIn(bundle, targets)

    def test_tmp_live_job_folder_kept(self):
        live, dead = "aaaaaaaa-1111-4111-8111-111111111111", "bbbbbbbb-2222-4222-8222-222222222222"
        self.hub.all.append({"id": live, "state": "building"})
        keep = self.folder(os.path.join(self.sd, "tmp", live), 3 / 24)
        gone = self.folder(os.path.join(self.sd, "tmp", dead), 3 / 24)
        self.sweep(dry_run=True)
        targets = [i["target"] for i in json.load(open(self.plans()[-1]))["items"]]
        self.assertIn(gone, targets)
        self.assertNotIn(keep, targets)

    def test_AC_1_3_short_and_full_job_folders(self):
        live, dead = "aaaaaaaa-1111-4111-8111-111111111111", "bbbbbbbb-2222-4222-8222-222222222222"
        twin = "aaaaaaaa-2222-4222-8222-222222222222"  # done, but its short name is the live job's
        self.hub.all += [{"id": live, "state": "building"}, {"id": twin, "state": "done"}]
        tmp = os.path.join(self.sd, "tmp")
        keep = [self.folder(os.path.join(tmp, n), 3 / 24) for n in (live, live[:8])]
        gone = [self.folder(os.path.join(tmp, n), 3 / 24) for n in (dead, dead[:8])]
        self.sweep()
        for p in keep:
            self.assertTrue(os.path.exists(p), p)
        for p in gone:
            self.assertFalse(os.path.exists(p), p)

    def test_plan_files_keep_the_last_ten(self):
        for n in range(12):
            self.now += 60
            self.sweep(dry_run=True)
        self.assertEqual(len(self.plans()), 10)

    def test_a_second_sweep_is_busy(self):
        d = self.folder(os.path.join(self.sd, "qualify", DONE), 3)
        os.makedirs(os.path.join(self.sd, "sweep"), exist_ok=True)
        fd = os.open(os.path.join(self.sd, "sweep", ".lock"), os.O_RDWR | os.O_CREAT)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.assertEqual(self.sweep(), 0)
        self.assertIn("busy", self.out.getvalue())
        self.assertTrue(os.path.isdir(d))


def git_only(argv, **kw):
    return subprocess.run(argv, **kw) if argv[0] == "git" else no_tools(argv)


class WorktreeSessionTest(Base):
    def setUp(self):
        super().setUp()
        self.tools = git_only
        seed = os.path.join(self.h, "seed")
        os.makedirs(seed)
        git(seed, "init", "-q", "-b", "main")
        git(seed, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "init")
        self.clone = os.path.join(self.root, "r")
        git(self.h, "clone", "-q", seed, self.clone)
        self.wt = os.path.join(self.root, ".wt", "r")
        self.registered = os.path.join(self.wt, DONE)
        git(self.clone, "worktree", "add", "-q", "-b", "ops/" + DONE, self.registered)
        self.unreg_done = self.folder(os.path.join(self.wt, DONE2), 10)
        self.unreg_live = self.folder(os.path.join(self.wt, LIVE), 10)
        self.orphan = self.folder(os.path.join(self.root, ".wt", "foo", "55555555-x"), 10)
        self.projects = os.path.join(self.h, ".claude", "projects")

    def session(self, path, days):
        return self.folder(os.path.join(self.projects, sweep.session_dir_name(path)), days, files=("s.jsonl",))

    def test_only_unregistered_and_orphan_worktree_folders_go(self):
        self.sweep()
        self.assertFalse(os.path.exists(self.unreg_done))
        self.assertFalse(os.path.exists(os.path.dirname(self.orphan)))
        self.assertTrue(os.path.isdir(self.registered))
        self.assertTrue(os.path.isdir(self.unreg_live))
        self.assertTrue(os.path.isdir(self.clone))

    def test_a_worktree_of_another_clone_is_never_removed(self):
        other = os.path.join(self.root, ".wt", "devops", "pp-poll")
        git(self.clone, "worktree", "add", "-q", "-b", "pp", other)
        foreign = os.path.join(self.wt, "66666666-foreign")
        git(self.clone, "worktree", "add", "-q", "-b", "fx", foreign)
        os.rename(os.path.join(self.root, "r"), os.path.join(self.root, "r2"))  # its clone moves away
        os.makedirs(self.clone)
        git(self.clone, "init", "-q")
        git(os.path.join(self.root, "r2"), "worktree", "repair", other, foreign)
        self.sweep()
        self.assertTrue(os.path.isdir(other))
        self.assertTrue(os.path.isdir(foreign))
        with open(self.plans()[-1]) as f:
            targets = [i["target"] for i in json.load(f)["items"]]
        self.assertFalse([t for t in targets if t in (other, foreign, os.path.dirname(other))], targets)

    def test_a_busy_repo_lock_keeps_its_worktree_folders(self):
        os.makedirs(os.path.join(self.root, ".wt", ".locks"), exist_ok=True)
        fd = os.open(os.path.join(self.root, ".wt", ".locks", "r"), os.O_RDWR | os.O_CREAT)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.sweep()
        self.assertTrue(os.path.isdir(self.unreg_done))

    def test_dry_run_keeps_worktree_folders(self):
        self.sweep(dry_run=True)
        self.assertTrue(os.path.isdir(self.unreg_done))
        self.assertTrue(os.path.isdir(self.orphan))

    def test_only_old_sessions_of_gone_job_folders_go(self):
        gone = self.session(os.path.join(self.wt, "66666666-gone"), 8)
        gone_q = self.session(os.path.join(self.sd, "qualify", "77777777-gone"), 8)
        state.save(self.sd, {"listener": {"aux": {"99999999-slot:steven": {"pid": None}}}})
        keep = [self.session(os.path.join(self.wt, "99999999-slot"), 8),
                self.session(os.path.join(self.wt, "88888888-new"), 3),
                self.session(self.registered, 8),
                self.session(os.path.join(self.other_root, ".wt", "r", "66666666-gone"), 8),
                self.session(os.path.join(self.root, "my-own-project"), 30)]
        self.sweep()
        self.assertFalse(os.path.exists(gone))
        self.assertFalse(os.path.exists(gone_q))
        for p in keep:
            self.assertTrue(os.path.isdir(p), p)


OWNER = "milosanokklis-debug"
REPO = OWNER + "/ops-controller"


class GitHubTest(Base):
    def setUp(self):
        super().setUp()
        from tests.test_accounts import FakeGh
        self.gh = FakeGh(self.h + "/g", {})
        self.tools = subprocess.run
        self.env = dict(os.environ, **self.gh.env)
        iso = lambda days: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now - days * DAY))
        empty = {"/actions/runs": {"workflow_runs": []}, "/actions/artifacts": {"artifacts": []},
                 "/actions/caches": {"actions_caches": []}, "/actions/workflows": {"workflows": []}, "/branches": []}
        api = {"repos/%s/%s%s" % (OWNER, n, k): v for n in ("ops-controller", "ops-hub", "ops-pc-agents",
                                                             "personal-planner") for k, v in empty.items()}
        r = "repos/" + REPO
        api[r + "/actions/runs"] = {"workflow_runs": [
            {"id": 1, "status": "completed", "created_at": iso(31), "workflow_id": 10},
            {"id": 2, "status": "completed", "created_at": iso(29), "workflow_id": 10},
            {"id": 3, "status": "in_progress", "created_at": iso(40), "workflow_id": 10},
            {"id": 4, "status": "queued", "created_at": iso(40), "workflow_id": 10}]}
        api[r + "/actions/artifacts"] = {"artifacts": [
            {"id": 11, "created_at": iso(8), "size_in_bytes": 2 * 1048576},
            {"id": 12, "created_at": iso(6), "size_in_bytes": 2 * 1048576}]}
        api[r + "/actions/caches"] = {"actions_caches": [
            {"id": 21, "last_accessed_at": iso(8), "size_in_bytes": 3 * 1048576},
            {"id": 22, "last_accessed_at": iso(6), "size_in_bytes": 3 * 1048576}]}
        api[r + "/actions/workflows"] = {"workflows": [
            {"id": 10, "path": ".github/workflows/ci.yml", "created_at": iso(200)},
            {"id": 30, "path": ".github/workflows/never.yml", "created_at": iso(200)},
            {"id": 31, "path": ".github/workflows/new.yml", "created_at": iso(10)}]}
        api[r + "/branches"] = [{"name": n, "commit": {"sha": "sha-" + n}} for n in (
            "main", "ops/" + DONE, "ops/" + LIVE, "feat-x", "ops/99999999-pr", "ops/12345678-unknown")]
        self.gh.set("api.json", json.dumps(api))
        self.gh.set("prs.json", json.dumps({REPO + ":ops/99999999-pr": [{"number": 7}]}))
        self.hub.all += [{"id": DONE2 + "b", "state": "dead", "branch": "feat-x", "repo": REPO},
                         {"id": "99999999-pr", "state": "done"}]

    def writes(self):
        return [c["argv"][2:4] for c in self.gh.calls() if c["argv"][:2] == ["api", "-X"]]

    def test_only_over_limit_finished_items_are_deleted(self):
        self.sweep(env=self.env)
        r = "repos/" + REPO
        self.assertEqual(sorted(p for m, p in self.writes() if m == "DELETE"), sorted([
            r + "/actions/runs/1", r + "/actions/artifacts/11", r + "/actions/caches/21",
            r + "/git/refs/heads/ops/" + DONE, r + "/git/refs/heads/feat-x"]))
        tags = [c["argv"] for c in self.gh.calls() if c["argv"][:4] == ["api", "-X", "POST", r + "/git/refs"]]
        self.assertEqual(len(tags), 1)
        self.assertIn("sha=sha-feat-x", tags[0])
        self.assertTrue(any(a.startswith("ref=refs/tags/deleted/feat-x/") for a in tags[0]))

    def test_timestamps_with_fractions_are_read(self):
        api = json.load(open(os.path.join(self.gh.dir, "api.json")))
        old = time.strftime("%Y-%m-%dT%H:%M:%S.123456Z", time.gmtime(self.now - 8 * DAY))
        api["repos/%s/ops-hub/actions/caches" % OWNER] = {"actions_caches": [{"id": 23, "last_accessed_at": old}]}
        self.gh.set("api.json", json.dumps(api))
        self.sweep(env=self.env)
        self.assertIn("repos/%s/ops-hub/actions/caches/23" % OWNER, [p for _, p in self.writes()])
        self.assertNotIn("does not match format", self.out.getvalue())

    def test_dry_run_calls_no_delete(self):
        self.sweep(dry_run=True, env=self.env, lane="hub")
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.hub.findings, [])

    def test_unused_workflow_is_a_finding_on_the_hub_lane(self):
        self.sweep(env=self.env, lane="hub")
        self.assertEqual([f["fingerprint"] for f in self.hub.findings],
                         ["lane-sweep:unused_workflow:%s:.github/workflows/never.yml" % REPO])
        f = self.hub.findings[0]
        self.assertEqual((f["auditor"], f["target"], f["kind"]), ("lane-sweep", REPO, "unused_workflow"))
        self.assertTrue(f["summary"])

    def test_the_last_run_of_each_workflow_is_kept(self):
        api = json.load(open(os.path.join(self.gh.dir, "api.json")))
        r = "repos/%s/ops-hub" % OWNER
        old = lambda d: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now - d * DAY))
        api[r + "/actions/runs"] = {"workflow_runs": [
            {"id": 5, "status": "completed", "created_at": old(60), "workflow_id": 40},
            {"id": 6, "status": "completed", "created_at": old(50), "workflow_id": 40}]}
        self.gh.set("api.json", json.dumps(api))
        self.sweep(env=self.env)
        deleted = [p for _, p in self.writes()]
        self.assertIn(r + "/actions/runs/5", deleted)
        self.assertNotIn(r + "/actions/runs/6", deleted)

    def test_a_finished_job_of_another_repo_keeps_a_same_named_branch(self):
        self.hub.all.append({"id": "44444444-other", "state": "done", "branch": "feat-y", "repo": "ops-hub"})
        api = json.load(open(os.path.join(self.gh.dir, "api.json")))
        api["repos/%s/branches" % REPO].append({"name": "feat-y", "commit": {"sha": "sha-feat-y"}})
        self.gh.set("api.json", json.dumps(api))
        self.sweep(env=self.env)
        self.assertNotIn("repos/%s/git/refs/heads/feat-y" % REPO, [p for _, p in self.writes()])

    def test_a_branch_a_running_job_reuses_is_kept(self):
        self.hub.all.append({"id": "retry-1", "state": "building", "branch": "feat-x"})
        self.sweep(env=self.env)
        self.assertNotIn("repos/%s/git/refs/heads/feat-x" % REPO, [p for _, p in self.writes()])

    def test_a_listener_slot_keeps_the_branch_of_a_job_the_hub_calls_done(self):
        state.save(self.sd, {"listener": {"slots": {DONE: {"role": "builder", "pid": None}}}})
        self.sweep(env=self.env)
        self.assertNotIn("repos/%s/git/refs/heads/ops/%s" % (REPO, DONE), [p for _, p in self.writes()])

    def test_unused_workflow_is_only_reported_elsewhere(self):
        self.sweep(env=self.env, lane="personal")
        self.assertEqual(self.hub.findings, [])
        self.assertIn(".github/workflows/never.yml", self.out.getvalue())
        self.assertNotIn("new.yml", self.out.getvalue())
        self.assertEqual([w["path"] for w in self.hub.sweeps[-1]["details"]["reported"]["workflows"]],
                         [".github/workflows/never.yml"])


class ProcTest(Base):
    """A fake /proc: pid -> (comm, ppid, uid, argv, cwd)."""

    def setUp(self):
        super().setUp()
        self.uid = os.getuid()
        wt = os.path.join(self.root, ".wt", "r")
        self.done_wt, self.live_wt = os.path.join(wt, DONE), os.path.join(wt, LIVE)
        self.app = os.path.join(self.sd, "app")
        self.clone = os.path.join(self.root, "app")
        self.projects = os.path.join(self.h, "projects")
        for d in (self.done_wt, self.live_wt, self.app, self.clone, self.projects, os.path.join(wt, DONE2)):
            os.makedirs(d)
        state.save(self.sd, {"listener": {"slots": {LIVE: {"role": "builder", "pid": 200}}}})
        self.tmux = []

        def tools(argv, **_):
            if argv[:2] == ["tmux", "list-sessions"]:
                return subprocess.CompletedProcess(argv, 0, "s1 %s\ns2 %s\ns3 %s\n" % (
                    self.done_wt, self.live_wt, self.projects), "")
            if argv[:2] == ["tmux", "kill-session"]:
                self.tmux.append(argv)
                return subprocess.CompletedProcess(argv, 0, "", "")
            return no_tools(argv)
        self.tools = tools

    def process(self, pid, comm, ppid, cwd, argv=None, uid=None, unit=None):
        d = os.path.join(self.proc, str(pid))
        os.makedirs(d)
        if unit:
            with open(os.path.join(d, "cgroup"), "w") as f:
                f.write("0::/user.slice/user-1.slice/user@1.service/app.slice/%s\n" % unit)
        with open(os.path.join(d, "stat"), "w") as f:
            f.write("%d (%s) S %d %s %d 0 0\n" % (pid, comm, ppid, " ".join(["0"] * 17), 1000 + pid))
        with open(os.path.join(d, "cmdline"), "w") as f:
            f.write("\0".join(argv or [comm]) + "\0")
        with open(os.path.join(d, "status"), "w") as f:
            u = self.uid if uid is None else uid
            f.write("Name:\t%s\nUid:\t%d\t%d\t%d\t%d\n" % (comm, u, u, u, u))
        os.symlink(cwd, os.path.join(d, "cwd"))

    def world(self):
        self.process(5, "systemd", 1, "/", ["/lib/systemd/systemd", "--user"])
        self.process(50, "bash", 5, self.projects)
        self.process(100, "node", 50, self.done_wt, ["node", "server.js"])           # a done job's worktree
        self.process(101, "claude", 1, self.app, ["claude", "-p"])                    # orphan in the work root
        self.process(107, "chrome", 5, self.app, ["/opt/chrome", "--headless=new"])  # orphan under user systemd
        self.process(150, "python3", 5, self.root, ["python3", "/x/bin/opsctl", "listen"])  # the listener
        self.process(200, "claude", 150, self.live_wt, ["claude"])                    # a live slot
        self.process(102, "chrome", 200, self.app, ["chrome", "--headless"])          # a live slot's child
        self.process(103, "node", 1, self.live_wt, ["node"])                          # in a live worktree
        self.process(104, "vim", 1, self.projects, ["vim"])                           # the owner's editor
        self.process(105, "node", 1, self.projects, ["node", "dev.js"])               # the owner's dev server
        self.process(106, "node", 1, self.app, ["node"], uid=self.uid + 1)            # another user's
        self.process(108, "bash", 1, self.app, ["bash"])                              # not a dev process
        self.process(109, "chrome", 1, self.app, ["chrome"])                          # not headless
        self.process(301, "node", 50, os.path.join(self.root, ".wt", "r", DONE2))     # the sweep's parent
        self.process(300, "python3", 301, os.path.join(self.root, ".wt", "r", DONE2), ["python3", "-m", "x"])

    def kill(self, pid, sig):
        self.kills.append((pid, sig))
        if sig == signal.SIGTERM:
            shutil.rmtree(os.path.join(self.proc, str(pid)))

    def test_only_leftover_processes_and_sessions_are_stopped(self):
        self.world()
        self.sweep(kill=self.kill, me=300)
        self.assertEqual(sorted(self.kills), [(100, signal.SIGTERM), (101, signal.SIGTERM), (107, signal.SIGTERM)])
        self.assertEqual(self.tmux, [["tmux", "kill-session", "-t", "=s1"]])

    def test_a_live_agent_child_and_opsctl_are_never_stopped_even_in_a_done_job_folder(self):
        self.world()
        self.process(110, "node", 200, self.done_wt, ["node"])                   # a live slot's child
        self.process(111, "node", 103, self.done_wt, ["node"])                   # its parent's cwd is live
        self.process(112, "python3", 1, self.done_wt, ["python3", "/x/bin/opsctl", "clean"])
        self.sweep(kill=self.kill, me=300)
        self.assertEqual(sorted(p for p, _ in self.kills), [100, 101, 107])

    def test_a_service_of_another_unit_is_never_an_orphan(self):
        self.world()
        self.process(113, "node", 5, self.app, ["node", "cli.ts", "serve"], unit="ops-pc-concierge.service")
        self.process(114, "node", 5, self.done_wt, ["node"], unit="mine.service")
        self.process(115, "claude", 5, self.app, ["claude"], unit="opsctl-listen.service")
        self.process(116, "chrome", 5, self.app, ["chrome", "--headless"], unit="app-org.chromium.Chromium-1.scope")
        self.sweep(kill=self.kill, me=300)
        self.assertEqual(sorted(p for p, _ in self.kills), [100, 101, 107, 115, 116])

    def test_an_orphan_in_a_clone_or_the_work_root_is_the_owners_and_kept(self):
        self.world()
        self.process(117, "node", 1, self.clone, ["node", "dev.js"])
        self.process(118, "claude", 5, self.root, ["claude"])
        self.sweep(kill=self.kill, me=300)
        self.assertEqual(sorted(p for p, _ in self.kills), [100, 101, 107])

    def test_an_orphan_in_a_live_jobs_state_folders_is_kept_but_not_in_a_dead_jobs(self):
        self.world()
        LIVE, DONE = "aaaaaaaa-1111-2222-3333-444444444444", "bbbbbbbb-1111-2222-3333-444444444444"
        state.save(self.sd, {"listener": {"slots": {LIVE: {"role": "builder", "pid": 200}}}})
        for kind, jid in (("tmp", LIVE), ("local", LIVE), ("attachments", LIVE), ("tmp", DONE), ("local", DONE)):
            os.makedirs(os.path.join(self.sd, kind, jid, "sub"))
        self.process(120, "chrome", 1, os.path.join(self.sd, "tmp", LIVE), ["chrome", "--headless"])
        self.process(121, "node", 5, os.path.join(self.sd, "local", LIVE), ["node"])
        self.process(122, "node", 1, os.path.join(self.sd, "attachments", LIVE, "sub"), ["node"])
        self.process(125, "node", 120, os.path.join(self.sd, "tmp", DONE), ["node"])   # child of a live job's orphan
        self.process(123, "chrome", 1, os.path.join(self.sd, "tmp", DONE), ["chrome", "--headless"])
        self.process(124, "node", 5, os.path.join(self.sd, "local", DONE), ["node"])
        self.sweep(kill=self.kill, me=300)
        self.assertEqual(sorted(p for p, _ in self.kills), [100, 101, 107, 123, 124])

    def test_AC_1_4_an_orphan_in_a_short_tmp_folder_follows_its_job(self):
        self.world()
        live, dead = "aaaaaaaa-1111-4111-8111-111111111111", "bbbbbbbb-2222-4222-8222-222222222222"
        state.save(self.sd, {"listener": {"slots": {live: {"role": "builder", "pid": 200}}}})
        for pid, jid in ((130, live), (131, dead)):
            d = os.path.join(self.sd, "tmp", jid[:8])
            os.makedirs(d)
            self.process(pid, "chrome", 1, d, ["chrome", "--headless"])
        self.sweep(kill=self.kill, me=300)
        stopped = [p for p, _ in self.kills]
        self.assertNotIn(130, stopped)
        self.assertIn(131, stopped)

    def test_a_worktree_of_another_clone_is_no_job_folder(self):
        self.world()
        pp = os.path.join(self.root, ".wt", "r", "pp-poll")
        gitdir = os.path.join(self.h, "planner", ".git", "worktrees", "pp-poll")
        os.makedirs(pp)
        os.makedirs(gitdir)
        with open(os.path.join(pp, ".git"), "w") as f:
            f.write("gitdir: %s\n" % gitdir)
        self.process(119, "node", 1, pp, ["node", "poll.js"])
        self.sweep(kill=self.kill, me=300)
        self.assertNotIn(119, [p for p, _ in self.kills])

    def test_a_process_that_ignores_sigterm_gets_sigkill(self):
        self.process(101, "claude", 1, self.app, ["claude"])
        self.sweep(me=300)
        self.assertEqual(self.kills, [(101, signal.SIGTERM), (101, signal.SIGKILL)])

    def test_dry_run_stops_nothing(self):
        self.world()
        self.sweep(dry_run=True, kill=self.kill, me=300)
        self.assertEqual(self.kills, [])
        self.assertEqual(self.tmux, [])
        self.assertIn("pid 100", self.out.getvalue())

    def test_memory_and_swap_before_and_after(self):
        self.sweep(me=300)
        self.assertRegex(self.out.getvalue(), r"memory [\d.]+% -> [\d.]+%, swap [\d.]+% -> [\d.]+%")


CONTRACT = {"command_id", "dry_run", "freed_count", "freed_mb", "mem_before", "mem_after", "swap_before", "swap_after",
            "details"}


class ReportTest(Base):
    def three(self):
        jobs = ["a%d-done" % n for n in range(3)]
        self.hub.all += [{"id": j, "state": "done"} for j in jobs]
        for j in jobs:
            d = os.path.join(self.sd, "qualify", j)
            os.makedirs(d)
            with open(os.path.join(d, "f"), "wb") as f:
                f.write(b"x" * (2 * 1048576 - 4096))
            age(d, 3, self.now)

    def test_the_report_says_what_was_freed(self):
        self.three()
        self.assertEqual(self.sweep(command_id="c1"), 0)
        self.assertEqual(len(self.hub.sweeps), 1)
        b = self.hub.sweeps[0]
        self.assertLessEqual(set(b), CONTRACT)
        self.assertEqual((b["command_id"], b["dry_run"], b["freed_count"], b["freed_mb"]), ("c1", False, 3, 6))
        for k in ("mem_before", "mem_after", "swap_before", "swap_after"):
            self.assertIsInstance(b[k], (int, float))
            self.assertGreaterEqual(b[k], 0)
        d = b["details"]
        self.assertEqual(d["units"], "pct")
        self.assertEqual(len(d["planned"]), 3)
        self.assertEqual(set(d["planned"][0]), {"kind", "target", "size_mb", "reason"})
        for k in ("skipped", "failed"):
            self.assertIsInstance(d[k], list)
        self.assertEqual(set(d["reported"]), {"unknown_units", "large_caches", "workflows"})

    def test_a_dry_run_reports_nothing_freed(self):
        self.three()
        self.sweep(dry_run=True)
        b = self.hub.sweeps[0]
        self.assertEqual((b["dry_run"], b["freed_count"], b["freed_mb"]), (True, 0, 0))
        self.assertNotIn("command_id", b)
        self.assertEqual(len(b["details"]["planned"]), 3)

    def test_the_hub_down_still_reports_why(self):
        self.three()
        self.hub.down = True
        sweeps = []
        self.hub.post_sweep = sweeps.append
        self.sweep()
        self.assertEqual(sweeps[0]["freed_count"], 0)
        self.assertIn("hub", " ".join(sweeps[0]["details"]["skipped"]))

    def test_the_plan_in_the_report_is_capped(self):
        for n in range(205):
            self.folder(os.path.join(self.sd, "tmp", "t%03d" % n), 3)
        self.sweep(dry_run=True)
        self.assertEqual(len(self.hub.sweeps[0]["details"]["planned"]), 200)

    def test_unknown_units_and_large_caches_are_only_reported(self):
        units = os.path.join(self.h, ".config", "systemd", "user")
        os.makedirs(os.path.join(units, "default.target.wants"))
        for n in ("opsctl-listen.service", "ops-pc-email.timer", "mystery.service"):
            open(os.path.join(units, n), "w").close()
        big = os.path.join(self.h, ".cache", "ms-playwright")
        os.makedirs(big)
        with open(os.path.join(big, "chrome.zip"), "wb") as f:
            f.truncate(2 * 1024 * 1048576)
        os.makedirs(os.path.join(self.h, ".cache", "small"))
        self.sweep()
        r = self.hub.sweeps[0]["details"]["reported"]
        self.assertEqual(r["unknown_units"], ["mystery.service"])
        self.assertEqual([c["path"] for c in r["large_caches"]], [big])
        self.assertGreater(r["large_caches"][0]["size_mb"], 2000)
        self.assertTrue(os.path.exists(os.path.join(big, "chrome.zip")))

    def pending(self):
        p = os.path.join(self.sd, "sweep", "pending.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            json.dump({"command_id": "c7", "claimed_at": "2026-12-05T00:00:00Z"}, f)
        return p

    def test_the_claimed_command_is_answered_and_its_file_removed(self):
        p = self.pending()
        self.sweep()
        self.assertEqual(self.hub.sweeps[0]["command_id"], "c7")
        self.assertFalse(os.path.exists(p))

    def test_a_dry_run_leaves_the_claimed_command_alone(self):
        p = self.pending()
        self.sweep(dry_run=True)
        self.assertNotIn("command_id", self.hub.sweeps[0])
        self.assertTrue(os.path.exists(p))

    def test_a_command_claimed_during_the_run_stays_pending(self):
        p = self.pending()
        post = self.hub.post_sweep

        def newer(body):
            with open(p, "w") as f:
                json.dump({"command_id": "c8", "claimed_at": "2026-12-05T01:00:00Z"}, f)
            return post(body)
        self.hub.post_sweep = newer
        self.sweep()
        self.assertEqual(self.hub.sweeps[0]["command_id"], "c7")
        with open(p) as f:
            self.assertEqual(json.load(f)["command_id"], "c8")

    def test_an_error_mid_run_is_reported_not_fatal(self):
        os.makedirs(os.path.join(self.sd, "sweep", "plan-%s.json" % time.strftime("%Y%m%dT%H%M%SZ",
                                                                               time.gmtime(self.now))))
        self.assertEqual(self.sweep(), 0)
        self.assertEqual(len(self.hub.sweeps), 1)
        self.assertTrue(any("plan-" in f for f in self.hub.sweeps[0]["details"]["failed"]))

    def test_a_failed_report_keeps_the_claimed_command(self):
        p = self.pending()

        def fail(body):
            raise HubError("POST /admin/sweeps: 500", 500)
        self.hub.post_sweep = fail
        self.assertEqual(self.sweep(), 1)
        self.assertTrue(os.path.exists(p))


class GuardTest(ProcTest):
    def test_a_live_agent_pid_guards_its_children_wherever_it_runs(self):
        audit = os.path.join(self.sd, "audit", "a1")
        os.makedirs(audit)
        state.save(self.sd, {"listener": {"audit": {"job": {"id": "a1"}, "pid": 400}}})
        self.process(400, "claude", 1, audit, ["claude"])
        self.process(401, "node", 400, self.done_wt, ["node"])
        self.sweep(kill=self.kill, me=300)
        self.assertNotIn(401, [p for p, _ in self.kills])

    def test_the_other_instance_inside_this_ones_root_is_never_touched(self):
        other = os.path.join(self.root, ".wt", "r", DONE2)
        self.process(120, "node", 50, other, ["node"])
        self.sweep(kill=self.kill, me=300, other_roots=[other])
        self.assertEqual(self.kills, [])
        self.assertTrue(os.path.isdir(other))


class OtherRootsTest(unittest.TestCase):
    def test_each_instance_names_the_other(self):
        self.assertIsNotNone(sweep, "opsctl.sweep is missing")
        with tmpdir() as h:
            base = {"HOME": h, "PATH": os.environ.get("PATH", "")}
            mine = sweep.other_roots(base)
            self.assertIn(os.path.join(h, ".local", "state", "opsctl-hub"), mine)
            self.assertIn(os.path.join(h, "code-hub"), mine)
            self.assertNotIn(os.path.join(h, "code"), mine)
            hub = sweep.other_roots(dict(base, OPSCTL_INSTANCE="hub", OPSCTL_STATE_DIR=h + "/.local/state/opsctl-hub",
                                         OPSCTL_WORK_ROOT=h + "/code-hub"))
            self.assertIn(os.path.join(h, ".local", "state", "opsctl"), hub)
            self.assertIn(os.path.join(h, "code"), hub)
            self.assertNotIn(os.path.join(h, "code-hub"), hub)


if __name__ == "__main__":
    unittest.main()
