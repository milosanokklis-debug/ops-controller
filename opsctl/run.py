"""One job run: the headless controller, its parts, and when the run is alive.

The run is driven by tick(now). It never talks to the hub about leases: the caller renews while alive() is true,
and stops renewing when it is not. Questions the controller cannot answer go out through hub.ask; answers come
back through feed_answers() (from the renew response, or from stdin in --job-file mode).

Run alive = the controller process runs, or a builder process of the run runs, or a part waits for a builder
slot (queued or offered), or an owner answer is awaited, or input for the controller is queued. A run that is not alive for `grace` seconds gets one watchdog resume of
the controller; still not alive `grace` seconds after that, it fails as stalled. A controller killed by a signal
ends the run at once (outcome "dead"): its parts are stopped and its processes killed.
"""
import os
import re
import signal
import subprocess
import uuid

from opsctl import accounts, kit, usage

PR_RE = re.compile(r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/pull/\d+$")
TERMINAL = {"done", "landed", "stopped"}
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")  # the kit's slug rule; other records are ignored
KILLED_RC = {128 + signal.SIGKILL, 128 + signal.SIGTERM, 128 + signal.SIGINT}  # claude traps a signal and exits
WAITING = {"queued", "offered"}  # the kit starts these parts by itself when a builder slot is free
NOTIFY = {"blocked", "done", "landed", "stopped", "handoff"}  # part states the controller hears about
WATCHDOG = ("opsctl watchdog: no part of this run is running and nothing waits on an answer. Run agent-kit.sh "
            "checkin, then carry on, or end with OPSCTL DONE <PR url> or OPSCTL FAILED <reason>.")


def _cmdline(pid):
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            return f.read().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        pass
    try:  # no /proc (macOS)
        return subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True,
                              timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


PID_MAX = 2 ** 22  # Linux's highest pid_max


def _pid_ok(pid):
    return isinstance(pid, int) and not isinstance(pid, bool) and 1 < pid < PID_MAX


def _is_ours(pid, needle):
    """pid is a live claude process whose command line names needle (a slug or session id). A recorded pid can be
    stale or reused after a reboot, so a bare kill(pid, 0) is not enough."""
    if not _pid_ok(pid) or pid == os.getpid() or pid == os.getpgrp():
        return False
    try:
        os.kill(pid, 0)
    except (OSError, OverflowError):  # gone, not ours, or out of range
        return False
    words = _cmdline(pid).split()
    return any("claude" in w for w in words) and bool(needle) and str(needle) in words


def _sh(argv):
    return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120).returncode


def _count_lines(path):
    try:
        with open(path) as f:
            return f.read().splitlines()
    except OSError:
        return []


def controller_name_for(job_id):
    s = re.sub(r"[^a-z0-9-]+", "-", str(job_id).lower()).strip("-")[:40] or "job"
    return "opsctl-" + s


def _one_line(s, n=200):
    s = " ".join(str(s or "").split())
    return s[:n]


