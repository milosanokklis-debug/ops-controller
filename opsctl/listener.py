"""The listener: the always-on part of the coding setup. It runs no model itself.

It polls the hub for its lane's jobs and starts the agent a job needs: a Qualifier for a qualifying job nobody holds,
a Builder for an approved one. It holds the lease of every job it claimed and renews it every `beat` seconds while
the job's slot exists, whether the agent runs, waits for an answer (it exited after asking) or is dead (it exited
without finishing, or was killed). A dead agent is never relaunched by the listener on its own: the watchdog marks
the job stalled and Devops asks for a restart. A dead slot held longer than `hold_dead` is completed failed, so the
hub retries the job.

State: state.json key "listener" holds the slots (job id -> role, pid, session id, cwd, state ...). A restarted
listener adopts them: a live agent is kept, a gone one is dead. Stopping the listener leaves agents running.

Build slots: at most `max_builds` Builders (settings, default 2) and one Builder per repo. A job locks its repo and
every repo in its `related_repos` while its slot is running or waiting; a dead slot locks nothing. The hub picks the
approved job a claim returns, so a job whose repo is busy here is held as a "queued" slot: its lease is renewed,
nothing runs, and it starts (oldest first) once its repos are free, a build slot is open and usage is not near the
limit. Qualifiers have their own limit (QUALIFIERS) and never count toward max_builds. A held slot runs nothing, so it takes no build slot: only
running Builders count toward max_builds (held slots have their own cap of `max_builds`, so claims on a busy repo
cannot pile up).
Driven by tick(now), once a second in production and with a fake clock in tests.

Hub "update" commands (docs/update.md): each poll claims one (never while opsctl-update.service is active or an
earlier one is pending), writes $STATE/update/pending.json and starts the unit with --no-block; the pass runs in
its own unit, so a listener restart mid-pass does not stop it. A hub without the route (404): retried after 1 h.

CI of a job's PR (docs/design.md): once a review job's Builder has stopped here, each poll reads its PRs' checks with
gh (at most once a minute per PR). Green or pending: nothing. Red and behind its base: the branch is updated on GitHub
(a merge, never a force). Still red, or conflicting: the devops flag, so Devops fixes it or hands it back to the
Builder. After `ci_attempts` tries the owner gets a HELPMEE. Every step posts a hub note. Nothing acts while an agent
of the job runs here or a stalled, devops, helpmee or question flag is up: one writer per branch.
"""
import json
import os
import re
import shutil
import sys
import time
import uuid

from opsctl import agents, claude, rules, state
from opsctl.hub import HubError, LeaseLost

GONE = {403, 404}
AUX_TRIES = 2  # Steven per question, Devops per flag; then HELPMEE
AUX_MAX = 3600  # a Steven or Devops run longer than this is killed (it counts as a try)
ESCALATED = "Escalated to the owner as HELPMEE (%s). Wait for the owner's answer."
MAIN = ("qualifier", "builder")  # roles that hold a job's lease, one slot per job
QUALIFIERS = 2  # Qualifiers at once; they never count toward max_builds
UPDATE_UNIT = "opsctl-update.service"
CMD_BACKOFF = 3600  # a hub without the command routes is asked again after this long; also a stuck pending command
RUNNING = ("active", "activating", "deactivating", "reloading")  # a running oneshot is "activating" (exit 3)
CI_EVERY = 60     # a job PR's checks are read at most this often
CI_SETTLE = 900   # after a fix, the same red result counts again only after this long (CI needs time to restart)
CI_QUIET = 3600   # watchdog: a CI fix in flight this recent keeps a dead review slot from being stalled
MERGE_REFUSED = 3600  # a merged review job whose complete the hub refused (another device's): asked again after this
CI_HOLD = ("stalled", "devops", "helpmee", "question")  # flags that mean someone else is on the job
CI_HANDBACK = ("Devops handed CI back to you: a check on your PR fails because of the job's own code. Fix it on the "
               "existing branch %s (the same PR): pull first (the listener may have updated the branch on GitHub), "
               "fix the failing check test first, push (never force, hooks on), watch CI until it is green, then "
               "merge and finish as usual. Devops' note with the failing check output:\n%s")


