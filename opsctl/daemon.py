"""The queue loop: claim while idle, run one job at a time, renew and heartbeat every 60 s, complete.

Driven by tick(now), once a second in production and with a fake clock in tests. Renew runs only while the run
has no outcome. A run that ends "dead" (controller killed) or loses its lease (409) is stopped and never
completed: the hub's lease timer returns the job to ready within 11 minutes. At start, a run left in the state
file by an earlier opsctl process is stopped the same way and never renewed.
"""
import fcntl
import json
import os
import shutil
import sys
import time

from opsctl import notes, state
from opsctl.device import device_name
from opsctl.hub import HubError, LeaseLost


GONE = {403, 404}  # the job is not ours any more (cancelled, other lane): same as a lost lease


def _utc(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def acquire_lock(state_dir):
    """One daemon per state dir: the open lock file, or None when another daemon holds it."""
    os.makedirs(state_dir, mode=0o700, exist_ok=True)
    h = open(os.path.join(state_dir, "daemon.lock"), "w")
    try:
        fcntl.flock(h, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        h.close()
        return None
    return h


class Daemon:
    def __init__(self, hub, make_run, state_dir, disk_free=None, poll=30, beat=60, log=None):
        self.hub, self.make_run, self.state_dir = hub, make_run, state_dir
        os.makedirs(state_dir, mode=0o700, exist_ok=True)
        self._saved = None
        self.disk_free = disk_free or (lambda: round(shutil.disk_usage(state_dir).free / 1e9, 1))
        self.poll, self.beat = poll, beat
        self.log = log or (lambda m: sys.stderr.write("opsctl: %s\n" % m))
        self.run = None
        self.attempt = 1
        self.device = device_name()
        self.lane = None           # the lane from the device's settings; None runs any job (old behaviour)
        self.paused = None         # why claims stopped; None while they run
        self.next_poll = self.next_beat = self.next_renew = None
        self.started = False

    # ---- loop
    def tick(self, now):
        if not self.started:
            self.started = True
            state.update(self.state_dir, claims_paused=None)
            self._stop_leftover()
            self.next_poll = self.next_beat = now
        self.hub.flush()
        if now >= self.next_beat:
            self._heartbeat(now)
        if self.run is None:
            if now >= self.next_poll and self.paused is None:
                self.next_poll = now + self.poll
                self._claim(now)
            return
        self.run.tick(now)
        if self.run.outcome:
            self._finish(now)
            return
        if now >= self.next_renew:
            self.next_renew = now + self.beat
            self._renew(now)
        self._save_run()

    def _save_run(self):
        if self.run is None:
            return
        snap = self.run.state()
        key = json.dumps(snap, sort_keys=True)
        if key != self._saved:
            self._saved = key
            state.update(self.state_dir, run=snap)

    def shutdown(self, reason="opsctl stopped"):
        """Stop the current run (its lease then expires), leave a note on its job, and forget it."""
        if self.run is not None:
            self._note(self.run.job_id, notes.abandoned(self.device, "stopped"))
        self._drop(reason)

    def _drop(self, reason):
        if self.run is not None:
            self.run.stop(reason)
            self.run = None
        state.update(self.state_dir, run=None)

    def _pause(self, why):
        """Stop claiming until opsctl restarts. The job's lease is left to expire, never renewed."""
        self.paused = why
        self.log(why)
        state.update(self.state_dir, claims_paused=why)

    def _note(self, job_id, text):
        """A report the attempt leaves behind. The hub may refuse it (lease gone); that is fine."""
        try:
            self.hub.report(job_id, text)
        except Exception as e:  # a note must never stop the loop
            self.log("could not leave a note on job %s: %s" % (job_id, e))

    # ---- steps
    def _heartbeat(self, now):
        self.next_beat = now + self.beat
        running = 1 if self.run is not None else 0
        ok = self.hub.heartbeat(running, self.disk_free())
        state.update(self.state_dir, last_heartbeat_at=_utc(now), last_heartbeat_ok=ok)

    def _claim(self, now):
        try:
            job = self.hub.claim()
        except HubError as e:
            self.log("claim failed: %s" % e)
            return
        if not job:
            return
        self.log("claimed job %s: %s" % (job.get("id"), job.get("title")))
        if self.lane is not None and job.get("lane") != self.lane:
            self._pause("lane mismatch: the hub gave job %s of lane %s to this %s device; claims stopped, check "
                        "the device registration and the lane in the settings" % (job.get("id"), job.get("lane"),
                                                                                    self.lane))
            return
        self.attempt = notes.attempt_of(job)
        self.run = self.make_run(job)
        self.run.start(now)
        self.next_renew = now
        if self.run.outcome:
            self._finish(now)
            return
        self.run.tick(now)
        if self.run.outcome:
            self._finish(now)
            return
        self.next_renew = now + self.beat
        self._renew(now)
        self._save_run()

    def _renew(self, now):
        try:
            job = self.hub.renew(self.run.job_id)
        except LeaseLost:
            self.log("lease lost for job %s: stopping the run" % self.run.job_id)
            self._note(self.run.job_id, notes.stopped(self.attempt, self.device, "lease lost (409)"))
            self._drop("lease lost")
            self.next_poll = now + self.poll
            return
        except HubError as e:
            if e.status in GONE:
                self.log("job %s is gone (%d): stopping the run" % (self.run.job_id, e.status))
                self._note(self.run.job_id, notes.stopped(self.attempt, self.device,
                                                          "job gone (%d) on renew" % e.status))
                self._drop("job gone")
                self.next_poll = now + self.poll
                return
            self.log("renew failed: %s" % e)
            return
        if isinstance(job, dict):
            self.run.feed_answers(job.get("questions"))

    def _finish(self, now):
        kind, pr, note = self.run.outcome
        jid = self.run.job_id
        log = getattr(self.run, "log_path", None)
        if kind == "dead":
            self.log("job %s: %s; not renewing, the hub returns it to ready" % (jid, note))
            self._note(jid, notes.failure(self.attempt, self.device, "%s; %s" % (note, notes.LEASE), log))
        else:
            result = "done" if kind == "done" else "failed"
            self.log("job %s %s%s" % (jid, result, " " + pr if pr else ""))
            if result == "failed":
                note = notes.failure(self.attempt, self.device, note, log)
            self.hub.complete(jid, result, pr_url=pr, note=note)
        self.run = None
        state.update(self.state_dir, run=None, last_result={"job_id": jid, "result": kind, "pr_url": pr, "note": note})
        self.next_poll = now + self.poll

    def _stop_leftover(self):
        saved = state.load(self.state_dir).get("run")
        if not isinstance(saved, dict) or not isinstance(saved.get("job"), dict):
            return
        self.log("stopping run of job %s left by an earlier opsctl" % saved["job"].get("id"))
        r = self.make_run(dict(saved["job"]))
        r.adopt(saved)
        r.stop("left over from an earlier opsctl")
        if saved["job"].get("id") is not None:
            self._note(str(saved["job"]["id"]), notes.abandoned(self.device, "restarted"))
        state.update(self.state_dir, run=None)
