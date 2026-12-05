"""`opsctl sweep`: the advanced cleaner for storage, memory and swap (no model). The hub's `sweep` command starts it
through opsctl-sweep.service; the owner runs it by hand, `--dry-run` to only look.

Every run first builds the full plan ({kind, target, size_mb, reason} per item), writes it to
<state dir>/sweep/plan-<UTC stamp>.json (the last 10 are kept), then acts on it kind by kind; a dry run stops there.
Kinds:
- qualify: <state dir>/qualify/<id> of a job that is not live, untouched for QUALIFY_DAYS.
- tmp: <state dir>/tmp/* and this user's $TMPDIR entries named opsctl-*, claude-* or playwright*, untouched for
  TMP_DAYS (Claude Code's own claude-<uid> folder and names holding a live job id are kept).
- wt: <work root>/.wt/<repo> with no clone at <work root>/<repo>, and <work root>/.wt/<repo>/<id> that is not in
  its clone's `git worktree list` and whose job is not live; under the clone's .wt/.locks/<repo> lock (as `opsctl
  clean` and the Preparer), then `git worktree prune`.
- session: ~/.claude/projects/<name> untouched for SESSION_DAYS whose name is the session folder of a job folder
  (<work root>/.wt/<repo>/<id> or <state dir>/qualify/<id>) that is gone and not live.
A folder's age is its newest mtime down to two levels.

The live set is the hub's open jobs plus the listener's slots, aux agents and audit job (with their pids). When the
hub cannot answer, nothing is removed or stopped. It is read again before each kind, and each kind is planned again
then: only what is still in that fresh plan is acted on. A path is acted on only when it resolves strictly inside
this instance's folders (work root, legacy root, state dir; ~/.claude/projects for sessions, $TMPDIR for tmp) and
not inside the other instance's work root or state dir; a symlink is never followed.
"""
import fcntl
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

from opsctl import state
from opsctl.cleaner import repo_lock, session_dir_name
from opsctl.hub import HubError

DAY = 86400
QUALIFY_DAYS = 2
TMP_DAYS = 1
SESSION_DAYS = 7
RUN_DAYS = 30
ARTIFACT_DAYS = 7
CACHE_DAYS = 7
WORKFLOW_IDLE_DAYS = 90
DAYS = {"qualify": QUALIFY_DAYS, "tmp": TMP_DAYS, "session": SESSION_DAYS, "run": RUN_DAYS,
        "artifact": ARTIFACT_DAYS, "cache": CACHE_DAYS, "workflow": WORKFLOW_IDLE_DAYS}
KEEP_PLANS = 10
STOP_WAIT = 10
TMP_PREFIXES = ("opsctl-", "claude-", "playwright")
ORDER = ("qualify", "tmp", "wt", "session")


def newest(path):
    """The newest mtime of path and what lies under it, two levels down at most; symlinks are not followed."""
    best = os.lstat(path).st_mtime
    level = [path] if os.path.isdir(path) and not os.path.islink(path) else []
    for _ in range(2):
        nxt = []
        for d in level:
            for e in os.scandir(d):
                best = max(best, e.stat(follow_symlinks=False).st_mtime)
                if e.is_dir(follow_symlinks=False):
                    nxt.append(e.path)
        level = nxt
    return best


def size_mb(path):
    total = os.lstat(path).st_size
    if os.path.isdir(path) and not os.path.islink(path):
        for d, dirs, files in os.walk(path):
            for n in dirs + files:
                try:
                    total += os.lstat(os.path.join(d, n)).st_size
                except OSError:
                    pass
    return round(total / 1048576.0, 3)