def _utc(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def _sid():
    return str(uuid.uuid4())


def session_exists(cwd, sid):
    """Claude keeps a session's transcript under ~/.claude/projects/<dir>/<sid>.jsonl; --resume needs it."""
    import glob
    return bool(glob.glob(os.path.join(os.path.expanduser("~/.claude/projects"), "*", "%s.jsonl" % sid)))


def _pid_alive(pid, sid):
    from opsctl.proc import is_ours
    return is_ours(pid, sid)


class PidHandle:
    """An agent adopted after a listener restart: only its pid is known."""

    def __init__(self, pid, sid, alive, out_path=None):
        self.pid, self.sid, self.alive, self.out_path = pid, sid, alive, out_path

    def poll(self):
        return None if self.alive(self.pid, self.sid) else -1

    def kill(self):
        import signal
        try:
            os.killpg(self.pid, signal.SIGTERM)
        except OSError:
            pass


def _open_questions(job):
    return [q for q in (job or {}).get("questions") or [] if q.get("answer") is None]


def _active(job, kind):
    for f in job.get("flags") or []:
        if f.get("kind") == kind and f.get("cleared_at") is None:
            return f
    return None


def _unheld_qualifying(j):
    return j.get("state") == "qualifying" and not j.get("lease_expires_at") and not j.get("holder")


def _add_dirs(cwd, overlay):
    """The related repos' worktrees the Preparer named in OPSCTL_WORKTREES, besides cwd, and the attachments folder."""
    try:
        paths = json.loads((overlay or {}).get("OPSCTL_WORKTREES") or "{}")
    except ValueError:
        return []
    out = sorted(p for p in paths.values() if isinstance(p, str) and p != cwd) if isinstance(paths, dict) else []
    a = (overlay or {}).get("OPSCTL_ATTACHMENTS")
    return out + [a] if a else out


def update_job_device(job):
    """The device an update board job names ("update: <device> needs attention"), or None for any other job."""
    m = re.match(r"^update: (\S+) needs attention", str(job.get("title") or ""))
    if m:
        return m.group(1)
    m = re.match(r"^update-(.+)-\d{4}-\d{2}-\d{2}$", str(job.get("idempotency_key") or ""))
    return m.group(1) if m else None


def plan(jobs, lane):
    """What the listener would start for each job: [(job id, action)]. Used by tick and by --dry-run."""
    out = []
    for j in jobs or []:
        if not isinstance(j, dict) or j.get("flow") not in (None, "v3") or j.get("lane") not in (None, lane):
            continue
        if _unheld_qualifying(j):
            out.append((j["id"], "qualifier"))
        elif j.get("state") == "approved":
            out.append((j["id"], "builder"))
    return out


def dry_run(hub, lane, out):
    jobs = hub.jobs()
    acts = plan(jobs, lane)
    if not acts:
        out.write("nothing to start\n")
    for jid, act in acts:
        out.write("%s: would start %s\n" % (jid, act))
    return 0


class Listener:
    def __init__(self, hub, launcher, state_dir, lane, env, prepare, usage=None, threshold=90, poll=30, beat=60,
                 max_builds=2, hold_dead=6 * 3600, log=None, new_sid=None, pid_alive=None, disk_free=None,
                 session_exists=session_exists, device="this device", systemctl=None, owner=None, gh=None,
                 ci_attempts=3):
        if lane not in ("personal", "work"):
            raise ValueError("the listener needs the device's lane (personal or work) in the settings")
        self.hub, self.launcher, self.state_dir, self.lane = hub, launcher, state_dir, lane
        self.env, self.prepare, self.usage, self.threshold = dict(env), prepare, usage, threshold
        self.poll, self.beat, self.max_builds, self.hold_dead = poll, beat, max_builds, hold_dead
        self.owner = owner  # github.default: the owner a bare repo name resolves to
        self.log = log or (lambda m: sys.stderr.write("opsctl listen: %s\n" % m))
        self.new_sid = new_sid or _sid
        self.pid_alive = pid_alive or _pid_alive
        self.disk_free = disk_free or (lambda: round(shutil.disk_usage(state_dir).free / 1e9, 1))
        self.session_exists = session_exists
        self.device = device
        self.systemctl = systemctl  # argv -> (rc, stdout); None: no update commands (tests that do not need them)
        self.next_cmd, self.cmd_off = 0, False
        self.gh, self.ci_attempts = gh, ci_attempts  # gh(repo, argv) -> (rc, stdout); None: no CI watch
        self.ci = {}           # PR url -> {job_id, attempts, acted_at, fp, busy, ...} (saved)
        self.ci_next = {}      # PR url -> next time its checks may be read (memory only)
        self.pr_seen = {}      # PR url -> (read at, ci.read() or None): one gh read per CI_EVERY (memory only)
        self.merge_next = {}   # job id -> next time its PRs are checked for a merge (memory only)
        self.merge_wait = set()  # jobs whose complete waits in the outbox: never sent twice (memory only)
        self.merge_seen = set()  # jobs queued for a merge update by this process (memory only)
        self.merge_tried = {}  # job id -> when its merge pass was started (memory only)
        self.closed_noted = []  # PR urls closed without a merge that got their one note (saved)
        os.makedirs(state_dir, mode=0o700, exist_ok=True)
        self.slots = {}        # job id -> slot dict (saved)
        self.handles = {}      # job id -> process handle (memory only)
        self.jobs = {}         # job id -> the latest job seen
        self.near = False
        self.near_sent = None  # the usage state last PUT to the hub
        self.paused = None     # why claims stopped (lane mismatch)
        self.started = False
        self.next_poll = self.next_beat = 0
        self._saved, self._saved_at = None, 0
        self.aux = {}          # "job:role" -> {job_id, role, pid, key, started_at} for Steven and Devops (saved)
        self.aux_handles = {}  # "job:role" -> handle
        self.tries = {}        # "steven:<question id>" or "devops:<flag id>" -> launches so far (saved)

    # ---- loop
    def tick(self, now):
        if not self.started:
            self.started = True
            self._adopt(now)
            self._leftover_update()
            self.next_poll = self.next_beat = now
        self.hub.flush()
        self._reap(now)
        if now >= self.next_beat:
            self.next_beat = now + self.beat
            self._heartbeat(now)
            self._renew_all(now)
        if now >= self.next_poll:
            self.next_poll = now + self.poll
            self._poll(now)
        self._save(now)

    # ---- state
    def _save(self, now):
        """On every change, and once a minute anyway: saved_at tells the watchdog the listener is alive."""
        snap = {"slots": self.slots, "aux": self.aux, "tries": self.tries, "lane": self.lane, "near": self.near,
                "paused": self.paused, "ci": self.ci, "closed_noted": self.closed_noted}
        key = repr(snap)
        if key != self._saved or now - self._saved_at >= 60:
            self._saved, self._saved_at = key, now
            state.update(self.state_dir, listener=dict(snap, saved_at=now))

    def _adopt(self, now):
        d = state.load(self.state_dir).get("listener") or {}
        self.tries = dict(d.get("tries") or {})
        self.ci = {k: v for k, v in (d.get("ci") or {}).items() if isinstance(v, dict)}
        self.closed_noted = [u for u in d.get("closed_noted") or [] if isinstance(u, str)][-200:]
        for k, a in (d.get("aux") or {}).items():
            if isinstance(a, dict) and isinstance(a.get("pid"), int) and self.pid_alive(a["pid"], a.get("session_id")):
                self.aux[k] = a
                self.aux_handles[k] = PidHandle(a["pid"], a.get("session_id"), self.pid_alive)
        saved = d.get("slots") or {}
        for jid, s in saved.items():
            if not isinstance(s, dict) or s.get("role") not in MAIN:
                continue
            s = dict(s)
            if s.get("state") == "running":
                if isinstance(s.get("pid"), int) and self.pid_alive(s["pid"], s.get("session_id")):
                    self.handles[jid] = PidHandle(s["pid"], s.get("session_id"), self.pid_alive, s.get("log"))
                    self.log("job %s: adopted the %s (pid %s)" % (jid, s["role"], s["pid"]))
                    self.slots[jid] = s
                else:
                    self.slots[jid] = s
                    self.log("job %s: its %s ended while the listener was down" % (jid, s["role"]))
                    self._ended(jid, s, -1, now)
                continue
            self.slots[jid] = s

    # ---- hub
    def _heartbeat(self, now):
        running = len([j for j in self.slots.values() if j.get("state") == "running"])
        ok = self.hub.heartbeat(running, self.disk_free())
        state.update(self.state_dir, last_heartbeat_at=_utc(now), last_heartbeat_ok=ok)

    def _drop(self, jid, why):
        h = self.handles.pop(jid, None)
        if h is not None and h.poll() is None:
            h.kill()
        self.slots.pop(jid, None)
        self.log("job %s: %s; slot dropped" % (jid, why))

    def _renew_all(self, now):
        for jid in list(self.slots):
            try:  # a job in review has no lease (the PR is open); its slot stays for the watchdog
                job = self.jobs.get(jid) if (self.jobs.get(jid) or {}).get("state") == "review" else self.hub.renew(jid)
            except LeaseLost:
                job = self._fresh(jid)
                if isinstance(job, dict) and job.get("state") == "done" and self.slots[jid].get("role") == "builder":
                    self._queue_merge(jid, job, now)  # done since the last poll (the Builder or the webhook)
                self._drop(jid, "lease lost")
                continue
            except HubError as e:
                if e.status in GONE:
                    self._drop(jid, "job gone (%s)" % e.status)
                else:
                    self.log("renew of %s failed: %s" % (jid, e))
                continue
            if isinstance(job, dict):
                self.jobs[jid] = job
            s = self.slots.get(jid)
            in_review = (self.jobs.get(jid) or {}).get("state") == "review"  # its PR is open: never failed
            if s and not in_review and s.get("state") == "dead" and s.get("dead_at") is not None \
                    and now - s["dead_at"] >= self.hold_dead:
                self.hub.complete(jid, "failed", note="%s dead for %d min on %s; the hub retries the job"
                                  % (s.get("role"), (now - s["dead_at"]) // 60, self.device))
                self._drop(jid, "dead too long, completed failed")
            elif s:
                self.after_renew(jid, job if isinstance(job, dict) else self.jobs.get(jid), now)

    def after_renew(self, jid, job, now):
        """A waiting agent is resumed once every open question of its job is answered."""
        s = self.slots.get(jid)
        if not s or s.get("state") != "waiting" or not isinstance(job, dict) or _open_questions(job):
            return
        if s["role"] == "builder" and (self._near_now(now) or not self._build_room(jid)):
            return
        seen = set(s.get("seen_q") or [])
        answered = [q for q in job.get("questions") or [] if q.get("answer") is not None and q.get("id") not in seen]
        self._relaunch(jid, s, job, now, answered=answered)

    def _near_now(self, now):
        """The last poll's reading, or the local usage reading right now (it can trip between polls)."""
        if self.near or self.usage is None:
            return self.near
        try:
            return (self.usage.current(now, self.threshold) or {}).get("state") == "near_limit"
        except Exception:
            return False

    def _relaunch(self, jid, s, job, now, answered=(), note=None):
        """Resume the slot's session when it exists here, else start a fresh one from the progress log and branch."""
        role, sid = s["role"], s.get("session_id")
        extra = ("## Why you are running again (from the listener)\n%s" % note) if note else None
        seen = list(s.get("seen_q") or []) + [q.get("id") for q in answered]
        if sid and self.session_exists(s.get("cwd"), sid):
            text = agents.resume_prompt(role, job, answered=answered, extra=extra)
            h = self.launch(jid, role, job, now, resume=sid, text=text)
        else:
            more = agents.resume_prompt(role, job, answered=[q for q in job.get("questions") or []
                                                             if q.get("answer") is not None], extra=extra)
            h = self.launch(jid, role, job, now, text=agents.prompt(role, job, extra=more))
        if h is not None:
            self.slots[jid]["seen_q"] = sorted(set(seen) | set(self.slots[jid].get("seen_q") or []))

    # ---- agents
    def _reap(self, now):
        for k, h in list(self.aux_handles.items()):
            a = self.aux.get(k) or {}
            if h.poll() is None and now - (a.get("started_at") or now) > AUX_MAX:
                self.log("job %s: %s ran over %d min; killed" % (a.get("job_id"), a.get("role"), AUX_MAX // 60))
                h.kill()
            if h.poll() is not None:
                del self.aux_handles[k]
                a = self.aux.pop(k, {})
                self.log("job %s: %s ended" % (a.get("job_id"), a.get("role")))
        for jid, h in list(self.handles.items()):
            rc = h.poll()
            if rc is None:
                continue
            del self.handles[jid]
            s = self.slots.get(jid)
            if s is None:
                continue
            self._ended(jid, s, rc, now)

    def _fresh(self, jid):
        try:
            for j in self.hub.jobs() or []:
                if isinstance(j, dict) and str(j.get("id")) == jid:
                    self.jobs[jid] = j
                    return j
        except HubError as e:
            self.log("cannot read job %s: %s" % (jid, e))
            return False  # unknown: never drop a slot on a hub hiccup
        return None

    def _ended(self, jid, s, rc, now):
        job = self._fresh(jid)
        if job is False:
            job = dict(self.jobs.get(jid) or {}, state="building")
        st = (job or {}).get("state")
        if st == "done" and s.get("role") == "builder":
            self._queue_merge(jid, job, now)  # the Builder merged and ran `opsctl job done` itself
        if job is None or st in ("done", "dead", "needs_answers", "awaiting_approval", "approved", "draft"):
            self.slots.pop(jid, None)
            self.log("job %s: %s ended, job %s" % (jid, s["role"], st or "gone"))
            return
        if _open_questions(job):
            s.update(state="waiting", waiting_since=now)
            self.log("job %s: %s waits for an answer" % (jid, s["role"]))
            return
        s.update(state="dead", dead_at=now, why="exited (rc %s) with the job still %s" % (rc, st))
        self.log("job %s: %s %s; slot dead, waiting for the watchdog and Devops" % (jid, s["role"], s["why"]))

    def launch(self, jid, role, job, now, resume=None, text=None):
        try:
            cwd, overlay = self.prepare(job, role)
        except Exception as e:  # workspace or account trouble: leave a note, let the lease lapse
            self.log("job %s: cannot prepare the workspace: %s" % (jid, e))
            self._note_failure(jid, "workspace: %s" % e)
            return None
        sid = resume or self.new_sid()
        if text is None:
            text = agents.prompt(role, job)
        try:
            cmd = agents.command(role, job, cwd=cwd, session_id=None if resume else sid, resume=resume, text=text,
                                 env=self.env, add_dirs=_add_dirs(cwd, overlay))
        except ValueError as e:  # a bad session id or tier from the hub
            self.log("job %s: cannot build the %s command: %s" % (jid, role, e))
            self._note_failure(jid, "bad %s command: %s" % (role, e))
            return None
        env = agents.env(self.env, role, jid, self.state_dir, gh_token=(overlay or {}).get("GH_TOKEN"))
        env.update({k: v for k, v in (overlay or {}).items() if k != "GH_TOKEN"})
        try:
            h = self.launcher.launch(cmd, env)
        except Exception as e:  # claude missing, bad cwd: say so on the job; the hub retries it
            self.log("job %s: launch of the %s failed: %s" % (jid, role, e))
            self._note_failure(jid, "launch of the %s failed: %s" % (role, e))
            return None
        self.handles[jid] = h
        self.slots[jid] = {"job_id": jid, "role": role, "pid": getattr(h, "pid", None), "session_id": sid,
                           "cwd": cwd, "state": "running", "started_at": now, "dead_at": None,
                           "repos": self._repos(job),
                           "log": getattr(h, "out_path", None), "seen_q": [q.get("id") for q in job.get("questions") or []
                                                                         if q.get("answer") is not None]}
        try:
            repo = (overlay or {}).get("OPSCTL_REPO")
            self.hub.progress(jid, "%s %s on %s (session %s)%s" % (role, "resumed" if resume else "started",
                                                                   self.device, sid,
                                                                   ", repo %s" % repo if repo else ""),
                              session_ref=sid, branch=(overlay or {}).get("OPSCTL_BRANCH"))
        except HubError as e:
            self.log("job %s: progress not posted: %s" % (jid, e))
        self.log("job %s: %s %s (session %s)" % (jid, role, "resumed" if resume else "started", sid))
        return h

    def _note_failure(self, jid, why):
        try:
            self.hub.complete(jid, "failed", note="%s on %s" % (why, self.device))
        except HubError:
            pass

    # ---- poll
    def _check_usage(self, now):
        near_local = False
        if self.usage is not None:
            try:
                self.usage.scan(now)
                cur = self.usage.current(now, self.threshold) or {}
            except Exception as e:  # an unreadable usage file must not stop the queue
                self.log("usage: %s" % e)
                cur = {}
            near_local = cur.get("state") == "near_limit"
            want = "near_limit" if near_local else "ok"
            if want != self.near_sent:
                if want == "ok" and self.near_sent is None:
                    self.near_sent = "ok"  # nothing to lift at start
                else:
                    ttl = max(1, min(1440, int(((cur.get("until") or now + 3600) - now) // 60))) if near_local else None
                    try:
                        if self.hub.set_usage(want, ttl):
                            self.near_sent = want  # else try again next poll
                    except HubError as e:
                        self.log("usage flag not sent: %s" % e)
        near_hub = False
        try:
            for u in self.hub.usage_get() or []:
                if isinstance(u, dict) and u.get("lane") == self.lane and u.get("state") == "near_limit":
                    near_hub = True
        except HubError:
            pass
        was, self.near = self.near, near_local or near_hub
        if self.near != was:
            self.log("usage %s: Builders %s" % ("near the limit" if self.near else "ok",
                                                "paused" if self.near else "resume"))

    def _poll(self, now):
        self._check_usage(now)
        self._commands(now)
        try:
            jobs = self.hub.jobs()
        except HubError as e:
            self.log("cannot list jobs: %s" % e)
            return
        for j in jobs or []:
            if isinstance(j, dict) and str(j.get("id")) in self.slots:
                self.jobs[str(j["id"])] = j
        self.on_poll(jobs or [], now)
        self._merge_update(jobs or [], now)
        if self.paused:
            return
        self._start_queued(now)
        acts = dict(plan(jobs, self.lane))
        for stage, role in (("qualifying", "qualifier"), ("approved", "builder")):
            if role not in acts.values():
                continue
            if role == "qualifier" and len(self._of("qualifier", "running")) >= QUALIFIERS:
                continue
            if role == "builder" and (self.near or len(self._of("builder", "running")) >= self.max_builds
                                      or len(self._of("builder", "queued")) >= self.max_builds):
                continue
            try:
                job = self.hub.claim_stage(stage)
            except HubError as e:
                self.log("claim %s failed: %s" % (stage, e))
                continue
            if not job:
                continue
            jid = str(job.get("id"))
            if jid in self.slots:  # our lease lapsed and the hub handed the job out again: one agent per job
                self._drop(jid, "claimed again after the lease lapsed")
            if job.get("lane") not in (None, self.lane):
                self.paused = "the hub gave job %s of lane %s to this %s device" % (jid, job.get("lane"), self.lane)
                self.log("lane mismatch: %s; claims stopped, check the device registration" % self.paused)
                return
            self.jobs[jid] = job
            if role == "builder" and set(self._repos(job)) & self._busy_repos():
                self._queue(jid, job, now)
            else:
                self.start_stage(jid, role, job, now)

    # ---- build slots
    def _of(self, role, *states):
        return [j for j, s in self.slots.items() if s.get("role") == role and s.get("state") in states]

    def _build_room(self, jid=None):
        """A Builder may run (start, resume or restart) without going over max_builds."""
        return len([j for j in self._of("builder", "running") if j != jid]) < self.max_builds

    def _repos(self, job):
        """The repos a job locks: its repo and related_repos, normalised; raw names when they do not parse."""
        try:
            return claude.job_repos(job, owner=self.owner)
        except claude.RepoError:  # lock what can be read: each name normalised on its own, else as written
            rel = (job or {}).get("related_repos")
            out = []
            for r in [(job or {}).get("repo")] + (rel if isinstance(rel, list) else []):
                try:
                    r = claude.parse_repo(r if isinstance(r, str) else "", owner=self.owner)
                except claude.RepoError:
                    r = str(r or "").strip().lower()
                if r and r not in out:
                    out.append(r)
            return out

    def _busy_repos(self):
        """Repos locked by a live Builder slot (running or waiting). A dead slot (say a finished Builder whose job
        is in review) locks nothing. A slot saved before slots kept their repos takes them from its job once the hub
        has shown it."""
        out = set()
        for jid, s in self.slots.items():
            if s.get("role") == "builder" and s.get("state") in ("running", "waiting"):
                out |= set(s.get("repos") or (self._repos(self.jobs[jid]) if jid in self.jobs else []))
        return out

    def _queue(self, jid, job, now):
        self.slots[jid] = {"job_id": jid, "role": "builder", "state": "queued", "queued_at": now, "pid": None,
                           "session_id": None, "cwd": None, "started_at": None, "dead_at": None, "log": None,
                           "repos": self._repos(job), "seen_q": []}
        self.log("job %s: held until a build slot and its repos (%s) are free" % (jid, ", ".join(self._repos(job))))

    def _start_queued(self, now):
        """Start held jobs, oldest first, whose repos are free, while a build slot is open and usage is ok."""
        for jid in sorted(self._of("builder", "queued"), key=lambda j: self.slots[j].get("queued_at") or 0):
            if self._near_now(now) or not self._build_room():
                return
            s = self.slots[jid]
            if set(s.get("repos") or []) & self._busy_repos():
                continue
            job = self._fresh(jid)
            if job is False:
                continue  # the hub did not answer: try again next poll
            if not job or job.get("state") != "building":
                self._drop(jid, "held job is %s now" % ((job or {}).get("state") or "gone"))
                continue
            del self.slots[jid]
            self.start_stage(jid, "builder", job, now)

    # ---- update commands
    def _pending(self):
        from opsctl.updater import pending_file
        return pending_file(self.state_dir)

    def _update_active(self):
        return self.systemctl(["systemctl", "--user", "is-active", UPDATE_UNIT])[1] in RUNNING

    def _start_update(self, why):
        # --no-block: a oneshot start would wait for the whole pass (up to hours)
        rc = self.systemctl(["systemctl", "--user", "start", "--no-block", UPDATE_UNIT])[0]
        self.log("update: %s; %s %s" % (why, UPDATE_UNIT, "started" if rc == 0 else "did not start (rc %s)" % rc))

    def _leftover_update(self):
        """A command claimed before a restart whose pass never reported: run it again."""
        if self.systemctl is not None and os.path.exists(self._pending()) and not self._update_active():
            self._start_update("a claimed command has no result yet")

    def _commands(self, now):
        if self.systemctl is None or now < self.next_cmd:
            return
        if self._update_active():
            return  # one pass at a time; a command claimed now would get no result from a timer pass
        if os.path.exists(self._pending()):  # its pass ended without a result: run it again, at most hourly
            self.next_cmd = now + CMD_BACKOFF
            self._start_update("a claimed command has no result yet")
            return
        c = self.hub.claim_command()
        if c is False:
            self.next_cmd = now + CMD_BACKOFF
            if not self.cmd_off:
                self.cmd_off = True
                self.log("update: the hub has no command routes yet; asking again hourly")
            return
        self.cmd_off = False
        if not isinstance(c, dict) or not c.get("id"):
            return
        if c.get("kind") != "update":
            self.log("update: command %s of unknown kind %r ignored" % (c.get("id"), c.get("kind")))
            return
        from opsctl.settings import write_atomic
        write_atomic(self._pending(), json.dumps({"command_id": str(c["id"]), "claimed_at": _utc(now)}) + "\n")
        self._start_update("command %s" % c["id"])

    def on_poll(self, jobs, now):
        self._restarts(now)
        for j in jobs:  # a held job the webhook (or a queued complete) marked done
            jid = str(j.get("id")) if isinstance(j, dict) else None
            if jid in self.slots and j.get("state") == "done" and self.slots[jid].get("role") == "builder":
                self._merged(jid, j, now)
        for j in jobs:
            if not isinstance(j, dict) or j.get("lane") not in (None, self.lane) or j.get("flow") != "v3":
                continue
            jid = str(j.get("id"))
            if _active(j, "question") and jid in self.slots:  # Steven runs where the Builder's slot is
                self._steven(jid, j, now)
            for kind in ("stalled", "devops"):
                f = _active(j, kind)
                if f and (jid in self.slots or not j.get("lease_expires_at")):
                    if update_job_device(j) not in (None, self.device):
                        break  # another device's update failure: only that device can repair it
                    self._devops(jid, j, f, now)
                    break
        if self.gh is not None:
            for j in jobs:
                try:
                    if self._merge_check(j, now):
                        continue
                    self._ci_job(j, now)
                except Exception as e:  # a gh or hub hiccup must not stop the queue
                    self.log("job %s: CI check failed: %r" % (j.get("id") if isinstance(j, dict) else "?", e))

    def _aux_running(self, jid, role):
        return "%s:%s" % (jid, role) in self.aux

    def _launch_aux(self, jid, role, job, now, key, text):
        self.tries[key] = self.tries.get(key, 0) + 1  # a failed prepare or launch counts too, so it ends
        try:
            cwd, overlay = self.prepare(job, role)
        except Exception as e:
            self.log("job %s: cannot prepare for %s: %s" % (jid, role, e))
            return None
        sid = self.new_sid()
        cmd = agents.command(role, job, cwd=cwd, session_id=sid, text=text, env=self.env, add_dirs=_add_dirs(cwd, overlay))
        env = agents.env(self.env, role, jid, self.state_dir, gh_token=(overlay or {}).get("GH_TOKEN"))
        env.update({k: v for k, v in (overlay or {}).items() if k != "GH_TOKEN"})
        try:
            h = self.launcher.launch(cmd, env)
        except Exception as e:
            self.log("job %s: launch of %s failed: %s" % (jid, role, e))
            return None
        k = "%s:%s" % (jid, role)
        self.aux[k] = {"job_id": jid, "role": role, "pid": getattr(h, "pid", None), "session_id": sid, "key": key,
                       "started_at": now, "cwd": cwd, "log": getattr(h, "out_path", None)}
        self.aux_handles[k] = h
        self.log("job %s: %s started (%s, try %d)" % (jid, role, key, self.tries[key]))
        return h

    def _escalate(self, jid, q, why):
        """HELPMEE with no model: the owner gets the question; the steven question is answered as escalated."""
        asked = "esc:%s" % q["id"]
        try:
            if not self.tries.get(asked):  # ask the owner once, even when the answer below has to be retried
                if self.hub.ask(jid, "HELPMEE (%s): %s" % (why, q.get("text")), audience="owner") is False:
                    raise HubError("ask refused")
                self.tries[asked] = 1
            self.hub.answer(q["id"], ESCALATED % why)
            self.log("job %s: question %s escalated as HELPMEE (%s)" % (jid, q["id"], why))
        except HubError as e:
            self.log("job %s: HELPMEE for %s not raised: %s" % (jid, q.get("id"), e))

    def _steven(self, jid, job, now):
        if job.get("state") not in ("building", "review") or self._aux_running(jid, "steven"):
            return
        open_q = [q for q in job.get("questions") or [] if q.get("audience") == "steven" and q.get("answer") is None]
        if not open_q:
            return
        q = open_q[0]
        why = rules.needs_owner(q.get("text"))
        key = "steven:%s" % q["id"]
        if why is None and self.tries.get(key, 0) >= AUX_TRIES:
            why = "BigBossSteven could not answer it in %d tries" % AUX_TRIES
        if why:
            self._escalate(jid, q, why)
            return
        self._launch_aux(jid, "steven", job, now, key, agents.prompt("steven", job, question=q))

    def _devops(self, jid, job, f, now):
        if self._aux_running(jid, "devops"):
            return
        key = "devops:%s" % (f.get("id") or "%s-%s" % (f.get("kind"), f.get("set_at")))
        if self.tries.get(key, 0) >= AUX_TRIES:
            if not self.tries.get(key + ":helpmee"):
                try:
                    self.hub.set_flag(jid, "helpmee", "devops could not clear %s in %d tries: %s"
                                      % (f.get("kind"), AUX_TRIES, " ".join(str(f.get("reason") or "").split())[:300]))
                    self.tries[key + ":helpmee"] = 1
                except HubError as e:
                    self.log("job %s: helpmee not set: %s" % (jid, e))
            return
        extra = "\n\n".join(x for x in (self._slot_facts(jid), self._ci_facts(jid)) if x)
        self._launch_aux(jid, "devops", job, now, key, agents.prompt("devops", job, flag=f, extra=extra))

    def _slot_facts(self, jid):
        s = self.slots.get(jid)
        if not s:
            return "## This device\nNo agent of this job runs here."
        return ("## This device\nslot: role %s, state %s, pid %s, session %s, log %s%s"
                % (s.get("role"), s.get("state"), s.get("pid"), s.get("session_id"), s.get("log"),
                   ", why: %s" % s["why"] if s.get("why") else ""))

    # ---- CI of the job's PRs
    def _job_prs(self, job):
        """The job's PR urls (pr_url, then any pr_urls in progress) that are on one of the job's repos."""
        urls = [job.get("pr_url")] + [u for p in job.get("progress") or [] if isinstance(p, dict)
                                      for u in (p.get("pr_urls") if isinstance(p.get("pr_urls"), list) else [])]
        repos, out = set(self._repos(job)), []
        for u in urls:
            if isinstance(u, str) and agents.PR_URL.fullmatch(u) and u not in out:
                if agents.pr_repo(u) in repos:
                    out.append(u)
        return out

    def _read_pr(self, jid, pr, now):
        """ci.read() of one PR, or None when gh failed; read at most once per CI_EVERY (merge check and CI watch
        share the read)."""
        from opsctl import ci
        hit = self.pr_seen.get(pr)
        if hit and now - hit[0] < CI_EVERY:
            return hit[1]
        rc, out = self.gh(agents.pr_repo(pr), ci.view_argv(pr))
        st = None
        if rc != 0:
            self.log("job %s: cannot read %s (gh rc %s)" % (jid, pr, rc))
        else:
            try:
                st = ci.read(json.loads(out))
            except ValueError as e:  # json's errors are ValueErrors too
                self.log("job %s: %s unreadable: %s" % (jid, pr, e))
        self.pr_seen[pr] = (now, st)
        return st

    # ---- merged PRs (any lane: work repos have no webhook)
    def _merge_check(self, j, now):
        """A review job of this lane whose PRs gh shows all merged is completed done. True when it was."""
        if not isinstance(j, dict) or j.get("flow") != "v3" or j.get("lane") not in (None, self.lane) \
                or j.get("state") != "review":
            return False
        jid = str(j.get("id"))
        if jid in self.merge_wait or self.merge_next.get(jid, 0) > now:
            return False
        self.merge_next[jid] = now + CI_EVERY
        prs = self._job_prs(j)
        if not prs:
            return False  # nothing to be merged: never done from here
        branch = j.get("branch") or "ops/%s" % jid
        seen = []
        for pr in prs:
            st = self._read_pr(jid, pr, now)
            if st is None or st["cross"] or st["branch"] != branch:
                return False  # gh failed, or a fork or another branch: not ours to act on
            seen.append((pr, st))
        if not all(st["merged"] for _, st in seen):
            for pr, st in seen:
                if not st["open"] and not st["merged"] and jid in self.slots and pr not in self.closed_noted:
                    self.closed_noted = (self.closed_noted + [pr])[-200:]
                    self._ci_note(jid, "%s was closed without a merge; the job stays in review (reopen or merge "
                                       "it, or fail the job on the website)" % pr)
            return False
        urls = ", ".join(prs)
        try:
            r = self.hub.complete(jid, "done", note="merged: %s (seen by the listener)" % urls)
        except LeaseLost:
            r = False
        except HubError as e:
            r = False if e.status in (403, 404, 409) else "error"
            if r == "error":
                self.log("job %s: complete after the merge failed: %s" % (jid, e))
                return False
        if r is None:
            self.merge_wait.add(jid)  # queued in the outbox: the job list shows done once it lands
            self.log("job %s: PRs merged; complete queued in the outbox" % jid)
            return True
        if r is not True:
            job = self._fresh(jid)
            if not (isinstance(job, dict) and job.get("state") == "done" and jid in self.slots):
                if jid not in self.slots:
                    self.merge_next[jid] = now + MERGE_REFUSED  # another device's job: quiet
                return False
            j = job  # the webhook marked it done first
        self._merged(jid, j, now, merged_at=max(st["merged_at"] for _, st in seen) or None,
                     note="merged: %s (seen by the listener)" % urls)
        return True

    def _merged(self, jid, job, now, merged_at=None, note=None):
        """A job this device held is done with its PRs merged: note it, queue the merge update, drop the slot
        (a Builder still running ends on its own) and its CI records."""
        if note:
            self._ci_note(jid, note)  # a hub before v3.14 refuses progress on a done job: logged only
        self._queue_merge(jid, job, now, merged_at)
        self.merge_wait.discard(jid)
        h = self.handles.get(jid)
        if jid in self.slots and not (h is not None and h.poll() is None):
            self._drop(jid, "PR merged, job done")
        for pr in [p for p, r in self.ci.items() if r.get("job_id") == jid]:
            self.ci.pop(pr, None)

    def _queue_merge(self, jid, job, now, merged_at=None):
        from opsctl.updater import merge_queue
        if jid in self.merge_seen or not self._job_prs(job or {}):
            return
        self.merge_seen.add(jid)
        merge_queue(self.state_dir, add={"job_id": jid, "repos": self._repos(job), "merged_at": merged_at or _utc(now)})
        self.log("job %s: merged; an update pass for %s is queued" % (jid, ", ".join(self._repos(job))))

    def _merge_update(self, jobs, now):
        """Start one update pass for the oldest queued merge once no job builds, no agent of this device runs, and
        no other pass or command is on. A pass that ended without clearing its entry is started again hourly."""
        from opsctl.updater import blocking_slots, held_here, marker_file, merge_queue
        if self.systemctl is None:
            return
        q = merge_queue(self.state_dir)
        if not q:
            return
        e = q[0]
        jid = str(e["job_id"])
        if now - self.merge_tried.get(jid, -CMD_BACKOFF) < CMD_BACKOFF:
            return
        skip = held_here(self.slots)
        if any(isinstance(j, dict) and j.get("state") == "building" and str(j.get("id")) not in skip for j in jobs):
            return
        if blocking_slots(self.slots) or os.path.exists(self._pending()) or self._update_active():
            return
        from opsctl.settings import write_atomic
        write_atomic(marker_file(self.state_dir), json.dumps(e) + "\n")
        self.merge_tried[jid] = now
        self._save(now)  # the pass reads the slots from the state file
        self._start_update("job %s merged" % jid)

    def _ci_job(self, j, now):
        if not isinstance(j, dict) or j.get("flow") != "v3" or j.get("lane") not in (None, self.lane) \
                or j.get("state") != "review":
            return
        jid = str(j.get("id"))
        s = self.slots.get(jid)
        if not s or s.get("role") != "builder" or s.get("state") != "dead":
            return  # a running Builder watches its own CI; a waiting one has a question open
        if any(a.get("job_id") == jid for a in self.aux.values()) or any(_active(j, k) for k in CI_HOLD):
            return
        if os.path.exists(os.path.join(self.state_dir, "requests", "%s.json" % jid)):
            return  # a restart or hand-back is about to resume the Builder
        for pr in self._job_prs(j):
            if self._ci_pr(jid, j, pr, now):
                return  # one action per job per poll

    def _ci_note(self, jid, text):
        try:
            self.hub.progress(jid, text)
        except HubError as e:
            self.log("job %s: CI note not posted: %s" % (jid, e))

    def _ci_pr(self, jid, job, pr, now):
        """Read one PR's CI and act on it. True when it acted."""
        from opsctl import ci
        if self.ci_next.get(pr, 0) > now:
            return False
        self.ci_next[pr] = now + CI_EVERY
        repo = agents.pr_repo(pr)
        st = self._read_pr(jid, pr, now)
        if st is None:
            return False
        branch = job.get("branch") or "ops/%s" % jid
        if not st["open"]:
            self.ci.pop(pr, None)  # merged or closed: nothing left to watch
            return False
        if st["cross"] or st["branch"] != branch or not st["head"]:
            return False  # merged, closed, from a fork or not the job's branch: not ours to touch
        rec = self.ci.setdefault(pr, {"job_id": jid, "attempts": 0})
        if st["status"] == "pending":
            return False
        names = ", ".join(agents._one(f["name"], 100) for f in st["failing"])[:300]  # one line each (hub notes)
        if st["status"] == "green":
            if rec.get("busy"):
                rec["busy"] = False
                self._ci_note(jid, "CI: %s is green again (attempt %d of %d)" % (pr, rec["attempts"], self.ci_attempts))
            return False
        fp = "%s|%s|%s" % (st["head"], st["status"], names)
        if rec.get("fp") == fp and now - (rec.get("acted_at") or 0) < CI_SETTLE:
            return False
        what = ("has a merge conflict with %s" % agents._one(st["base"], 100) if st["status"] == "conflict"
                else "fails %s" % names)
        if rec["attempts"] >= self.ci_attempts:
            if not rec.get("exhausted"):
                why = "CI: %s still %s after %d attempts (branch %s); the owner must look" % (
                    pr, what, rec["attempts"], branch)
                try:
                    self.hub.set_flag(jid, "helpmee", why)
                except HubError as e:
                    self.log("job %s: helpmee not set: %s" % (jid, e))
                    return False
                rec.update(exhausted=True, busy=False)
                self._ci_note(jid, why)
            return False
        rec.update(attempts=rec["attempts"] + 1, acted_at=now, fp=fp, busy=True)
        n = (rec["attempts"], self.ci_attempts)
        if st["status"] == "red" and rec.get("updated_head") != st["head"]:
            rc, out = self.gh(repo, ci.behind_argv(repo, st["base"], st["head"]))
            behind = int(out.strip()) if rc == 0 and out.strip().isdigit() else 0
            if behind > 0:
                rc, _ = self.gh(repo, ci.update_argv(repo, pr.rsplit("/", 1)[1], st["head"]))
                if rc == 0:
                    rec["updated_head"] = st["head"]
                    self._ci_note(jid, "CI: %s fails %s and was %d commit(s) behind %s: the listener updated the "
                                       "branch (a merge on GitHub, no force); re-checking (attempt %d of %d)"
                                  % ((pr, names, behind, agents._one(st["base"], 100)) + n))
                    return True
                self.log("job %s: update-branch of %s failed (gh rc %s); Devops next" % (jid, pr, rc))
        rec["task"] = {"repo": repo, "pr": pr, "branch": branch, "base": st["base"], "status": st["status"],
                       "failing": st["failing"][:20]}
        reason = "CI: %s (repo %s, branch %s) %s" % (pr, repo, branch, what)
        try:
            self.hub.set_flag(jid, "devops", reason)
        except Exception as e:  # any failure: not tried, so try again next poll
            rec.update(attempts=rec["attempts"] - 1, fp=None)
            self.log("job %s: devops flag not set: %s" % (jid, e))
            return False
        self._ci_note(jid, "CI: %s %s; Devops is asked to fix it on %s or hand it back to the Builder "
                           "(attempt %d of %d)" % ((pr, what, branch) + n))
        return True

    def _ci_facts(self, jid):
        """The CI task the listener gave Devops for this job, or "" (listener text; check names are data)."""
        for pr, rec in self.ci.items():
            t = rec.get("task")
            if rec.get("job_id") == jid and rec.get("busy") and isinstance(t, dict):
                checks = "\n".join("%s %s" % (f.get("name"), f.get("url")) for f in t.get("failing") or [])
                return ("## CI to fix (from the listener)\nRepo: %s\nPR: %s\nBranch: %s\nBase: %s\nStatus: %s\n"
                        "Fix it on the PR branch with `opsctl job ci-push`, or, when the failure is in the job's own "
                        "code, hand it back with `opsctl job handback` (see your system prompt).\nFailing checks:\n%s"
                        % (t.get("repo"), pr, agents._fact("branch", t.get("branch")), agents._one(t.get("base"), 100),
                           t.get("status"), agents.data_block("failing-checks", checks or "(none: a merge conflict)")))
        return ""

    def _restarts(self, now):
        d = os.path.join(self.state_dir, "requests")
        try:
            names = sorted(os.listdir(d))
        except OSError:
            return
        import json
        for n in names:
            if not n.endswith(".json") or n.startswith("."):
                continue
            p = os.path.join(d, n)
            try:
                with open(p) as f:
                    rq = json.load(f)
            except (OSError, ValueError):
                rq = {}
            jid = str(rq.get("job_id") or "")
            s = self.slots.get(jid)
            if s is None or n != "%s.json" % jid:
                self.log("restart request %s: no job of this device; dropped" % n)
                os.remove(p)
                continue
            if s.get("state") == "queued":
                self.log("restart request %s: the job is held and nothing runs yet; dropped" % n)
                os.remove(p)
                continue
            if s["role"] == "builder" and (self._near_now(now) or not self._build_room(jid)):
                continue  # kept until usage is ok again and a build slot is open
            job = self._fresh(jid)
            if not job or _open_questions(job):
                continue  # kept: a waiting agent is resumed by its answers, not restarted without them
            h = self.handles.pop(jid, None)
            if h is not None and h.poll() is None:
                h.kill()
            os.remove(p)
            if rq.get("kind") == "ci-handback":  # check output keeps its lines
                branch = agents._fact("branch", job.get("branch") or "ops/%s" % jid)
                self._ci_note(jid, "CI: the Builder is resumed to fix the failing check on %s" % branch)
                text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x08\x0b-\x1f\x7f]", "", str(rq.get("note") or ""))
                self._relaunch(jid, s, job, now, note=CI_HANDBACK % (branch, agents.data_block(
                    "ci-handback", text[:4000])))
                continue
            note = " ".join(str(rq.get("note") or "").split())[:500]
            self._relaunch(jid, s, job, now, note="Devops restarted you. Its note:\n%s"
                           % agents.data_block("devops-note", note))

    def start_stage(self, jid, role, job, now):
        sid = job.get("session_ref")
        if sid and self.slots.get(jid) is None and self._resumable(job, role, sid):
            text = agents.resume_prompt(role, job, answered=[q for q in job.get("questions") or []
                                                             if q.get("answer") is not None],
                                        extra=agents.prompt(role, job))
            return self.launch(jid, role, job, now, resume=sid, text=text)
        return self.launch(jid, role, job, now)

    def _resumable(self, job, role, sid):
        """A session of this role made on this device (the progress log says which role started it)."""
        for p in reversed(job.get("progress") or []):
            t = p.get("text") or ""
            if sid in t:
                # launch() writes "<role> started|resumed on <device> (session <sid>)"; match the device exactly,
                # so bob@pc1 never takes alice@pc1's (or "lice@pc1"'s) session
                return (t.startswith(role + " ") and (" on %s (" % self.device) in t
                        and self.session_exists(None, sid))
        return False


def _systemctl(argv):
    import subprocess
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return 127, ""
    return p.returncode, (p.stdout or "").strip()


def main(env=None, out=None, dry=False):
    """`opsctl listen`: the loop until SIGTERM or Ctrl-C. Agents keep running when it stops."""
    import signal
    from opsctl import ci, claude, config, settings
    from opsctl.state import acquire_lock
    from opsctl.device import device_name
    from opsctl.hub import CliHub
    from opsctl.outbox import Outbox
    from opsctl.proc import ProcLauncher
    from opsctl.usage import Usage
    env = dict(os.environ if env is None else env)
    out = out or sys.stdout
    try:
        conf = settings.load(env)
    except settings.SettingsError as e:
        out.write("opsctl listen: %s\n" % e)
        return 1
    if conf["lane"] not in ("personal", "work"):
        out.write("opsctl listen: set the device's lane first (settings.json \"lane\": personal or work)\n")
        return 1
    sd = config.state_dir(env)
    token = claude.take_token(env)  # from here on only claude children see it
    if dry:
        return dry_run(CliHub(cli=config.hub_cli(env), env=env), conf["lane"], out)
    lock = acquire_lock(sd)
    if lock is None:
        out.write("opsctl listen: another opsctl is using %s\n" % sd)
        return 1
    hub = CliHub(cli=config.hub_cli(env), env=env, outbox=Outbox(os.path.join(sd, "outbox")))
    from opsctl import attachments, workspace
    from opsctl.accounts import GitHub
    child = claude.with_oauth_token(env, token=token)
    prep = workspace.Preparer(work_root=workspace.work_root(env, conf), legacy_root=workspace.legacy_root(env), state_dir=sd,
                              env=env, github=GitHub(conf["github"], env),  # git and gh never see the oauth token
                              lane=conf["lane"],
                              attach=attachments.Fetcher(env, conf, hub=hub, log=lambda m: out.write("opsctl listen: %s\n" % m)))
    L = Listener(hub, ProcLauncher(os.path.join(sd, "logs")), sd, conf["lane"], child, prep,
                 usage=Usage(sd, logs_dir=os.path.join(sd, "logs")), threshold=conf["usage_threshold_pct"],
                 device=device_name(env), systemctl=_systemctl, max_builds=conf["max_builds"],
                 owner=conf["github"]["default"], ci_attempts=conf["ci_fix_attempts"],
                 gh=ci.Gh(GitHub(conf["github"], env), env))
    stop = []
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.append(1))
    out.write("opsctl listen: lane %s, state %s\n" % (conf["lane"], sd))
    out.flush()
    while not stop:
        try:
            L.tick(time.time())
        except Exception as e:  # one bad tick must not stop the queue; the state file keeps the slots
            out.write("opsctl listen: tick failed: %r\n" % e)
            out.flush()
        time.sleep(1)
    return 0