class Run:
    def __init__(self, job, kit_root, runs_dir, launcher, hub, env=None, sh=None, killpg=None, pid_alive=None,
                 grace=120, new_sid=None, canon=None):
        self.job = job
        self.canon = canon
        self.leftover_pid = None
        self.job_id = str(job.get("id"))
        self.kit_root = kit_root
        self.runs_dir = runs_dir
        self.launcher = launcher
        self.hub = hub
        self.env = kit.child_env(dict(os.environ if env is None else env))
        self.sh = sh or _sh
        self.killpg = killpg or os.killpg
        self._pid_alive = pid_alive  # tests inject this; real runs check the process's command line
        self.grace = grace
        self.new_sid = new_sid or (lambda: str(uuid.uuid4()))
        self.controller_name = controller_name_for(self.job_id)  # gets a per-run suffix in start()
        self.project = None
        self.subpath = ""
        self.sid = None
        self.ctl = None            # running controller handle
        self.log_path = None       # the controller's latest output file on this device
        self.limit_hit = None      # reset time (or True) when a turn stopped on the Claude usage limit
        self.github = None         # accounts.GitHub: picks the job's GitHub account; None keeps the env as is
        self.gh_login = None       # the account this job runs as
        self.outcome = None        # ("done", pr, note) | ("failed", None, reason) | ("dead", None, reason)
        self.asked = []            # questions sent to the owner, not answered yet
        self.fed = set()           # ids of answers already fed to the controller
        self.pending = []          # text queued for the controller's next turn
        self.q_seen = {}           # slug -> question lines already passed on
        self.inbox_seen = {}       # slug -> inbox lines the builder has had
        self.part_state = {}       # slug -> [state, pr, blocker]
        self.pr_repos = set()      # the job repo's names: the checkout's origin after a rename
        self.answered = [(q.get("text"), q.get("answer")) for q in job.get("questions") or []
                         if isinstance(q, dict) and q.get("answer") is not None]  # also from earlier runs
        self.builders = {}         # slug -> resumed builder handle
        self.builder_resumed = {}  # slug -> session id that handle resumed (its argv names it)
        self.leftover_builders = []  # (pid, sid) of builders an earlier opsctl resumed
        self.builder_sids = {}     # slug -> latest builder session id
        self.watchdog_used = False
        self.idle_since = None
        self.errors = 0

    @property
    def waiting_answer(self):
        return bool(self.asked)

    # ---- lifecycle
    def start(self, now):
        canon = self.canon
        if self.github is not None:
            try:
                login, overlay = self.github.env_for(self.job.get("repo"), self.env)
            except accounts.AccountError as e:
                self.outcome = ("failed", None, _one_line(e, 400))
                return
            if login:
                self.gh_login = login
                self.env.update(overlay)
                if canon is not None:
                    env, base = self.env, canon
                    canon = lambda r: base(r, env=env)  # a private work repo is visible to its own account only
        try:
            self.project, self.subpath = kit.map_project(self.kit_root, self.job.get("repo"), self.job.get("path"),
                                                         canon=canon)
        except kit.KitError as e:
            self.outcome = ("failed", None, _one_line(e))
            return
        origin = kit._origin(self.project)  # map_project checked it is the job's repo, maybe under a new name
        if origin:
            self.pr_repos.add(origin)
        self.sid = self.new_sid()
        # a job that comes back after a lost lease must not adopt the dead run's part records
        self.controller_name = "%s-%s" % (controller_name_for(self.job_id), self.sid[-8:])
        try:
            cmd = kit.controller_command(self.kit_root, str(self.job.get("prompt") or ""), self.sid,
                                         self.controller_name, self.project, self.subpath, self.answered)
            self.ctl = self.launcher.launch(cmd, self.env)
        except (kit.KitError, OSError, ValueError) as e:
            self.outcome = ("failed", None, _one_line("could not start the controller: %s" % e))
            return
        self.log_path = getattr(self.ctl, "out_path", None)
        self.hub.report(self.job_id, "controller started", "running")

    def tick(self, now):
        if self.outcome:
            return
        if self.ctl is not None:
            rc = self.ctl.poll()
            if rc is None:
                self._builders()
                return
            handle, self.ctl = self.ctl, None
            self._turn_ended(handle, rc)
            if self.outcome:
                return
        self._builders()
        lines = self._events()
        if self.pending or lines:
            text = "\n".join(self.pending + lines)
            self.pending = []
            self.watchdog_used = False
            self._resume(text)
            return
        if self.alive(now):
            self.idle_since = None
            self.watchdog_used = False
            return
        if self.idle_since is None:
            self.idle_since = now
            return
        if now - self.idle_since < self.grace:
            return
        if not self.watchdog_used:
            self.watchdog_used = True
            self.idle_since = None
            self._resume(WATCHDOG)
            return
        self.fail("run stalled: nothing ran after the watchdog resume")

    def alive(self, now=None):
        if self.outcome:
            return False
        if self.ctl is not None and self.ctl.poll() is None:
            return True
        if self.asked or self.pending:
            return True
        return any(p.state in WAITING or self._builder_alive(p) for p in self._parts())

    def adopt(self, saved):
        """Take over a run saved in the state file by an earlier process, only to stop it."""
        name = saved.get("controller_name")
        if isinstance(name, str) and kit._NAME_RE.match(name):
            self.controller_name = name
        proj = saved.get("project")
        if isinstance(proj, str) and os.path.isdir(proj):
            self.project = proj
        sid = saved.get("session_id")
        if isinstance(sid, str) and kit._UUID_RE.match(sid):
            self.sid = sid
        pid = saved.get("controller_pid")
        if _pid_ok(pid):
            self.leftover_pid = pid
        saved_builders = saved.get("builder_pids")
        if not isinstance(saved_builders, dict):
            saved_builders = {}
        for v in saved_builders.values():
            if isinstance(v, list) and len(v) == 2 and _pid_ok(v[0]) and isinstance(v[1], str) \
                    and kit._UUID_RE.match(v[1]):
                self.leftover_builders.append((v[0], v[1]))

    def fail(self, reason):
        self.stop(reason)
        self.outcome = ("failed", None, _one_line(reason))

    def stop(self, reason):
        """Stop every live part (agent-kit.sh stop) and kill the run's process groups."""
        stop_cmd = os.path.join(self.kit_root, "agent-kit.sh")
        for p in self._parts():
            if p.state not in TERMINAL and self.project:
                try:
                    self.sh([stop_cmd, "stop", self.project, p.slug])
                except (OSError, subprocess.SubprocessError):
                    pass
            if p.pid and self.pid_alive(p.pid, p.slug):
                self._killpg(p.pid)
        if self.leftover_pid and self.pid_alive(self.leftover_pid, self.sid):
            self._killpg(self.leftover_pid)  # the controller of a run left by an earlier opsctl
        for pid, sid in self.leftover_builders:
            if self.pid_alive(pid, sid):
                self._killpg(pid)  # a builder that opsctl resumed before it died
        for h in list(self.builders.values()) + ([self.ctl] if self.ctl is not None else []):
            if h.poll() is None:
                h.kill()
        self.ctl = None

    def pid_alive(self, pid, needle):
        if self._pid_alive is not None:
            return self._pid_alive(pid)
        return _is_ours(pid, needle)

    def _killpg(self, pid):
        try:
            self.killpg(pid, signal.SIGTERM)
        except (OSError, ValueError, OverflowError):
            pass

    def feed_answers(self, questions):
        for q in questions or []:
            if not isinstance(q, dict):
                continue
            qid, text, answer = q.get("id"), _one_line(q.get("text"), 1000), q.get("answer")
            if answer is None or qid is None or qid in self.fed or text not in self.asked:
                continue
            self.fed.add(qid)
            self.asked.remove(text)
            self.pending.append("The owner answered your question.\nQuestion: %s\nAnswer: %s" % (text, answer))
            self.answered.append((text, answer))

    def state(self):
        return {
            "job": {k: self.job.get(k) for k in ("id", "repo", "path", "title")},
            "controller_name": self.controller_name, "project": self.project, "subpath": self.subpath,
            "session_id": self.sid, "asked": list(self.asked), "fed_answers": sorted(self.fed),
            "q_seen": dict(self.q_seen), "inbox_seen": dict(self.inbox_seen), "part_state": dict(self.part_state),
            "builder_sids": dict(self.builder_sids), "outcome": list(self.outcome) if self.outcome else None,
            "phase": self.phase(), "github_account": self.gh_login,
            "controller_pid": getattr(self.ctl, "pid", None) if self.ctl is not None else None,
            "builder_pids": {slug: [h.pid, self.builder_resumed[slug]] for slug, h in self.builders.items()
                             if isinstance(getattr(h, "pid", None), int) and slug in self.builder_resumed},
        }

    def phase(self):
        if self.outcome:
            return self.outcome[0]
        if self.ctl is not None:
            return "controller"
        if self.asked:
            return "asking owner"
        return "waiting on parts"

    # ---- internals
    def _resume(self, text):
        try:
            self.ctl = self.launcher.launch(kit.controller_resume_command(self.kit_root, self.sid, text, self.controller_name,
                                                                         self.project, self.subpath, self.answered),
                                            self.env)
            self.log_path = getattr(self.ctl, "out_path", None) or self.log_path
        except (kit.KitError, OSError, ValueError) as e:
            self.fail("could not resume the controller: %s" % e)

    def _turn_ended(self, handle, rc):
        text, sid = handle.result()
        if isinstance(sid, str) and kit._UUID_RE.match(sid):
            self.sid = sid
        if rc < 0 or rc in KILLED_RC:
            sig = -rc if rc < 0 else rc - 128
            self.stop("controller killed")
            self.outcome = ("dead", None, "controller killed by signal %d" % sig)
            return
        marker = kit.parse_marker(text)
        if rc != 0 and marker is None and self._usage_stop(handle, text):
            return
        if rc != 0 and marker is None:
            self.errors += 1
            if self.errors >= 2:
                self.fail("controller exited %d twice: %s" % (rc, _one_line(text, 120)))
            return
        self.errors = 0
        if marker is None:
            return
        kind, arg = marker
        if kind == "ASK":
            q = _one_line(arg, 1000)
            self.asked.append(q)
            if self.hub.ask(self.job_id, q) is False:
                self.asked.remove(q)
                self.pending.append("opsctl: the hub refused your question (%s), so no owner answer will come. "
                                    "Decide it yourself, or end with OPSCTL FAILED <reason>." % q)
        elif kind == "FAILED":
            self.fail(arg)
        else:
            prs = [p.pr for p in self._parts() if self._our_pr(p.pr)]
            pr = arg if self._our_pr(arg) else (prs[0] if prs else None)
            if not pr:
                self.fail("controller said DONE without a PR link of %s" % self.job.get("repo"))
                return
            others = [p for p in prs if p != pr]
            self.stop("done")
            notes = ["also: " + " ".join(others)] if others else []
            if self.gh_login and self.github is not None:
                author = self.github.pr_author(pr, self.env)
                if author and author.lower() != self.gh_login.lower():
                    notes.append("PR opened by GitHub account %s, expected %s" % (author, self.gh_login))
            self.outcome = ("done", pr, _one_line("; ".join(notes), 400) if notes else None)

    def _usage_stop(self, handle, text):
        """A turn that ended on the usage limit fails the run at once, with when the limit resets."""
        rl = getattr(handle, "rate_limit", None)
        info = rl() if callable(rl) else None
        if not (usage.is_limit_text(text) or (isinstance(info, dict) and info.get("status") == "rejected")):
            return False
        reset = usage.limit_reset(info, text)
        self.limit_hit = reset or True
        self.fail("Claude usage limit reached%s: %s" % (" (resets %s)" % usage.utc(reset) if reset else "",
                                                       _one_line(text, 120)))
        return True

    def _our_pr(self, url):
        """A PR url of the job's own repo, by the job's name or the checkout's (GitHub renames)."""
        if not isinstance(url, str) or not PR_RE.match(url):
            return False
        try:
            repos = set(self.pr_repos) | {kit.parse_repo(self.job.get("repo"))}
            return kit.parse_repo(url.rsplit("/pull/", 1)[0]) in repos
        except kit.KitError:
            return False

    def _parts(self):
        return [p for p in kit.list_parts(self.runs_dir, self.controller_name) if SLUG_RE.match(str(p.slug))]

    def _builder_alive(self, p):
        h = self.builders.get(p.slug)
        if h is not None and h.poll() is None:
            return True
        return p.state not in TERMINAL and bool(p.pid) and self.pid_alive(p.pid, p.slug)

    def _events(self):
        out = []
        for p in self._parts():
            lines = _count_lines(os.path.join(self.runs_dir, p.slug + ".questions.md"))
            seen = self.q_seen.get(p.slug, 0)
            out.extend(lines[seen:])
            self.q_seen[p.slug] = len(lines)
            st = [p.state, p.pr, p.blocker]
            prev = self.part_state.get(p.slug)
            self.part_state[p.slug] = st
            if st != prev and p.state in NOTIFY:
                extra = "".join([" pr=%s" % p.pr if p.pr else "", " blocker=%s" % p.blocker if p.blocker else ""])
                out.append("opsctl: part %s is now %s%s" % (p.slug, p.state, extra))
        return out

    def _builders(self):
        for p in self._parts():
            h = self.builders.get(p.slug)
            if h is not None and h.poll() is not None:
                _, sid = h.result()
                if isinstance(sid, str) and kit._UUID_RE.match(sid):
                    self.builder_sids[p.slug] = sid
                del self.builders[p.slug]
            lines = _count_lines(os.path.join(self.runs_dir, p.slug + ".inbox.md"))
            if self._builder_alive(p) or p.state in TERMINAL:
                self.inbox_seen[p.slug] = len(lines)
                continue
            seen = self.inbox_seen.get(p.slug, 0)
            if len(lines) <= seen or p.state in ("offered", "queued"):
                continue  # nothing new, or the builder has not started yet (it reads its inbox when it does)
            sid = self.builder_sids.get(p.slug) or p.session_id
            try:
                cmd = kit.builder_resume_command(p, self.runs_dir, sid, "\n".join(lines[seen:]) + "\n")
                self.builders[p.slug] = self.launcher.launch(cmd, self.env)
                self.builder_resumed[p.slug] = sid
            except (kit.KitError, OSError):
                pass  # no session or worktree to resume: the controller hears about the part's state instead
            self.inbox_seen[p.slug] = len(lines)
