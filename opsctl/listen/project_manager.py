"""project-manager runs: one per project fault, found on the projects the scribe's poll already fetched (no extra
hub read). Runs on the project's plan job (OPSCTL_ROLE=manager).

Faults (fault key, one line): `failed:<job>` a failed section the hub does not retry; `dead:<job>:<auto_retries>` (AUTO)
a dead section job, on the first poll that sees it; `stalled:<job>:<activity>` an active section job idle STALL_AFTER
(AUTO: AUTO_STALL_AFTER) and not waiting on the owner; `stuck:<project>:<day>` ready or blocked sections but none
active or failed, on two fetches STUCK_AFTER (AUTO: PROJECT_EVERY) apart; `review:<project>:<day>` the daily drift check
once something merged; `verify:<project>:<day>:<sig>` (AUTO) the hub holds the project at the done gate (v3.77) and nothing
is open, once a day and again when the done jobs (sig) change after fix jobs finish; `fast-fix:<id>:<what>:<day>`
(AI-managed) a fast fix that is stuck (fast_fix.py).
Limits: a fault runs once (saved tries), one run per project at a time (its plan job), RUNS_PER_DAY (AUTO:
AUTO_RUNS_PER_DAY) per project per UTC day (saved), none while the lane's project usage cap blocks projects. A trigger
waits in manager_q (saved). Past that cap a recovery run (any key but review: and verify:) has RECOVERY_RUNS_PER_DAY
more (manager_runs["recovery:<project>"]); with both used up a fault waits in manager_q for the next UTC day and the
plan job gets one HELPMEE per project per day, while a first try (_manager_first) goes the usual way.
"""
import hashlib

from opsctl import agents, limits
from opsctl.hub import HubError, seconds
from opsctl.listen.common import ENDED, MERGE_REFUSED, _active, _day
from opsctl.listen.project_scribe import JOB_KEYS, PROJECT_EVERY