class Sweep:
    def __init__(self, hub, state_dir, work_root, now, out=None, run=subprocess.run, proc_root="/proc", kill=os.kill,
                 other_roots=(), legacy_root=None, home=None, tmp_dir=None, github=None, lane=None, env=None,
                 days=None, uid=None, me=None, stop_wait=STOP_WAIT):
        self.hub, self.sd, self.root, self.now, self.out = hub, state_dir, work_root, now, out or sys.stdout
        self.run, self.proc_root, self.kill, self.github, self.lane = run, proc_root, kill, github, lane
        self.env = dict(os.environ if env is None else env, GIT_TERMINAL_PROMPT="0")
        self.home = home or os.path.expanduser("~")
        self.tmp_dir = tmp_dir or self.env.get("TMPDIR") or "/tmp"
        self.roots = [os.path.realpath(p) for p in (work_root, legacy_root, state_dir) if p]
        self.others = [os.path.realpath(p) for p in other_roots if p]
        self.days = dict(DAYS, **(days or {}))
        self.uid = os.getuid() if uid is None else uid
        self.me = os.getpid() if me is None else me
        self.stop_wait = stop_wait
        self.why = None  # why nothing is removed: the hub could not say which jobs are live
        self.skipped, self.failed = [], []
        self.freed_count, self.freed_mb = 0, 0.0

    def say(self, s):
        self.out.write("sweep: %s\n" % s)

    # ---- the live set and the path guard
    def live(self):
        """(live job ids, live agent pids), or None when the hub cannot say (self.why says why)."""
        li = state.load(self.sd).get("listener") or {}
        try:
            jobs = self.hub.jobs(open_only=True) or []
        except HubError as e:
            self.why = "the hub cannot say which jobs are live (%s)" % e
            return None
        ids = {str(j.get("id")) for j in jobs if isinstance(j, dict)}
        agents = [(k, v) for part in ("slots", "aux") for k, v in (li.get(part) or {}).items()]
        audit = li.get("audit") if isinstance(li.get("audit"), dict) else {}
        if (audit.get("job") or {}).get("id"):
            agents.append((str(audit["job"]["id"]), audit))
        ids |= {str(k).split(":")[0] for k, _ in agents}
        pids = {v["pid"] for _, v in agents if isinstance(v, dict) and isinstance(v.get("pid"), int)}
        return ids, pids

    def inside(self, path, extra=()):
        rp = os.path.realpath(path)
        under = lambda r: rp == r or rp.startswith(r + os.sep)
        return (any(rp.startswith(r + os.sep) for r in self.roots + list(extra))
                and not any(under(o) for o in self.others))

    def own(self, path, extra=()):
        """True when path is no symlink and resolves inside this instance's folders; else skipped, with a note."""
        if os.path.islink(path):
            self.skipped.append("%s: a symlink, never followed" % path)
            return False
        if self.inside(path, extra):
            return True
        self.skipped.append("%s: resolves to %s, outside this instance's folders" % (path, os.path.realpath(path)))
        return False

    def old(self, path, kind):
        try:
            return newest(path) < self.now - self.days[kind] * DAY
        except OSError as e:
            self.failed.append("%s: age unreadable (%s)" % (path, e))
            return False

    def item(self, kind, target, reason, size=None, **extra):
        if size is None:
            try:
                size = size_mb(target)
            except OSError:
                size = 0.0
        return dict(kind=kind, target=target, size_mb=size, reason=reason, **extra)

    @staticmethod
    def entries(d):
        return sorted(os.path.join(d, n) for n in os.listdir(d)) if os.path.isdir(d) else []

    # ---- kinds: plan_<kind>(live) -> [item]
    def plan_qualify(self, live):
        out = []
        for d in self.entries(os.path.join(self.sd, "qualify")):
            jid = os.path.basename(d)
            if jid not in live[0] and self.old(d, "qualify") and self.own(d):
                out.append(self.item("qualify", d, "job %s not live, untouched %d+ days" % (jid, self.days["qualify"]),
                                     job=jid))
        return out

    def plan_tmp(self, live):
        out = []
        why = "untouched %d+ days" % self.days["tmp"]
        for p in self.entries(os.path.join(self.sd, "tmp")):
            if self.old(p, "tmp") and self.own(p):
                out.append(self.item("tmp", p, why))
        mine = "claude-%d" % self.uid  # Claude Code's own temp folder, shared by every session of this user
        for p in self.entries(self.tmp_dir):
            n = os.path.basename(p)
            try:
                owner = os.lstat(p).st_uid
            except OSError:
                continue
            if (owner != self.uid or not n.startswith(TMP_PREFIXES) or n == mine
                    or any(j in n for j in live[0]) or os.path.islink(p)):
                continue
            if self.old(p, "tmp") and self.own(p, extra=[os.path.realpath(self.tmp_dir)]):
                out.append(self.item("tmp", p, why))
        return out

    def registered(self, clone):
        """The realpaths of the clone's worktrees, or None when git cannot say."""
        try:
            p = self.run(["git", "worktree", "list", "--porcelain"], cwd=clone, stdin=subprocess.DEVNULL,
                         capture_output=True, text=True, timeout=60, env=self.env)
        except (OSError, subprocess.SubprocessError) as e:
            p = subprocess.CompletedProcess([], 1, "", str(e))
        if p.returncode != 0:
            self.failed.append("%s: git worktree list failed (%s)" % (clone, (p.stderr or "").strip()[:300]))
            return None
        return {os.path.realpath(line[len("worktree "):]) for line in p.stdout.splitlines()
                if line.startswith("worktree ")}

    def plan_wt(self, live, only=None):
        out = []
        for d in self.entries(os.path.join(self.root, ".wt")):
            name = os.path.basename(d)
            if name.startswith(".") or only not in (None, name) or os.path.islink(d):
                continue
            clone = os.path.join(self.root, name)
            subs = self.entries(d)
            if not os.path.isdir(os.path.join(clone, ".git")):
                held = sorted(os.path.basename(w) for w in subs if os.path.basename(w) in live[0])
                if held:
                    self.skipped.append("%s: no clone, but holds live job folder(s) %s" % (d, ", ".join(held)))
                elif self.own(d):
                    out.append(self.item("wt", d, "orphan: no clone at %s" % clone, repo=name))
                continue
            reg = self.registered(clone)
            for w in subs if reg is not None else []:
                jid = os.path.basename(w)
                if jid not in live[0] and os.path.realpath(w) not in reg and self.own(w):
                    out.append(self.item("wt", w, "not a worktree of %s, job %s not live" % (clone, jid),
                                         repo=name, job=jid))
        return out

    def plan_session(self, live):
        projects = os.path.join(self.home, ".claude", "projects")
        wt, q = os.path.join(self.root, ".wt"), os.path.join(self.sd, "qualify")
        prefixes = (session_dir_name(wt) + "-", session_dir_name(q) + "-")
        here = [session_dir_name(d) for d in glob.glob(os.path.join(wt, "*", "*")) + glob.glob(os.path.join(q, "*"))]
        held = ["-%s-" % re.sub(r"[^A-Za-z0-9-]", "-", j) for j in live[0]]
        out = []
        for d in self.entries(projects):
            n = os.path.basename(d)
            if (not n.startswith(prefixes) or any(n == x or n.startswith(x + "-") for x in here)
                    or any(h in n + "-" for h in held)):
                continue  # the name is lossy (session_dir_name): any doubt keeps it
            if self.old(d, "session") and self.own(d, extra=[os.path.realpath(projects)]):
                out.append(self.item("session", d, "sessions of a gone job folder, untouched %d+ days"
                                     % self.days["session"]))
        return out

    def plan(self):
        live = self.live()
        if live is None:
            return []
        items = []
        for kind in ORDER:
            items += getattr(self, "plan_" + kind)(live)
        return items

    # ---- acting
    def remove(self, path):
        try:
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
            return True
        except OSError as e:
            self.failed.append("%s: not removed (%s)" % (path, e))
            return False

    def done(self, it):
        self.freed_count += 1
        self.freed_mb += it["size_mb"]
        self.say("removed %s %s (%.1f MB)" % (it["kind"], it["target"], it["size_mb"]))

    def apply(self, items, fresh):
        """Remove the items still in the fresh plan of their kind."""
        keys = {(i["target"], i.get("start")) for i in fresh}
        for it in items:
            if (it["target"], it.get("start")) not in keys:
                self.skipped.append("%s: no longer safe to remove" % it["target"])
            elif self.remove(it["target"]):
                self.done(it)

    def act_wt(self, items, live):
        for repo in sorted({i["repo"] for i in items}):
            path = os.path.join(self.root, ".wt", ".locks", repo)
            try:
                fd = repo_lock(path)
            except OSError as e:
                self.failed.append("%s: lock: %s" % (path, e))
                continue
            if fd is None:
                self.skipped.append("%s: repo busy (a worktree is being set up)" % repo)
                continue
            try:
                self.apply([i for i in items if i["repo"] == repo], self.plan_wt(live, only=repo))
                clone = os.path.join(self.root, repo)
                if os.path.isdir(os.path.join(clone, ".git")):
                    self.run(["git", "worktree", "prune"], cwd=clone, stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, timeout=60, env=self.env)
            finally:
                os.close(fd)

    def act(self, plan):
        for kind in ORDER:
            items = [i for i in plan if i["kind"] == kind]
            if not items:
                continue
            live = self.live()
            if live is None:
                self.skipped.append("%d item(s) of kind %s and later: %s" % (len(items), kind, self.why))
                return
            if kind == "wt":
                self.act_wt(items, live)
            else:
                self.apply(items, getattr(self, "plan_" + kind)(live))


