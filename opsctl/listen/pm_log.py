"""What the listener tells the hub's PM log (contract v3.121, docs/hub/pm.md "The log"): the steps of each event of a
project manager (queued, started, ended, dropped) and, per board, what runs, what waits and the runs of the day.

Steps are kept in pm_steps (saved, the newest KEEP) until the hub took them, so an error or a restart loses none; the
hub stores a step once. A state goes out only when it changed. Never sent: the text of an event, a log path, a session.
"""
from opsctl import agents
from opsctl.hub import HubError
from opsctl.listen.common import PM_RUNS, _utc
from opsctl.runs import run_key

KEEP = 200
STEPS = 20       # a report, the hub's limit
REPORTS = 3      # a tick
LINE = 300
RETRY = 120      # seconds after an error
NO_ROUTE = 3600  # after a hub before v3.121 refused
REFUSED = (403, 404, 413, 422)  # the same report fails again: it is dropped, so it holds nothing back
NOT_A_JOB = ("message", "proposal", "stuck", "review", "verify", "fast-fix")  # what these events are about


def fact(key, kind, line, about):
    """What the log says about an event: without its text, which may hold anything."""
    line = " ".join(line.split()).encode("utf-16-le", "surrogatepass")[:2 * LINE].decode("utf-16-le", "ignore")  # the hub counts UTF-16 units
    return {"event": key[:200], "kind": kind, "line": line,
            "job_id": None if kind in NOT_A_JOB else str(about)}


def fact_of(e):
    """The fact of an entry of pm_q; one queued before v3.121 does not tell its job."""
    return e.get("fact") or dict(fact(e["event"]["key"], e["event"]["kind"], e["event"]["line"], ""), job_id=None)


def run_fact(a):
    """The fact of a PM run from its aux record; one started before v3.121 kept only its key."""
    key = a["key"].partition(":")[2]
    return a.get("event") or {"event": key, "kind": key.split(":")[0], "line": key[:LINE], "job_id": None}


class PmLogMixin:
    """Methods of Listener (opsctl/listener.py); its state: pm_steps, pm_told (saved), pm_log_next (memory)."""

    def _pm_step(self, board, event, step, now, **more):
        more = {k: v for k, v in more.items() if v is not None}
        self.pm_steps = (self.pm_steps + [[board, dict(event, step=step, at=_utc(now), **more)]])[-KEEP:]

    def _pm_drop(self, key, outcome, now):
        """The event leaves pm_q. Without a run of it that is a step of the log; one queued before v3.121 has none."""
        e = self.pm_q.pop(key, None)
        if e and e.get("fact") and not e.get("ran") and not e.get("returned"):
            self._pm_step(agents.board_id(e["job"]), e["fact"], "dropped", now, outcome=outcome)

    def _pm_ended(self, a, row, killed, stopped, now):
        """row: the run's row for the hub, None without a log."""
        outcome = "stopped" if stopped else "failed" if killed else \
            {"done": "done", "error": "failed", "killed": "failed"}.get((row or {}).get("outcome"), "unknown")
        self._pm_step(a["board"], run_fact(a), "ended", now, outcome=outcome, started_at=_utc(a["started_at"]),
                      run_key=run_key(a.get("log")))

    def _pm_state(self, board, now):
        running = next((a for a in self.aux.values() if a.get("board") == board), None)
        waiting = [(k, e) for k, e in self.pm_q.items() if agents.board_id(e["job"]) == board and not self.tries.get(k)]
        key, oldest = min(waiting, key=lambda w: w[1].get("at") or 0, default=(None, None))
        day, runs = self.pm_runs.get(board) or (None, 0)
        return {"running": running and dict(run_fact(running), since=_utc(running["started_at"])),
                "waiting": oldest and {"count": len(waiting), "kind": oldest["event"]["kind"], "line": fact_of(oldest)["line"],
                                       "since": _utc(oldest["at"]) if oldest.get("at") else None},
                "runs": runs, "runs_day": day, "limit": PM_RUNS,
                "hold": self._pm_hold(key, oldest["job"], now) if oldest else None}

    def _pm_hold(self, key, job, now):
        """Why the oldest event of a board does not start, apart from its running PM and its daily limit."""
        if self.login_hold:
            return "login"
        if now < self.usage_until:
            return "usage"
        if job.get("project_id") and self._manager_blocked(now):
            return "blocked"
        return "retry" if now < self.recover_next.get(key, 0) else None

    def _pm_boards(self):
        """The boards known to have a PM; one that had runs keeps its last state."""
        managed = [p for p in self.project_plans if self.project_modes.get(p, (0, None))[1] == "managed"]
        standing = self.pm_jobs if self.standing_board_pm and self.pm_routes else ()
        return dict.fromkeys([*(a["board"] for a in self.aux.values() if a.get("board")),
                              *(agents.board_id(e["job"]) for e in self.pm_q.values()), *self.pm_runs, *managed, *standing])

    def _pm_report(self, now):
        """After _save, so a step that is sent is also saved, with its time: sent again it is the same step."""
        if now < self.pm_log_next:
            return
        states = {b: self._pm_state(b, now) for b in self._pm_boards()}
        changed = [b for b, s in states.items() if self.pm_told.get(b) != s]
        for board in list(dict.fromkeys([b for b, _ in self.pm_steps] + changed))[:REPORTS]:
            sent = [x for x in self.pm_steps if x[0] == board][:STEPS]
            state = dict(states[board], at=_utc(now)) if board in changed else None
            try:
                self.hub.report_pm(board, [s for _, s in sent], state)
            except HubError as e:
                no_route = e.status == 404 and "no such route" in str(e)
                if no_route or e.status not in REFUSED:
                    self.pm_log_next = now + (NO_ROUTE if no_route else e.quota_wait(now) if e.quota else RETRY)
                    return
                self.log("board %s: the hub refused %d steps of its PM log: %s" % (board, len(sent), e))
            except Exception as e:  # noqa: BLE001  # a report must never stop the poll
                self.pm_log_next = now + RETRY
                self.log("board %s: its PM log is not sent: %r" % (board, e))
                return
            self.pm_steps = [x for x in self.pm_steps if x not in sent]
            if state:
                self.pm_told[board] = states[board]
