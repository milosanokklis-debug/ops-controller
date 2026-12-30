"""The hub lease of each slot (heartbeat, renew, drop) and the listener's state.json key (save, adopt)."""
import time

from opsctl import metrics, progress, state
from opsctl.hub import HubError, LeaseLost
from opsctl.listen import efficiency
from opsctl.listen.common import GONE, MAIN, PidHandle, _open_questions, priority, _utc


class LeaseMixin:
    """Methods of Listener (opsctl/listener.py); no __init__, no state of its own."""

    def _save(self, now):
        """On every change, and once a minute anyway: saved_at tells the watchdog the listener is alive."""
        full = not self._build_room() or self._claim_full()
        snap = {"slots": self.slots, "aux": self.aux, "check": self.check, "tries": self.tries, "lane": self.lane, "near": self.near,
                "paused": self.paused, "ci": self.ci, "closed_noted": self.closed_noted,
                "qsteven": self.qsteven, "usage_until": self.usage_until, "login_hold": self.login_hold,
                "login_flag": self.login_flag, "login_released": self.login_released,
                "scribe_q": self.scribe_q,
                "project_seen": self.project_seen, "manager_q": self.manager_q, "manager_runs": self.manager_runs,
                "pm_q": self.pm_q, "pm_watch": self.pm_watch, "pm_jobs": self.pm_jobs, "pm_runs": self.pm_runs,
                "pm_tries": self.pm_tries, "pm_down": self.pm_down, "pm_routes": self.pm_routes, "efficiency": self.efficiency, "fast_fixes": self.fast_fixes,
                "progress": self.progress, "audit": self.audit,
                "selftest_tried": self.selftest_tried,
                "build_full": full, "build_blocked": self._build_blocked(full),
                "resume_blocked": self._resume_blocked(now),
                "busy_repos": sorted(self._busy_repos()), "update_hold": self.update_hold,
                "project_capped": bool(self.cap and self.cap["blocked"])}
        key = repr(snap)
        if key != self._saved or now - self._saved_at >= 60:
            state.update(self.state_dir, listener=dict(snap, saved_at=now))
            self._saved, self._saved_at = key, now

    def _adopt(self, now):
        d = state.load(self.state_dir).get("listener") or {}
        self.tries = dict(d.get("tries") or {})
        self.usage_until = d.get("usage_until") if isinstance(d.get("usage_until"), (int, float)) else 0
        self.login_hold, self.login_flag, self.login_released = (d.get(k) for k in ("login_hold", "login_flag",
                                                                                    "login_released"))
        self.qsteven = {k: v for k, v in (d.get("qsteven") or {}).items() if isinstance(v, dict)}
        self.scribe_q = {k: v for k, v in (d.get("scribe_q") or {}).items() if isinstance(v, dict) and isinstance(v.get("job"), dict)}
        self.project_seen = {k: v for k, v in (d.get("project_seen") or {}).items() if isinstance(v, str)}
        self.manager_q = {k: v for k, v in (d.get("manager_q") or {}).items() if isinstance(v, dict) and isinstance(v.get("job"), dict)}
        self.manager_runs = {k: v for k, v in (d.get("manager_runs") or {}).items() if isinstance(v, list) and len(v) == 2}
        self.pm_q, self.pm_watch, self.pm_jobs, self.pm_runs, self.pm_tries, self.pm_down = (
            dict(d.get(k) or {}) for k in ("pm_q", "pm_watch", "pm_jobs", "pm_runs", "pm_tries", "pm_down"))
        self.fast_fixes = {k: v for k, v in (d.get("fast_fixes") or {}).items() if isinstance(v, dict) and isinstance(v.get("f"), dict)}
        self.pm_routes = d.get("pm_routes") or None  # a hub that refused may be updated now
        self.efficiency = efficiency.saved(d.get("efficiency"))
        self.selftest_tried = {k: v for k, v in (d.get("selftest_tried") or {}).items() if isinstance(v, str)}
        self.ci = {k: v for k, v in (d.get("ci") or {}).items() if isinstance(v, dict)}
        self.progress = {k: v for k, v in (d.get("progress") or {}).items()
                         if progress.cursor(v) is not None and isinstance(v.get("entries"), list)}
        self.closed_noted = [u for u in d.get("closed_noted") or [] if isinstance(u, str)][-200:]
        for k, a in (d.get("aux") or {}).items():
            if isinstance(a, dict) and isinstance(a.get("pid"), int) and self.pid_alive(a["pid"], a.get("session_id")):
                self.aux[k] = a
                self.aux_handles[k] = PidHandle(a["pid"], a.get("session_id"), self.pid_alive, a.get("log"))
            elif isinstance(a, dict):  # ended while the listener was down: its final row (v3.18)
                self._run_row(a.get("role"), a.get("job_id"), a.get("log"), a.get("started_at"), now, agent=a.get("agent"))
                if (a.get("role") == "pm" and self._limit_hit(a.get("log"), now)) \
                        or self._login_hit(a.get("job_id"), a.get("role"), a.get("log"), now):
                    self._try_back(a)
                elif a.get("role") == "pm":
                    self._pm_ended(a, None, False, now)
        self.check = d.get("check")
        self._audit_adopt(d.get("audit"))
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
                    self._chat_adopt(jid, s)
                else:
                    self.slots[jid] = s
                    self.log("job %s: its %s ended while the listener was down" % (jid, s["role"]))
                    self._run_row(s["role"], jid, s.get("log"), s.get("started_at"), now, agent=s.get("agent"),
                                  resumed=s.get("resumed", False))
                    self._ended(jid, s, -1, now)
                continue
            self.slots[jid] = s

    def _heartbeat(self, now):
        running = len([j for j in self.slots.values() if j.get("state") == "running"])
        disk = self.disk_free()
        m, self.cpu_prev = metrics.sample(self.cpu_prev, disk)
        # v3.122: the hub leaves a standing board's faults to its PM only while a listener says that one runs
        units = {"units": {"standing-board-pm": "active"}} if self.standing_board_pm and self.pm_routes else {}
        ok = self.hub.heartbeat(running, disk, m, **units)
        state.update(self.state_dir, last_heartbeat_at=_utc(now), last_heartbeat_ok=ok)

    def _drop(self, jid, why, now=None):
        h = self.handles.pop(jid, None)
        s = self.slots.get(jid) or {}
        if h is not None:
            alive = h.poll() is None
            if alive:
                h.kill()
            # its reap never comes: the run's final row goes now (v3.18)
            self._run_row(s.get("role"), jid, s.get("log"), s.get("started_at"), time.time() if now is None else now, alive,
                          s.get("agent"), s.get("resumed", False))
        self.slots.pop(jid, None)
        self.log("job %s: %s; slot dropped" % (jid, why))

    def _renew_all(self, now):
        for jid in sorted(self.slots, key=lambda j: priority(self.jobs.get(j))):
            try:  # a job in review has no lease (the PR is open); its slot stays for the watchdog
                job = self.jobs.get(jid) if (self.jobs.get(jid) or {}).get("state") == "review" else self.hub.renew(jid)
            except LeaseLost:
                job = self._fresh(jid)
                if isinstance(job, dict) and job.get("state") == "done" and self.slots[jid].get("role") == "builder":
                    self._queue_merge(jid, job, now)  # done since the last poll (the Builder or the webhook)
                self._qualifier_asked(jid, self.slots[jid], job, now)  # asked, and the beat came before it exited
                self._drop(jid, "lease lost", now)
                continue
            except HubError as e:
                if e.status in GONE:
                    self._drop(jid, "job gone (%s)" % e.status, now)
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
                self._drop(jid, "dead too long, completed failed", now)
            elif s:
                self.after_renew(jid, job if isinstance(job, dict) else self.jobs.get(jid), now)

    def after_renew(self, jid, job, now):
        """A waiting agent is resumed once every open question of its job is answered; a Builder in `resume` once a build
        slot is free: it exited rc 0 with its work unfinished or its merge waited for the update pass (see
        stages._auto_resume), its flag was cleared (stages._flag_cleared), or the job it was parked on ended
        (stages._unpark)."""
        s = self.slots.get(jid)
        if s and s.get("state") == "waiting" and isinstance(job, dict):
            self._helpmee_recheck(jid, s, job, now)
            s = self.slots.get(jid)
        if not s or s.get("state") not in ("waiting", "resume") or not isinstance(job, dict) or _open_questions(job):
            return
        if self._resume_held(jid, now):
            return
        seen = set(s.get("seen_q") or [])
        answered = [q for q in job.get("questions") or [] if q.get("answer") is not None and q.get("id") not in seen]
        if s["state"] == "resume":
            if s.get("flag_cleared") and self._cleared_held(jid, job, now):  # it may have changed while waiting for room
                s.update(state="dead", dead_at=now, flagged=True)
                return
            todo = self._unfinished(jid, job, now)
            if todo is None:
                return
            if s.pop("merge_held", None):
                resumed = self._auto_resume(jid, s, job, 0, now)
            else:
                resumed = todo and self._resume_unfinished(jid, s, job, now, s["auto_resumes"], answered=answered)
            if not resumed:
                s.update(state="dead", dead_at=now)
            return
        self._relaunch(jid, s, job, now, answered=answered)