def write_plan(state_dir, now, items):
    d = os.path.join(state_dir, "sweep")
    os.makedirs(d, mode=0o700, exist_ok=True)
    p = os.path.join(d, "plan-%s.json" % time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now)))
    with open(p, "w") as f:
        json.dump({"at": now, "items": items}, f, indent=1)
    for old in sorted(glob.glob(os.path.join(d, "plan-*.json")))[:-KEEP_PLANS]:
        os.remove(old)
    return p


def run(hub, state_dir, work_root, now, dry_run=False, out=None, **kw):
    """One sweep; rc 0 when it went through (or another sweep is running)."""
    out = out or sys.stdout
    d = os.path.join(state_dir, "sweep")
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd = os.open(os.path.join(d, ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            out.write("sweep: busy, another sweep is running\n")
            return 0
        s = Sweep(hub, state_dir, work_root, now, out=out, **kw)
        plan = s.plan()
        if s.why:
            s.say("nothing removed: " + s.why)
        s.say("plan %s: %d item(s)" % (write_plan(state_dir, now, plan), len(plan)))
        for it in plan:
            s.say("%s %s %s (%.1f MB): %s" % ("would remove" if dry_run else "plan", it["kind"], it["target"],
                                              it["size_mb"], it["reason"]))
        if not dry_run:
            s.act(plan)
        for f in s.failed:
            s.say("failed: " + f)
        return 1 if s.failed else 0
    finally:
        os.close(fd)
