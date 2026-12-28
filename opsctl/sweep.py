"""`opsctl sweep`: the advanced cleaner for storage, memory and swap (no model). The hub's `sweep` command starts it
through opsctl-sweep.service; the owner runs it by hand, `--dry-run` to only look.

Every run first builds the full plan ({kind, target, size_mb, reason} per item), writes it to
<state dir>/sweep/plan-<UTC stamp>.json (the last 10 are kept), then acts on it kind by kind; a dry run stops there.
Kinds:
- qualify: <state dir>/qualify/<id> of a job that is not live, untouched for QUALIFY_DAYS.
- tmp: <state dir>/tmp/<tmp_name(job id)> (an agent's TMPDIR, agents.env; the full id before that) of a job that is not live, untouched for TMP_HOURS;
  other <state dir>/tmp/* untouched for TMP_DAYS; this user's $TMPDIR entries named with a TMP_PREFIXES prefix
  (opsctl-, claude-, playwright, the kit's uiforge-, ui-forge-, verify-, tdd-check., and ops-hub-, access-,
  node-compile-cache), untouched for TMP_HOURS (Claude Code's own claude-<uid> folder and names holding a live job
  id are kept; generic names such as bundle or assets never go). `opsctl watchdog` runs this kind alone every 30
  minutes (tmp_pass).
- wt: <work root>/.wt/<repo> with no clone at <work root>/<repo>, and <work root>/.wt/<repo>/<id> that is not in
  its clone's `git worktree list` and whose job is not live; a worktree another clone still has is never removed.
  Under the clone's .wt/.locks/<repo> lock (as `opsctl
  clean` and the Preparer), then `git worktree prune`.
- session: ~/.claude/projects/<name> untouched for SESSION_DAYS whose name is the session folder of a job folder
  (<work root>/.wt/<repo>/<id> or <state dir>/qualify/<id>) that is gone and not live.
- run, artifact, cache (each hub repo, through gh with the repo's mapped account): completed Actions runs created
  RUN_DAYS ago, artifacts created ARTIFACT_DAYS ago, caches last used CACHE_DAYS ago; a run that is not completed,
  and each workflow's newest run (its last-use date for the unused-workflow finding), never goes. At most MAX_ITEMS of each are read per repo.
- branch: a hub repo's ops/<id> or a job's `branch` on origin whose job the hub lists as done, failed or dead (so an
  unknown or other lane's job keeps it), that is not live and has no open PR; the tip of a job not done is first
  tagged deleted/<branch>/<YYYY-MM-DD>, as `opsctl clean` does.
- proc: this user's processes whose cwd is inside a job folder (<work root>/.wt/<repo>/<id>, <state dir>/qualify/<id>)
  of a job that is not live, and orphans (parent pid 1 or this user's systemd) that are claude, node or a dev server,
  or a headless Chrome, Chromium or Playwright browser, with their cwd under <work root>/.wt or the state dir (an
  orphan in a clone or the work root itself may be the owner's). Never: the
  sweep and its ancestors, any opsctl process (the listener), a live agent pid and its descendants, a process whose
  cwd or an ancestor's cwd is a live job's folder (also <state dir>/tmp|local|attachments/<id>), a process of a systemd service other than opsctl's (its own
  unit runs it), a process whose cwd is outside this instance's folders (the owner's own apps). SIGTERM, then SIGKILL after STOP_WAIT seconds; a screen session's server is such a process.
- tmux: tmux sessions whose pane path is inside the folder of a job that is not live (`tmux kill-session`).
A folder's age is its newest mtime down to two levels.

Only reported, never removed: workflows of a hub repo with no run in WORKFLOW_IDLE_DAYS (or never run), sent as
findings (auditor lane-sweep) from a hub-lane device after a real run; unit files in the user's systemd dir that are
not opsctl's or ops-pc's; folders in ~/.cache and ~/.npm over CACHE_MB.

Every run ends with a report to POST /admin/sweeps (contract v3.42): what it freed (count, MB), memory and swap use
(percent) before and after, and details {planned (the first PLAN_CAP), skipped, failed, reported, units: "pct"}.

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
import signal
import subprocess
import sys
import time
from calendar import timegm
from types import SimpleNamespace
from urllib.parse import quote

from opsctl import checksite, metrics, ref_delete, state
from opsctl.accounts import AccountError
from opsctl.cleaner import repo_lock, session_dir_name
from opsctl.footprint import HUB_OWNER, HUB_REPOS
from opsctl.hub import HubError

DAY = 86400
QUALIFY_DAYS = 2
TMP_DAYS = 1
TMP_HOURS = 2
SESSION_DAYS = 7
RUN_DAYS = 30
ARTIFACT_DAYS = 7
CACHE_DAYS = 7
WORKFLOW_IDLE_DAYS = 90
DAYS = {"qualify": QUALIFY_DAYS, "tmp": TMP_DAYS, "session": SESSION_DAYS, "run": RUN_DAYS,
        "artifact": ARTIFACT_DAYS, "cache": CACHE_DAYS, "workflow": WORKFLOW_IDLE_DAYS}
MAX_ITEMS = 1000
FINISHED = ("done", "failed", "dead")
KEEP_PLANS = 10
PLAN_CAP = 200
NOTE_CAP = 100
CACHE_MB = 1024
KNOWN_UNITS = ("opsctl-", "ops-pc-")
STOP_WAIT = 10
TMP_PREFIXES = ("opsctl-", "claude-", "playwright", "uiforge-", "ui-forge-", "ops-hub-", "verify-", "tdd-check.",
                "access-", "node-compile-cache")
JOB_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
SHORT_ID = re.compile(r"^[0-9a-f]{8}$")
DEV = ("claude", "node", "npm", "npx", "next", "next-server", "vite")
BROWSERS = ("chrome", "chromium", "chromium-browser", "headless_shell", "chrome-headless-shell")
LOCAL = ("proc", "tmux", "site", "qualify", "tmp", "wt", "session")
ORDER = LOCAL + ("run", "artifact", "cache", "branch")


class SweepError(Exception):
    pass


def _ts(iso):
    return timegm(time.strptime(re.sub(r"\.\d+Z$", "Z", iso), "%Y-%m-%dT%H:%M:%SZ"))  # caches carry microseconds


def gitdir(path):
    """The gitdir path names when it is a git worktree whose clone still has it, else None."""
    try:
        with open(os.path.join(path, ".git")) as f:
            line = f.readline()
    except OSError:
        return None
    d = line[len("gitdir: "):].strip()
    return d if line.startswith("gitdir: ") and os.path.isdir(d) else None


def _mb(n):
    return round((n or 0) / 1048576.0, 3)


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


def tmp_name(job_id):
    """The job's folder under <state dir>/tmp: short, because Chrome's socket under TMPDIR has a 107-byte limit."""
    return job_id[:8] if JOB_ID.match(job_id) else job_id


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
        self.reported = {"unknown_units": [], "large_caches": [], "workflows": []}
        self.gh_envs = {}

    def say(self, s):
        self.out.write("sweep: %s\n" % s)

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
        ids |= {tmp_name(i) for i in ids}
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

    def old(self, path, kind, secs=None):
        try:
            return newest(path) < self.now - (self.days[kind] * DAY if secs is None else secs)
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

    def plan_qualify(self, live):
        out = []
        for d in self.entries(os.path.join(self.sd, "qualify")) + self.entries(os.path.join(self.sd, "taskmaster")):
            jid = os.path.basename(d)
            if jid not in live[0] and self.old(d, "qualify") and self.own(d):
                out.append(self.item("qualify", d, "job %s not live, untouched %d+ days" % (jid, self.days["qualify"]),
                                     job=jid))
        return out

    def plan_tmp(self, live):
        out = []
        why = "untouched %d+ days" % self.days["tmp"]
        hours = "untouched %d+ hours" % TMP_HOURS
        for p in self.entries(os.path.join(self.sd, "tmp")):
            n = os.path.basename(p)
            if n in live[0]:
                continue
            if JOB_ID.match(n) or SHORT_ID.match(n):
                if self.old(p, "tmp", TMP_HOURS * 3600) and self.own(p):
                    out.append(self.item("tmp", p, "job %s not live, %s" % (n, hours), job=n))
            elif self.old(p, "tmp") and self.own(p):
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
            if self.old(p, "tmp", TMP_HOURS * 3600) and self.own(p, extra=[os.path.realpath(self.tmp_dir)]):
                out.append(self.item("tmp", p, hours))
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
                held = sorted(os.path.basename(w) for w in subs if os.path.basename(w) in live[0] or gitdir(w))
                if held:
                    self.skipped.append("%s: no clone, but holds live job folder(s) or worktrees of another clone: "
                                        "%s" % (d, ", ".join(held)))
                elif self.own(d):
                    out.append(self.item("wt", d, "orphan: no clone at %s" % clone, repo=name))
                continue
            reg = self.registered(clone)
            for w in subs if reg is not None else []:
                jid = os.path.basename(w)
                if os.path.realpath(w) in reg or jid in live[0]:
                    continue
                if gitdir(w):
                    self.skipped.append("%s: a worktree of another clone" % w)
                elif self.own(w):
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

    def procs(self):
        """{pid: {comm, ppid, start, uid, argv, cwd}} of every readable process (cwd None when unreadable)."""
        t = {}
        for n in os.listdir(self.proc_root) if os.path.isdir(self.proc_root) else []:
            if not n.isdigit():
                continue
            d = os.path.join(self.proc_root, n)
            try:
                with open(os.path.join(d, "stat")) as f:
                    st = f.read()
                rest = st[st.rindex(")") + 2:].split()
                with open(os.path.join(d, "status")) as f:
                    uid = int(re.search(r"^Uid:\s+(\d+)", f.read(), re.M).group(1))
                with open(os.path.join(d, "cmdline"), "rb") as f:
                    argv = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
                p = {"comm": st[st.index("(") + 1:st.rindex(")")], "ppid": int(rest[1]), "start": rest[19],
                     "uid": uid, "argv": argv, "cwd": None, "unit": None}
            except (OSError, ValueError, AttributeError, IndexError):
                continue
            try:
                with open(os.path.join(d, "cgroup")) as f:
                    p["unit"] = f.read().strip().splitlines()[-1].rsplit("/", 1)[-1]
            except (OSError, IndexError):
                pass
            try:
                cwd = os.readlink(os.path.join(d, "cwd"))
                p["cwd"] = cwd[:-len(" (deleted)")] if cwd.endswith(" (deleted)") else cwd
            except OSError:
                pass
            t[int(n)] = p
        return t

    def job_of(self, path):
        """The job id of the job folder path lies in, or None."""
        if not path:
            return None
        rp = os.path.realpath(path)
        for base, depth in ((os.path.join(self.root, ".wt"), 2), (os.path.join(self.sd, "qualify"), 1)):
            rel = os.path.relpath(rp, os.path.realpath(base)).split(os.sep)
            if rel[0] not in ("..", ".") and len(rel) >= depth:
                return rel[depth - 1]
        return None

    def state_job(self, path):
        """The live-guard name of <state dir>/(tmp|local|attachments)/<id>[/...] that path lies in, or None."""
        if not path:
            return None
        rp = os.path.realpath(path)
        for kind in ("tmp", "local", "attachments"):
            rel = os.path.relpath(rp, os.path.realpath(os.path.join(self.sd, kind))).split(os.sep)
            if rel[0] not in ("..", "."):
                return rel[0]
        return None

    def foreign(self, path):
        """True when path lies in <work root>/.wt/<repo>/<name> that is a worktree of a clone other than <repo>'s."""
        wt = os.path.realpath(os.path.join(self.root, ".wt"))
        rel = os.path.relpath(os.path.realpath(path), wt).split(os.sep)
        if rel[0] in ("..", ".") or len(rel) < 2:
            return False
        g = gitdir(os.path.join(wt, rel[0], rel[1]))
        own = os.path.realpath(os.path.join(self.root, rel[0], ".git"))
        return bool(g) and not os.path.realpath(g).startswith(own + os.sep)

    @staticmethod
    def leftover(p):
        names = {p["comm"]} | ({os.path.basename(p["argv"][0])} if p["argv"] else set())
        headless = any(a.startswith("--headless") for a in p["argv"])
        return bool(names & set(DEV)) or headless and bool(
            names & set(BROWSERS) or any("playwright" in a for a in p["argv"]))

    def plan_proc(self, live):
        ids, pids = live
        t = self.procs()

        def chain(pid):
            seen = []
            while pid in t and pid not in seen:
                seen.append(pid)
                pid = t[pid]["ppid"]
            return seen

        mine = set(chain(self.me)) | {self.me}
        job_dirs = [os.path.realpath(os.path.join(self.root, ".wt")), os.path.realpath(self.sd)]
        out = []
        for pid, p in sorted(t.items()):
            anc = chain(pid)
            parent = t.get(p["ppid"]) or {}
            service = (p["unit"] or "").endswith(".service") and not p["unit"].startswith("opsctl-")
            if (p["uid"] != self.uid or pid in mine or service or any(a in pids for a in anc)
                    or any(os.path.basename(a) == "opsctl" for a in p["argv"][:3]) or p["argv"][1:3] == ["-m", "opsctl"]
                    or any(self.job_of(t[a]["cwd"]) in ids or self.state_job(t[a]["cwd"]) in ids for a in anc)
                    or not p["cwd"] or not self.inside(p["cwd"]) or self.foreign(p["cwd"])):
                continue
            jid = self.job_of(p["cwd"])
            name = os.path.basename(p["argv"][0]) if p["argv"] else p["comm"]
            if jid:
                why = "cwd in the folder of job %s, which is not live" % jid
            elif self.leftover(p) and any(os.path.realpath(p["cwd"]).startswith(d + os.sep) for d in job_dirs) and (
                    p["ppid"] == 1 or (parent.get("comm") == "systemd"
                                                          and parent.get("uid") == self.uid)):
                why = "orphan %s (parent pid %d)" % (name, p["ppid"])
            else:
                continue
            out.append(self.item("proc", "pid %d %s in %s" % (pid, name, p["cwd"]), why, 0.0, pid=pid,
                                 start=p["start"], job=jid))
        return out

    def plan_tmux(self, live):
        try:
            p = self.run(["tmux", "list-sessions", "-F", "#{session_name} #{pane_current_path}"],
                         stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30, env=self.env)
        except (OSError, subprocess.SubprocessError):
            return []
        out = []
        for line in p.stdout.splitlines() if p.returncode == 0 else []:  # rc 1: no tmux server
            name, _, path = line.partition(" ")
            jid = self.job_of(path)
            if jid and jid not in live[0] and self.inside(path) and not self.foreign(path):
                out.append(self.item("tmux", "tmux session %s in %s" % (name, path),
                                     "in the folder of job %s, which is not live" % jid, 0.0, session=name, job=jid))
        return out

    def plan_site(self, live):
        """The Taskmaster's website copies whose job has no agent running."""
        try:
            left = checksite.copies(self.env, self.sd, self.run)
        except checksite.SiteError:
            return []  # no docker on this device: no copy either
        return [self.item("site", "website copy %s" % cid, "of the check of job %s, which is not live" % jid, 0.0,
                          container=cid, job=jid) for cid, jid in left if jid not in live[0]]

    def remove_site(self, it):
        try:
            checksite.remove([it["container"]], self.env, self.run)
        except checksite.SiteError as e:
            self.failed.append("%s: %s" % (it["target"], e))
            return False
        return True

    def alive(self, it):
        try:
            with open(os.path.join(self.proc_root, str(it["pid"]), "stat")) as f:
                st = f.read()
            return st[st.rindex(")") + 2:].split()[19] == it["start"]
        except (OSError, ValueError, IndexError):
            return False

    def send(self, it, sig):
        try:
            self.kill(it["pid"], sig)
            return True
        except ProcessLookupError:
            return False
        except OSError as e:
            self.failed.append("%s: %s not sent (%s)" % (it["target"], sig.name, e))
            return False

    def stop(self, items):
        sent = [it for it in items if self.alive(it) and self.send(it, signal.SIGTERM)]
        deadline = time.time() + self.stop_wait
        while any(self.alive(it) for it in sent) and time.time() < deadline:
            time.sleep(0.2)
        for it in sent:
            if not self.alive(it) or self.send(it, signal.SIGKILL):
                self.done(it)

    def kill_tmux(self, it):
        try:
            p = self.run(["tmux", "kill-session", "-t", "=" + it["session"]], stdin=subprocess.DEVNULL,
                         capture_output=True, text=True, timeout=30, env=self.env)
            ok = p.returncode == 0
            err = p.stderr
        except (OSError, subprocess.SubprocessError) as e:
            ok, err = False, str(e)
        if not ok:
            self.failed.append("%s: not stopped (%s)" % (it["target"], (err or "").strip()[:300]))
        return ok

    def gh(self, repo, *args):
        """gh's stdout, run with the repo's GitHub account; SweepError when it fails."""
        if repo not in self.gh_envs:
            env = self.env
            if self.github is not None:
                try:
                    _, overlay = self.github.env_for(repo, self.env)
                except AccountError as e:
                    raise SweepError("GitHub account: %s" % e)
                env = dict({k: v for k, v in env.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}, **overlay)
            self.gh_envs[repo] = env
        try:
            p = self.run(["gh", *args], env=self.gh_envs[repo], stdin=subprocess.DEVNULL, capture_output=True,
                         text=True, timeout=120)
        except (OSError, subprocess.SubprocessError) as e:
            raise SweepError("gh %s: %s" % (" ".join(args[:4]), e))
        if p.returncode != 0:
            raise SweepError("gh %s: %s" % (" ".join(args[:4]), " ".join((p.stderr or "").split())[:300]))
        return p.stdout

    def pages(self, repo, path, key):
        """(items, truncated): the list under key (None: the body) of repos/<repo>/<path>, MAX_ITEMS at most."""
        out = []
        for page in range(1, MAX_ITEMS // 100 + 1):
            data = json.loads(self.gh(repo, "api", "repos/%s/%s?per_page=100&page=%d" % (repo, path, page)))
            got = data.get(key) if key and isinstance(data, dict) else data
            if not isinstance(got, list):
                raise SweepError("repos/%s/%s: no %s list" % (repo, path, key or "top-level"))
            out += got
            if len(got) < 100:
                return out, False
        return out, True

    def plan_repo(self, repo, live, jobs):
        cut = lambda kind: self.now - self.days[kind] * DAY
        api = "repos/%s/actions/" % repo
        out = []
        runs, more = self.pages(repo, "actions/runs", "workflow_runs")
        last = {}
        for r in runs:
            last[r.get("workflow_id")] = max(last.get(r.get("workflow_id"), 0), _ts(r["created_at"]))
        for r in runs:
            t = _ts(r["created_at"])
            if r.get("status") == "completed" and t < cut("run") and t < last[r.get("workflow_id")]:
                out.append(self.item("run", "%s run %s" % (repo, r["id"]), "completed run older than %d days"
                                     % self.days["run"], 0.0, repo=repo, api=api + "runs/%s" % r["id"]))
        for a in self.pages(repo, "actions/artifacts", "artifacts")[0]:
            if _ts(a["created_at"]) < cut("artifact"):
                out.append(self.item("artifact", "%s artifact %s" % (repo, a["id"]), "older than %d days"
                                     % self.days["artifact"], _mb(a.get("size_in_bytes")), repo=repo,
                                     api=api + "artifacts/%s" % a["id"]))
        for c in self.pages(repo, "actions/caches", "actions_caches")[0]:
            if _ts(c["last_accessed_at"]) < cut("cache"):
                out.append(self.item("cache", "%s cache %s" % (repo, c["id"]), "unused for %d days"
                                     % self.days["cache"], _mb(c.get("size_in_bytes")), repo=repo,
                                     api=api + "caches/%s" % c["id"]))
        for w in self.pages(repo, "actions/workflows", "workflows")[0]:
            seen = last.get(w["id"])
            if (seen or _ts(w["created_at"])) >= cut("workflow") or (seen is None and more):
                continue  # used lately, new, or its runs were not all read
            when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seen)) if seen else None
            self.reported["workflows"].append({"repo": repo, "path": w["path"], "last_run": when})
            self.say("unused workflow %s %s (last run: %s)" % (repo, w["path"], when or "never"))
        if jobs is not None:
            out += self.plan_branches(repo, live, jobs)
        return out

    def plan_branches(self, repo, live, jobs):
        fin = {str(j.get("id")): j for j in jobs if j.get("state") in FINISHED}
        mine = lambda j: str(j.get("repo") or "").rsplit("/", 1)[-1] == repo.rsplit("/", 1)[-1]
        by_branch = {j["branch"]: jid for jid, j in fin.items() if j.get("branch") and mine(j)}
        busy = {j.get("branch") for j in jobs if j.get("state") not in FINISHED}
        out = []
        for b in self.pages(repo, "branches", None)[0]:
            name = b["name"]
            jid = name[len("ops/"):] if name.startswith("ops/") else by_branch.get(name)
            if name in ("main", "master") or name in busy or jid not in fin or jid in live[0]:
                continue
            try:
                if json.loads(self.gh(repo, "pr", "list", "-R", repo, "--head", name, "--state", "open", "--json",
                                      "number")):
                    continue
            except (SweepError, ValueError) as e:
                self.failed.append("%s %s: open PRs unknown (%s)" % (repo, name, e))
                continue
            st = fin[jid]["state"]
            out.append(self.item("branch", "%s %s" % (repo, name), "job %s is %s, no open PR" % (jid, st), 0.0,
                                 repo=repo, job=jid, branch=name, sha=b["commit"]["sha"], tag=st != "done",
                                 api="repos/%s/git/refs/heads/%s" % (repo, quote(name, safe="/"))))
        return out

    def plan_github(self, live):
        try:
            jobs = [j for j in self.hub.jobs() or [] if isinstance(j, dict)]
        except HubError as e:
            self.failed.append("remote branches: the hub's job list failed (%s)" % e)
            jobs = None
        out = []
        for name in HUB_REPOS:
            repo = "%s/%s" % (HUB_OWNER, name)
            try:
                out += self.plan_repo(repo, live, jobs)
            except (SweepError, ValueError, KeyError, TypeError) as e:
                self.failed.append("%s: %s" % (repo, e))
        return out

    def holds_removed(self, it):
        """Whether the branch has, besides what the default branch has, a commit the owner had deleted."""
        try:
            gone = ref_delete.removed(self.sd, self.env)
            if not gone:
                return False
            commits, more = self.pages(it["repo"], "compare/HEAD...%s" % it["sha"], "commits")
        except (OSError, ValueError) as e:
            raise SweepError("cannot tell whether it holds a removed commit: %s" % e)
        if more:
            raise SweepError("too many commits to tell whether it holds a removed one")
        return any(c["sha"] in gone for c in commits)

    def delete(self, it):
        try:
            if it.get("tag"):
                if self.holds_removed(it):
                    self.say("%s kept without a tag: it holds a commit that an approved deletion removed" % it["target"])
                    return False
                ref = "refs/tags/deleted/%s/%s" % (it["branch"], time.strftime("%Y-%m-%d", time.gmtime(self.now)))
                try:
                    self.gh(it["repo"], "api", "-X", "POST", "repos/%s/git/refs" % it["repo"], "-f", "ref=" + ref,
                            "-f", "sha=" + it["sha"])
                except SweepError as e:
                    if "Reference already exists" not in str(e):
                        raise
            self.gh(it["repo"], "api", "-X", "DELETE", it["api"])
            return True
        except SweepError as e:
            self.failed.append("%s: not removed (%s)" % (it["target"], e))
            return False

    def post_findings(self):
        for w in self.reported["workflows"]:
            body = {"auditor": "lane-sweep", "target": w["repo"], "kind": "unused_workflow",
                    "fingerprint": "lane-sweep:unused_workflow:%s:%s" % (w["repo"], w["path"]),
                    "summary": "%s: workflow %s has had no run in %d days (last run: %s)"
                               % (w["repo"], w["path"], self.days["workflow"], w["last_run"] or "never")}
            try:
                self.hub.post_finding(body)
            except HubError as e:
                self.failed.append("finding %s: %s" % (body["fingerprint"], e))

    def plan(self):
        live = self.live()
        if live is None:
            self.skipped.append("everything: " + self.why)
            return []
        items = []
        for kind in LOCAL:
            items += getattr(self, "plan_" + kind)(live)
        return items + self.plan_github(live)

    def report_local(self):
        units = os.path.join(self.home, ".config", "systemd", "user")
        self.reported["unknown_units"] = [os.path.basename(p) for p in self.entries(units) if not os.path.isdir(p)
                                          and not os.path.basename(p).startswith(KNOWN_UNITS)]
        cache = os.path.join(self.home, ".cache")
        for p in self.entries(cache) + [os.path.join(self.home, ".npm")]:
            if os.path.isdir(p) and not os.path.islink(p):
                mb = size_mb(p)
                if mb > CACHE_MB:
                    self.reported["large_caches"].append({"path": p, "size_mb": round(mb, 1)})

    def report(self, plan, dry_run, command_id, before, after):
        body = {"dry_run": dry_run, "freed_count": self.freed_count, "freed_mb": round(self.freed_mb, 1),
                "details": {"planned": [{k: i[k] for k in ("kind", "target", "size_mb", "reason")}
                                        for i in plan[:PLAN_CAP]],
                            "planned_count": len(plan), "skipped": self.skipped[:NOTE_CAP],
                            "failed": self.failed[:NOTE_CAP], "reported": self.reported, "units": "pct"}}
        if command_id:
            body["command_id"] = command_id
        for k, m, key in (("mem_before", before, "mem_pct"), ("mem_after", after, "mem_pct"),
                          ("swap_before", before, "swap_pct"), ("swap_after", after, "swap_pct")):
            if key in m:
                body[k] = m[key]
        return body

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
        self.say("%s %s %s (%.1f MB)" % ("stopped" if it["kind"] in ("proc", "tmux") else "removed", it["kind"],
                                          it["target"], it["size_mb"]))

    def still(self, items, fresh):
        """The items that are still in the fresh plan of their kind; the others are noted as skipped."""
        keys = {(i["target"], i.get("start")) for i in fresh}
        for it in items:
            if (it["target"], it.get("start")) not in keys:
                self.skipped.append("%s: no longer safe to act on" % it["target"])
        return [it for it in items if (it["target"], it.get("start")) in keys]

    def apply(self, items, fresh):
        for it in self.still(items, fresh):
            if self.remove(it["target"]):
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
            elif kind == "proc":
                self.stop(self.still(items, self.plan_proc(live)))
            elif kind == "tmux":
                for it in self.still(items, self.plan_tmux(live)):
                    if self.kill_tmux(it):
                        self.done(it)
            elif kind == "site":
                for it in self.still(items, self.plan_site(live)):
                    if self.remove_site(it):
                        self.done(it)
            elif kind not in LOCAL:
                for it in items:
                    if it.get("job") in live[0]:
                        self.skipped.append("%s: job %s is live again" % (it["target"], it["job"]))
                    elif self.delete(it):
                        self.done(it)
            else:
                self.apply(items, getattr(self, "plan_" + kind)(live))