STALL_AFTER = 6 * 3600
AUTO_STALL_AFTER = 2 * 3600
STUCK_AFTER = 1800
RUNS_PER_DAY = 6
AUTO_RUNS_PER_DAY = 12
RECOVERY_RUNS_PER_DAY = 6  # more runs a day for recovery (not review: or verify:) once the daily cap is hit
NOT_RECOVERY = ("manager:review:", "manager:verify:")
OWNER_FLAGS = {"question", "helpmee"}
FIRST = {"question": "an open question, for you to answer before BigBossSteven or the owner",
         "helpmee": "a HELPMEE flag to the owner", "devops": "a devops flag, before Devops", "stalled": "a stalled flag",
         "qa-fail": "QA Kevin failed its PR; his findings follow (the Builder is resumed with them after your run)"}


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
        if s.get("state") == "failed" and auto and j.get("state") == "dead" and "helpmee" not in flags:
            out.append(("dead:%s:%s" % (j["id"], j.get("auto_retries") or 0), "Section %s's job %s is dead (hub auto-retry "
                        "%s of 3 so far)." % (key, j["id"], j.get("auto_retries") or 0)))
        elif s.get("state") == "failed":
            out.append(("failed:%s" % j["id"], "Section %s failed (job %s, %s, try %s of 3)." % (
                key, j["id"], agents._one(j.get("state"), 20), s.get("tries"))))
        elif s.get("state") == "active" and seconds(j.get("last_activity_at")) is not None:
            waiting = j.get("open_questions") or flags & OWNER_FLAGS or (j.get("state") == "awaiting_approval" and not auto)
            idle = now - seconds(j["last_activity_at"])
            if not waiting and idle >= (AUTO_STALL_AFTER if auto else STALL_AFTER):
                out.append(("stalled:%s:%s" % (j["id"], j["last_activity_at"]), "Section %s's job %s (%s) has had no "
                            "activity for %d hours." % (key, j["id"], agents._one(j.get("state"), 20), idle // 3600)))
    pid = p["id"]
    states = {s.get("state") for s in secs}
    if states & {"ready", "blocked"} and not states & {"active", "failed"}:
        if now - stuck_since.setdefault(pid, now) >= (PROJECT_EVERY if auto else STUCK_AFTER):
            out.append(("stuck:%s:%s" % (pid, _day(now)), "Nothing runs in the project and sections are open: %s." % ", ".join(
                "%s %s" % (agents._one(s.get("key"), 40), s.get("state")) for s in secs if s.get("state") not in ("done", "skipped"))))
    else:
        stuck_since.pop(pid, None)
    if any(s.get("state") == "done" for s in secs) or any(j.get("state") == "done" and j.get("project_role") != "plan" for j in jobs.values()):
        out.append(("review:%s:%s" % (pid, _day(now)), "The daily check: compare the doc and the sections with what "
                    "merged; fix drift and missing or wrong sections."))
    rest = [j for j in jobs.values() if j.get("project_role") != "plan"]
    if auto and p.get("verify_requested_at") and secs and states <= {"done", "skipped"} \
            and all(j.get("state") in ENDED for j in rest):
        sig = hashlib.sha1(",".join(sorted(str(j.get("id")) for j in rest if j.get("state") == "done")).encode()).hexdigest()[:12]
        out.append(("verify:%s:%s:%s" % (pid, _day(now), sig), "Every section is finished and the hub holds the project at the done "
                    "gate: run the final verification."))
    return out + (p.get("fast_fix_faults") or [])


class ManagerMixin:
    """Methods of Listener (opsctl/listener.py); its state: manager_q, manager_runs (saved), stuck_since and
    project_plans (memory)."""

    def _plan_job(self, p):
        """The project's plan job, kept in project_plans; None when it has none."""
        plan = [j for j in p.get("jobs") or [] if j.get("project_role") == "plan"]
        if not plan:
            return None
        job = {"id": plan[-1]["id"], "lane": p.get("lane"), "repo": (p.get("repos") or [None])[0],
               "related_repos": (p.get("repos") or [])[1:], "project_id": p["id"], "project_role": "plan",
               "state": plan[-1].get("state")}
        self.project_plans[p["id"]] = (job, p.get("drive"))
        return job

    def _manager_check(self, p, now):
        job = self._plan_job(p)
        if not job:
            return
        auto = p.get("drive") == "auto"
        found = faults(p, now, self.stuck_since)
        if p.get("mode") == "managed":
            self._pm_faults(p, job, found, now)
            return
        for fault, line in found:
            key = "manager:%s" % fault
            if key not in self.tries and key not in self.manager_q:
                self.manager_q[key] = {"job": {k: job.get(k) for k in JOB_KEYS}, "trigger": "Fault %s: %s" % (fault, line),
                                       "auto": auto}

    def _manager_first(self, jid, job, kind, ref, text, now):
        """True while the project-manager has the first try at a question, flag or QA FAIL (`kind`, `ref`) of a job in
        an AUTO project: queued once as manager:<kind>:<ref> and held while that run lasts; once it ran (the key is in
        tries) or while manager runs are blocked (usage cap, d1_quota back-off), False, and the usual path runs. The
        manager is not started on a HELPMEE of its own limits. A board with a PM asks him instead (board_pm.py)."""
        held = self._pm_first(jid, job, kind, ref, text, now)
        if held is not None:
            return held
        if kind == "helpmee" and str(text).startswith(limits.PREFIX):
            return False
        pid = job.get("project_id")
        if job.get("drive") != "auto" or not pid or job.get("project_role") == "plan":
            return False
        key = "manager:%s:%s" % (kind, ref)
        if self._manager_held(key, now):
            return True
        if key in self.tries or self._manager_blocked(now):
            self.manager_q.pop(key, None)
            return False
        plan, drive = self.project_plans.get(pid) or (None, None)
        if drive != "auto":
            self.tries[key] = 0
            self.log("job %s: %s %s goes the usual way: %s" % (jid, kind, ref, "project %s is in PLAN drive" % pid
                                                                  if plan else "no plan job cached for project %s" % pid))
            return False
        line = "Job %s (%s, %s) of this project: %s. Its text:\n%s" % (
            jid, agents._one(job.get("title"), 200), agents._one(job.get("state"), 20), FIRST[kind],
            agents.data_block(kind, str(text or "")[:2000]))
        self.manager_q[key] = {"job": {k: plan.get(k) for k in JOB_KEYS}, "auto": True, "first": True,
                               "trigger": "Fault %s:%s: %s" % (kind, ref, line)}
        self.log("job %s: %s %s goes to the project-manager first" % (jid, kind, ref))
        return True

    def _manager_held(self, key, now):
        """True while the manager run for `key` runs, or waits in manager_q and may still start."""
        if any(a.get("key") == key for a in self.aux.values()):
            return True
        return key in self.manager_q and key not in self.tries and not self._manager_blocked(now)

    def _manager_blocked(self, now):
        quota_backoff = self.project_next > now + PROJECT_EVERY  # the project poll waits out a hub 503 d1_quota
        return quota_backoff or self._projects_capped(now)

    def _manager_start(self, now):
        if not self.manager_q or self._manager_blocked(now):
            return
        day = _day(now)
        for key, e in list(self.manager_q.items()):
            jid, pid = str(e["job"]["id"]), str(e["job"]["project_id"])
            if self._aux_running(jid, "manager"):
                continue
            if self.tries.get(key):  # it ran (a usage-limit stop gives the try back: 0 runs it again)
                del self.manager_q[key]
                continue
            count = pid
            ran = self.manager_runs.get(count)
            n = ran[1] if ran and ran[0] == day else 0
            if n >= (AUTO_RUNS_PER_DAY if e.get("auto") else RUNS_PER_DAY):
                count = "recovery:%s" % pid
                ran = self.manager_runs.get(count)
                r = ran[1] if ran and ran[0] == day else 0
                if key.startswith(NOT_RECOVERY) or (r >= RECOVERY_RUNS_PER_DAY and e.get("first")):
                    self.tries[key] = 0
                    del self.manager_q[key]
                    self.log("project %s: %s not run, %d manager runs today" % (pid, key, n + r))
                    continue
                if r >= RECOVERY_RUNS_PER_DAY:
                    self._manager_capped(pid, jid, day, now)
                    continue
                n = r
            if self._launch_aux(jid, "manager", e["job"], now, key, agents.prompt("manager", e["job"], extra=e["trigger"])):
                self.manager_runs[count] = [day, n + 1]

    def _manager_capped(self, pid, jid, day, now):
        """Both daily allowances are used: the project's recovery faults wait in manager_q for the next UTC day, and
        the owner hears it once per project per day (a HELPMEE on the plan job `jid`). While the listener's own sign-in
        HELPMEE is up there the hub would drop it: looked at again after MERGE_REFUSED, with one read, since a done plan
        job is not in the open list."""
        once = "manager-cap:%s:%s" % (pid, day)
        if self.tries.get(once) or now < self.recover_next.get(once, 0):
            return
        if self.login_flag and self.login_flag["job"] == jid:
            job = self._fresh(jid)
            if job is False or self._login_own(_active(job or {}, "helpmee")):
                self.recover_next[once] = now + MERGE_REFUSED
                return
        self.tries[once] = 1
        waiting = [k for k, e in self.manager_q.items() if str(e["job"]["project_id"]) == pid
                   and not k.startswith(NOT_RECOVERY) and not e.get("first") and not self.tries.get(k)]
        reason = "project-manager daily cap hit: %d recovery faults not run (%s)" % (len(waiting), ", ".join(waiting[:3]))
        self.log("project %s: %s" % (pid, reason))
        try:
            self.hub.set_flag(jid, "helpmee", reason)
        except HubError as e:
            self.log("project %s: cap helpmee not set: %s" % (pid, e))
