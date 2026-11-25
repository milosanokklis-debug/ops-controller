"""The queue loop: claim while idle, run one job at a time, renew and heartbeat every 60 s, complete.

Driven by tick(now), once a second in production and with a fake clock in tests. Renew runs only while the run
has no outcome. A run that ends "dead" (controller killed) or loses its lease (409) is stopped and never
completed: the hub's lease timer returns the job to ready within 11 minutes. At start, a run left in the state
file by an earlier opsctl process is stopped the same way and never renewed.
"""
import shutil
import sys
import time

from opsctl import state
from opsctl.hub import HubError, LeaseLost


def _utc(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


class Daemon:
    def __init__(self, hub, make_run, state_dir, disk_free=None, poll=30, beat=60, log=None):
        self.hub, self.make_run, self.state_dir = hub, make_run, state_dir
        self.disk_free = disk_free or (lambda: round(shutil.disk_usage(state_dir).free / 1e9, 1))
        self.poll, self.beat = poll, beat
        self.log = log or (lambda m: sys.stderr.write("opsctl: %s\n" % m))
        self.run = None
        self.next_poll = self.next_beat = self.next_renew = None
        self.started = False

    # ---- loop
    def tick(self, now):
        if not self.started:
            self.started = True
            self._stop_leftover()
            self.next_poll = self.next_beat = now
        self.hub.flush()
        if now >= self.next_beat:
            self._heartbeat(now)
        if self.run is None:
            if now >= self.next_poll:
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
        if self.run is not None:
            state.update(self.state_dir, run=self.run.state())

    def shutdown(self, reason="opsctl stopped"):
        """Stop the current run (its lease then expires) and forget it."""
        if self.run is not None:
            self.run.stop(reason)
            self.run = None
        state.update(self.state_dir, run=None)

    # ---- steps
    def _heartbeat(self, now):
        self.next_beat = now + self.beat
        running = 1 if self.run is not None else 0
        ok = self.hub.heartbeat(running, self.disk_free())
        state.update(self.state_dir, last_heartbeat_at=_utc(now) if now > 1e9 else str(now), last_heartbeat_ok=ok)

    def _claim(self, now):
        try:
            job = self.hub.claim()
        except HubError as e:
            self.log("claim failed: %s" % e)
            return
        if not job:
            return
        self.log("claimed job %s: %s" % (job.get("id"), job.get("title")))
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
        if self.run is not None:
            state.update(self.state_dir, run=self.run.state())

    def _renew(self, now):
        try:
            job = self.hub.renew(self.run.job_id)
        except LeaseLost:
            self.log("lease lost for job %s: stopping the run" % self.run.job_id)
            self.shutdown("lease lost")
            self.next_poll = now + self.poll
            return
        except HubError as e:
            self.log("renew failed: %s" % e)
            return
        if isinstance(job, dict):
            self.run.feed_answers(job.get("questions"))

    def _finish(self, now):
        kind, pr, note = self.run.outcome
        jid = self.run.job_id
        if kind == "dead":
            self.log("job %s: %s; not renewing, the hub returns it to ready" % (jid, note))
        else:
            result = "done" if kind == "done" else "failed"
            self.log("job %s %s%s" % (jid, result, " " + pr if pr else ""))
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
        state.update(self.state_dir, run=None)