def pending_file(state_dir):
    """The hub sweep command the listener claimed for the next run: {command_id, claimed_at}."""
    return os.path.join(state_dir, "sweep", "pending.json")


def write_plan(state_dir, now, items):
    d = os.path.join(state_dir, "sweep")
    os.makedirs(d, mode=0o700, exist_ok=True)
    p = os.path.join(d, "plan-%s.json" % time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now)))
    with open(p, "w") as f:
        json.dump({"at": now, "items": items}, f, indent=1)
    for old in sorted(glob.glob(os.path.join(d, "plan-*.json")))[:-KEEP_PLANS]:
        os.remove(old)
    return p


def run(hub, state_dir, work_root, now, dry_run=False, command_id=None, out=None, **kw):
    """One sweep; rc 0 when its report reached the hub (or another sweep is running): what failed is in the
    report."""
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
        pending = None
        if command_id is None and not dry_run and os.path.exists(pending_file(state_dir)):
            pending = pending_file(state_dir)
            try:
                with open(pending) as f:
                    command_id = str(json.load(f)["command_id"])
            except (OSError, ValueError, KeyError, TypeError) as e:
                s.say("%s unreadable, no command answered: %s" % (pending, e))
        before = metrics.sample(None)[0]
        plan = []
        try:
            s.report_local()
            plan = s.plan()
            if s.why:
                s.say("nothing removed: " + s.why)
            for it in plan:
                s.say("%s %s %s (%.1f MB): %s" % ("would remove" if dry_run else "plan", it["kind"], it["target"],
                                                  it["size_mb"], it["reason"]))
            s.say("plan %s: %d item(s)" % (write_plan(state_dir, now, plan), len(plan)))
            if not dry_run:
                s.act(plan)
                if s.lane == "hub":
                    s.post_findings()
        except Exception as e:  # the report still goes out, so the hub's command ends and the owner sees why
            s.failed.append("sweep stopped early: %s: %s" % (type(e).__name__, e))
        after = metrics.sample(None)[0]
        pct = lambda m, k: "%s%%" % m[k] if k in m else "unknown"
        s.say("memory %s -> %s, swap %s -> %s" % (pct(before, "mem_pct"), pct(after, "mem_pct"),
                                                  pct(before, "swap_pct"), pct(after, "swap_pct")))
        for f in s.failed:
            s.say("failed: " + f)
        if dry_run:
            s.say("dry run: would free %d item(s), %.1f MB" % (len(plan), sum(i["size_mb"] for i in plan)))
        else:
            s.say("freed %d item(s), %.1f MB" % (s.freed_count, s.freed_mb))
        try:
            hub.post_sweep(s.report(plan, dry_run, command_id, before, after))
        except HubError as e:
            s.say("report not posted: %s" % e)
            return 1
        if pending:
            try:
                with open(pending) as f:
                    newer = str(json.load(f)["command_id"]) != command_id
            except (OSError, ValueError, KeyError, TypeError):
                newer = False
            if not newer and os.path.exists(pending):
                os.remove(pending)
        return 0
    finally:
        os.close(fd)


