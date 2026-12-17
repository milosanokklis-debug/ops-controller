"""project-manager runs: one per project fault, found on the projects the scribe's poll already fetched (no extra
hub read). Runs on the project's plan job (OPSCTL_ROLE=manager).

Faults (fault key, one line): `failed:<job>` a failed section the hub does not retry; `stalled:<job>:<activity>` an
active section job idle STALL_AFTER and not waiting on the owner; `stuck:<project>:<day>` nothing runs while sections
are open, on two fetches STUCK_AFTER apart; `review:<project>:<day>` the daily drift check once something merged.
Limits: a fault runs once (saved tries), one run per project at a time (its plan job), RUNS_PER_DAY per project per
UTC day (saved), none while the lane's project usage cap blocks projects. A trigger waits in manager_q (saved).
"""
import time
from datetime import datetime

from opsctl import agents
from opsctl.listen.project_scribe import JOB_KEYS, PROJECT_EVERY

STALL_AFTER = 6 * 3600
STUCK_AFTER = 1800
RUNS_PER_DAY = 6
OWNER_FLAGS = {"question", "helpmee"}


def _day(now):
    return time.strftime("%Y-%m-%d", time.gmtime(now))


def _epoch(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def faults(p, now, stuck_since):
    """[(fault key, one line)] of an active project `p` (GET /projects/:id). stuck_since: project id -> when it was
    first seen with nothing running (updated here)."""
    if p.get("state") != "active":
        stuck_since.pop(p.get("id"), None)
        return []
    out = []
    auto = p.get("drive") == "auto"
    jobs = {j.get("id"): j for j in p.get("jobs") or []}
    secs = p.get("sections") or []
    for s in secs:
        sj = s.get("job") or {}
        j = dict(sj, **jobs.get(sj.get("id"), {}))
        if not j.get("id"):
            continue
        flags = set(j.get("flags") or [])
        key = agents._one(s.get("key"), 40)
        if s.get("state") == "failed" and (not auto or j.get("state") in ("failed", "cancelled") or "helpmee" in flags):
            out.append(("failed:%s" % j["id"], "Section %s failed (job %s, %s, try %s of 3)." % (
                key, j["id"], agents._one(j.get("state"), 20), s.get("tries"))))
        elif s.get("state") == "active" and j.get("last_activity_at"):
            waiting = j.get("open_questions") or flags & OWNER_FLAGS or (j.get("state") == "awaiting_approval" and not auto)
            idle = now - _epoch(j["last_activity_at"])
            if not waiting and idle >= STALL_AFTER:
                out.append(("stalled:%s:%s" % (j["id"], j["last_activity_at"]), "Section %s's job %s (%s) has had no "
                            "activity for %d hours." % (key, j["id"], agents._one(j.get("state"), 20), idle // 3600)))
    pid = p["id"]
    if any(s.get("state") not in ("done", "skipped") for s in secs) and not any(s.get("state") == "active" for s in secs):
        if now - stuck_since.setdefault(pid, now) >= STUCK_AFTER:
            out.append(("stuck:%s:%s" % (pid, _day(now)), "Nothing runs in the project and sections are open: %s." % ", ".join(
                "%s %s" % (agents._one(s.get("key"), 40), s.get("state")) for s in secs if s.get("state") not in ("done", "skipped"))))
    else:
        stuck_since.pop(pid, None)
    if any(s.get("state") == "done" for s in secs) or any(j.get("state") == "done" and j.get("project_role") != "plan" for j in jobs.values()):
        out.append(("review:%s:%s" % (pid, _day(now)), "The daily check: compare the doc and the sections with what "
                    "merged; fix drift and missing or wrong sections."))
    return out


class ManagerMixin:
    """Methods of Listener (opsctl/listener.py); its state: manager_q, manager_runs (saved), stuck_since."""

    def _manager_check(self, p, now):
        plan = [j for j in p.get("jobs") or [] if j.get("project_role") == "plan"]
        if not plan:
            return
        job = {"id": plan[-1]["id"], "lane": p.get("lane"), "repo": (p.get("repos") or [None])[0],
               "related_repos": (p.get("repos") or [])[1:], "project_id": p["id"], "project_role": "plan",
               "state": plan[-1].get("state")}
        for fault, line in faults(p, now, self.stuck_since):
            key = "manager:%s" % fault
            if key not in self.tries and key not in self.manager_q:
                self.manager_q[key] = {"job": {k: job.get(k) for k in JOB_KEYS}, "trigger": "Fault %s: %s" % (fault, line)}

    def _manager_start(self, now):
        quota_backoff = self.project_next > now + PROJECT_EVERY  # the project poll waits out a hub 503 d1_quota
        if not self.manager_q or quota_backoff or self._projects_capped(now):
            return
        day = _day(now)
        for key, e in list(self.manager_q.items()):
            jid, pid = str(e["job"]["id"]), str(e["job"]["project_id"])
            if self.tries.get(key):  # it ran (a usage-limit stop gives the try back: 0 runs it again)
                del self.manager_q[key]
                continue
            if self._aux_running(jid, "manager"):
                continue
            ran = self.manager_runs.get(pid)
            n = ran[1] if ran and ran[0] == day else 0
            if n >= RUNS_PER_DAY:
                self.tries[key] = 0  # dropped, never queued again; tomorrow's stuck or review fault sees what is left
                del self.manager_q[key]
                self.log("project %s: %s not run, %d manager runs today" % (pid, key, n))
                continue
            if self._launch_aux(jid, "manager", e["job"], now, key, agents.prompt("manager", e["job"], extra=e["trigger"])):
                self.manager_runs[pid] = [day, n + 1]
