"""The listener: the always-on part of the coding setup. It runs no model itself.

It polls the hub for its lane's jobs and starts the agent a job needs: a Qualifier for a qualifying job nobody holds,
a Builder for an approved one. It holds the lease of every job it claimed and renews it every `beat` seconds while
the job's slot exists, whether the agent runs, waits for an answer (it exited after asking) or is dead (it exited
without finishing, or was killed). A dead agent is never relaunched by the listener on its own: the watchdog marks
the job stalled and Devops asks for a restart. A dead slot held longer than `hold_dead` is completed failed, so the
hub retries the job.

State: state.json key "listener" holds the slots (job id -> role, pid, session id, cwd, state ...). A restarted
listener adopts them: a live agent is kept, a gone one is dead. Stopping the listener leaves agents running.
Driven by tick(now), once a second in production and with a fake clock in tests.
"""
import os
import shutil
import sys
import time
import uuid

from opsctl import agents, state
from opsctl.hub import HubError, LeaseLost

GONE = {403, 404}
MAIN = ("qualifier", "builder")  # roles that hold a job's lease, one slot per job


def _utc(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def _sid():
    return str(uuid.uuid4())


def session_exists(cwd, sid):
    """Claude keeps a session's transcript under ~/.claude/projects/<dir>/<sid>.jsonl; --resume needs it."""
    import glob
    return bool(glob.glob(os.path.join(os.path.expanduser("~/.claude/projects"), "*", "%s.jsonl" % sid)))


def _pid_alive(pid, sid):
    from opsctl.run import _is_ours
    return _is_ours(pid, sid)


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


def _unheld_qualifying(j):
    return j.get("state") == "qualifying" and not j.get("lease_expires_at") and not j.get("holder")


def plan(jobs, lane, near=False):
    """What the listener would start for each job: [(job id, action)]. Used by tick and by --dry-run."""
    out = []
    for j in jobs or []:
        if not isinstance(j, dict) or j.get("flow") not in (None, "v3") or j.get("lane") not in (None, lane):
            continue
        if _unheld_qualifying(j):
            out.append((j["id"], "qualifier"))
        elif j.get("state") == "approved":
            out.append((j["id"], "wait (usage near the limit)" if near else "builder"))
    return out


def dry_run(hub, lane, out):
    jobs = hub.jobs()
    acts = plan(jobs, lane)
    if not acts:
        out.write("nothing to start\n")
    for jid, act in acts:
        out.write("%s: would %s\n" % (jid, act if act.startswith("wait") else "start " + act))
    return 0


class Listener:
    def __init__(self, hub, launcher, state_dir, lane, env, prepare, usage=None, threshold=90, poll=30, beat=60,
                 max_jobs=2, hold_dead=6 * 3600, log=None, new_sid=None, pid_alive=None, disk_free=None,
                 session_exists=session_exists, device="this device"):
        if lane not in ("personal", "work"):
            raise ValueError("the listener needs the device's lane (personal or work) in the settings")
        self.hub, self.launcher, self.state_dir, self.lane = hub, launcher, state_dir, lane
        self.env, self.prepare, self.usage, self.threshold = dict(env), prepare, usage, threshold
        self.poll, self.beat, self.max_jobs, self.hold_dead = poll, beat, max_jobs, hold_dead
        self.log = log or (lambda m: sys.stderr.write("opsctl listen: %s\n" % m))
        self.new_sid = new_sid or _sid
        self.pid_alive = pid_alive or _pid_alive
        self.disk_free = disk_free or (lambda: round(shutil.disk_usage(state_dir).free / 1e9, 1))
        self.session_exists = session_exists
        self.device = device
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

    # ---- loop
    def tick(self, now):
        if not self.started:
            self.started = True
            self._adopt(now)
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
        snap = {"slots": self.slots, "lane": self.lane, "near": self.near, "paused": self.paused}
        key = repr(snap)
        if key != self._saved or now - self._saved_at >= 60:
            self._saved, self._saved_at = key, now
            state.update(self.state_dir, listener=dict(snap, saved_at=now))

    def _adopt(self, now):
        saved = (state.load(self.state_dir).get("listener") or {}).get("slots") or {}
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
            try:
                job = self.hub.renew(jid)
            except LeaseLost:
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
            if s and s.get("state") == "dead" and s.get("dead_at") is not None and now - s["dead_at"] >= self.hold_dead:
                self.hub.complete(jid, "failed", note="%s dead for %d min on %s; the hub retries the job"
                                  % (s.get("role"), (now - s["dead_at"]) // 60, self.device))
                self._drop(jid, "dead too long, completed failed")
            elif s:
                self.after_renew(jid, job if isinstance(job, dict) else self.jobs.get(jid), now)

    def after_renew(self, jid, job, now):
        """Hook for answers and resumes (questions, Steven)."""

    # ---- agents
    def _reap(self, now):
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
        if job is None or st in ("done", "dead", "review", "needs_answers", "awaiting_approval", "approved", "draft"):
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
        cmd = agents.command(role, job, cwd=cwd, session_id=None if resume else sid, resume=resume, text=text)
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
                           "log": getattr(h, "out_path", None), "seen_q": [q.get("id") for q in job.get("questions") or []
                                                                         if q.get("answer") is not None]}
        try:
            self.hub.progress(jid, "%s %s on %s (session %s)" % (role, "resumed" if resume else "started",
                                                                 self.device, sid),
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
                        self.hub.set_usage(want, ttl)
                        self.near_sent = want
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
        try:
            jobs = self.hub.jobs()
        except HubError as e:
            self.log("cannot list jobs: %s" % e)
            return
        for j in jobs or []:
            if isinstance(j, dict) and str(j.get("id")) in self.slots:
                self.jobs[str(j["id"])] = j
        self.on_poll(jobs or [], now)
        if self.paused:
            return
        acts = dict(plan(jobs, self.lane, self.near))
        busy = len([s for s in self.slots.values() if s.get("role") in MAIN and s.get("state") == "running"])
        for stage, role in (("qualifying", "qualifier"), ("approved", "builder")):
            if busy >= self.max_jobs or role not in acts.values():
                continue
            if role == "builder" and self.near:
                continue
            try:
                job = self.hub.claim_stage(stage)
            except HubError as e:
                self.log("claim %s failed: %s" % (stage, e))
                continue
            if not job:
                continue
            jid = str(job.get("id"))
            if job.get("lane") not in (None, self.lane):
                self.paused = "the hub gave job %s of lane %s to this %s device" % (jid, job.get("lane"), self.lane)
                self.log("lane mismatch: %s; claims stopped, check the device registration" % self.paused)
                return
            self.jobs[jid] = job
            self.start_stage(jid, role, job, now)
            busy += 1

    def on_poll(self, jobs, now):
        """Hook for flags (Steven, Devops) and restart requests."""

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
                return t.startswith(role + " ") and self.device in t and self.session_exists(None, sid)
        return False


def main(env=None, out=None, dry=False):
    """`opsctl listen`: the loop until SIGTERM or Ctrl-C. Agents keep running when it stops."""
    import signal
    from opsctl import config, kit, settings
    from opsctl.daemon import acquire_lock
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
    token = kit.take_token(env)  # from here on only claude children see it
    if dry:
        return dry_run(CliHub(cli=config.hub_cli(env), env=env), conf["lane"], out)
    lock = acquire_lock(sd)
    if lock is None:
        out.write("opsctl listen: another opsctl is using %s\n" % sd)
        return 1
    hub = CliHub(cli=config.hub_cli(env), env=env, outbox=Outbox(os.path.join(sd, "outbox")))
    from opsctl import workspace
    child = kit.with_oauth_token(env, token=token)
    prep = workspace.Preparer(conf, child, state_dir=sd)
    L = Listener(hub, ProcLauncher(os.path.join(sd, "logs")), sd, conf["lane"], child, prep,
                 usage=Usage(sd, logs_dir=os.path.join(sd, "logs")), threshold=conf["usage_threshold_pct"],
                 device=device_name())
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