def tmp_pass(jobs, state_dir, env, now, out):
    """Kind tmp alone, for `opsctl watchdog`: the live set is the open jobs it listed (no extra hub read) plus the
    listener's slots. Same safety rules as run(); no plan file, no lock and no report to the hub. Returns (count, MB)
    freed."""
    s = Sweep(SimpleNamespace(jobs=lambda **_: jobs), state_dir, None, now, out=out, env=env,
              other_roots=other_roots(env))
    s.act(s.plan_tmp(s.live()))
    for f in s.failed:
        s.say("failed: " + f)
    return s.freed_count, s.freed_mb


def other_roots(env):
    """The work roots and state dirs of this user's other opsctl instances (opsctl/instance.py)."""
    from opsctl import instance, settings, workspace
    me = instance.name(env)
    out = list(instance.sibling_state_dirs(env))
    for n in (None,) + instance.NAMES:
        if n == me:
            continue
        e = instance.env_for(env, n)
        try:
            conf = settings.load(e)
        except settings.SettingsError:
            conf = None  # its default work root still counts
        out.append(workspace.work_root(e, conf))
    return out


def main(args, env=None, out=None):
    from opsctl import config, settings, workspace
    from opsctl.accounts import GitHub
    from opsctl.hub import CliHub
    env = dict(os.environ if env is None else env)
    env.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
    out = out or sys.stdout
    try:
        conf = settings.load(env)
    except settings.SettingsError as e:
        out.write("sweep: %s\n" % e)
        return 1
    return run(CliHub(cli=config.hub_cli(env), env=env), config.state_dir(env), workspace.work_root(env, conf),
               time.time(), dry_run=args.dry_run, command_id=args.command_id, out=out,
               github=GitHub(conf["github"], env), env=env, legacy_root=workspace.legacy_root(env),
               lane=conf.get("lane"), other_roots=other_roots(env), home=env.get("HOME"))
