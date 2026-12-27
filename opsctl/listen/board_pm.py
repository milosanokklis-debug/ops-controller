"""The project manager (PM, role `pm`) of an AI-managed project or a standing board: one run per event, before
BigBossSteven and Devops, one run per board at a time (_launch_aux). What each event needs: docs/hub/pm.md.

Events of the job loop (`_pm_first`: a question, a stalled or devops flag, used-up CI; in a project also a HELPMEE and
QA Kevin's findings) hold today's path while the run waits or lasts; what the PM leaves goes on that path. Events of a
board (`_pm_event`: a job that failed or died, an owner message, in a project every fault of project_manager.faults)
wait in pm_q (saved) until their run ended. A run counts in tries as `pm:<event>`.
Hub reads: the unread messages once per full job list, a board job that left the open list once. A classic project, a
hub before v3.109 and standing_board_pm false keep today's path.
"""
from opsctl import agents, limits, managed, rules
from opsctl.hub import HubError
from opsctl.listen.common import ENDED, MERGE_REFUSED, update_notice
from opsctl.listen.project_scribe import JOB_KEYS
from opsctl.pmcli import DEVOPS_PREFIX, RETRYABLE

PM_JOB_KEYS = JOB_KEYS + ("board_id",)
TEXT_MAX = 4000
PROJECT_ONLY = ("helpmee", "qa-fail")
FLAGGED = ("question", "stalled", "devops", "ci", "helpmee")  # gone from the queue once the job no longer shows them
WHAT = {"question": "an open question", "stalled": "a stalled flag", "devops": "a devops flag, before Devops",
        "ci": "red CI after the Builder's own tries", "helpmee": "a HELPMEE flag to the owner",
        "qa-fail": "QA Kevin failed its PR (the Builder is resumed with his findings after your run)"}


def _owners(helpmee):
    """The PM's own HELPMEE of a limit, or one about what only the owner decides."""
    return helpmee.startswith(limits.PREFIX) or rules.needs_owner(helpmee)


def _about(job, text):
    return "%s\n\n%s" % (job.get("title") or "", str(text or "")[:TEXT_MAX])


class BoardPmMixin:
    """Methods of Listener (opsctl/listener.py); its state: pm_q, pm_watch, pm_jobs (saved), pm_unread, pm_seen,
    pm_routes (memory)."""

    def _has_pm(self, job):
        """Whether the job's board has a PM, from what is known here: no hub read."""
        if job.get("project_id"):
            return self.project_modes.get(job["project_id"], (0, None))[1] == "managed"
        return bool(self.standing_board_pm and self.pm_routes and job.get("board_id"))

    def _pm_first(self, jid, job, kind, ref, text, now):
        """True while the PM has the first try at `kind` (WHAT) of a job, False when today's path goes on, None on a
        board without a PM. True also while the project's mode cannot be read: nothing starts before it is known."""
        pid = job.get("project_id")
        try:
            if pid and pid not in self.project_modes:
                managed.mode(self, job, now)
        except HubError as e:
            self.log("job %s: %s %s waits, the mode of project %s is not readable: %s" % (jid, kind, ref, pid, e))
            return True
        if not self._has_pm(job) or (not pid and kind in PROJECT_ONLY):
            return None
        text = str(text or "")
        if job.get("project_role") == "plan" or (kind == "helpmee" and _owners(text)) \
                or (kind == "devops" and text.startswith(DEVOPS_PREFIX)):
            return False
        key, event = "pm:%s:%s" % (kind, ref), "%s:%s" % (kind, ref)
        if kind == "devops":
            pr, used_up = self._ci_flag(jid, text)
            if pr and not used_up:
                return False
            if pr:
                kind, event = "ci", "ci:%s" % pr
        self.pm_seen.add(key)
        if self._pm_held(key, now):
            return True
        if self.tries.get(key) or (pid and self._manager_blocked(now)):
            return False
        self._pm_event(key, event, job, "Job %s (%s): %s." % (jid, agents._one(job.get("state"), 20), WHAT[kind]),
                       _about(job, text))
        return True

    def _pm_event(self, key, event, job, line, text):
        """Queue the event once, on the project's plan job or the standing board's own job."""
        if self.tries.get(key) or key in self.pm_q:
            return
        plan = (self.project_plans.get(job.get("project_id")) or (None,))[0]
        self.pm_q[key] = {"job": {k: (plan or job).get(k) for k in PM_JOB_KEYS},
                          "event": {"key": event, "kind": event.split(":")[0], "line": line, "text": text}}
        self.log("board %s: %s goes to the project manager" % (agents.board_id(job), event))

    def _pm_held(self, key, now):
        """True while the run for `key` lasts, or waits in pm_q and may still start."""
        if any(a.get("key") == key for a in self.aux.values()):
            return True
        e = self.pm_q.get(key)
        return bool(e) and not self.tries.get(key) and not (e["job"].get("project_id") and self._manager_blocked(now))

    def _pm_start(self, now):
        for key, e in list(self.pm_q.items()):
            if any(a.get("key") == key for a in self.aux.values()):
                continue
            kind, job = e["event"]["kind"], e["job"]
            if self.tries.get(key) or (kind in FLAGGED and key not in self.pm_seen):  # it ran, or the event is gone
                del self.pm_q[key]
                continue
            if now < self.recover_next.get(key, 0) or (job.get("project_id") and self._manager_blocked(now)):
                continue
            self._launch_aux(str(job["id"]), "pm", job, now, key, agents.prompt("pm", job, event=e["event"], env=self.env))
            if kind == "message" and self.tries.get(key) and not any(a.get("key") == key for a in self.aux.values()):
                del self.tries[key]  # nobody else takes the owner's message: tried again, still unread
                self.recover_next[key] = now + MERGE_REFUSED

    def _pm_faults(self, p, plan, found):
        """The faults() of an AI-managed project; its classic manager has nothing to do any more."""
        self.manager_q = {k: e for k, e in self.manager_q.items() if e["job"].get("project_id") != p["id"]}
        cancelled = {"failed:%s" % j.get("id") for j in p.get("jobs") or [] if j.get("state") == "cancelled"}
        for fault, line in found:
            if fault in cancelled:
                continue
            event = ":".join(fault.split(":")[:2]) if fault.startswith("dead:") else fault
            self._pm_event("pm:%s" % event, event, plan, line, "")

    def _pm_jobs(self, jobs, now):
        """A board job that left the open list and failed or died is an event; one that is open again may be one again."""
        listed = {str(j["id"]): j for j in jobs if isinstance(j, dict) and j.get("flow") == "v3" and not update_notice(j)}
        opened = {jid: j for jid, j in listed.items() if j.get("state") not in ENDED}
        for jid, j in opened.items():
            for state in RETRYABLE:
                self.tries.pop("pm:%s:%s" % (state, jid), None)
                self.pm_q.pop("pm:%s:%s" % (state, jid), None)
            if self._has_pm(j) and j.get("project_role") != "section":  # faults() has the sections
                self.pm_watch[jid] = agents.board_id(j)
                if not j.get("project_id") and (self.pm_jobs.get(j["board_id"]) or {}).get("id") not in opened:
                    self.pm_jobs[j["board_id"]] = {k: j.get(k) for k in PM_JOB_KEYS}
        for jid in [k for k in self.pm_watch if k not in opened]:
            job = listed.get(jid) or self._fresh(jid)
            if job is False:
                continue
            del self.pm_watch[jid]
            if job and job.get("state") in RETRYABLE and self._has_pm(job):
                event = "%s:%s" % (job["state"], jid)
                self._pm_event("pm:%s" % event, event, job, "Job %s of this board is %s." % (jid, job["state"]),
                               _about(job, job.get("note")))

    def _pm_read_messages(self):
        """The lane's unread owner messages, read once per full job list."""
        modes = {mode for _, mode in self.project_modes.values()}
        if self.pm_routes is False or not (self.standing_board_pm or "managed" in modes):
            return
        try:
            self.pm_unread = self.hub.board_messages()
            self.pm_routes = True
        except HubError as e:
            if e.status == 404:
                self.pm_routes = False
            self.log("GET /boards/messages: %s%s" % (e, "; standing boards run without a project manager"
                                                     if e.status == 404 else ""))

    def _pm_messages(self):
        """Each unread message is an event of its board, and read once its run started."""
        for m in list(self.pm_unread):
            board, event = m["board_id"], "message:%d" % m["seq"]
            key = "pm:%s" % event
            if self.tries.get(key):
                try:
                    self.hub.read_board_message(m["seq"])
                    self.pm_unread.remove(m)
                except HubError as e:
                    self.log("message %d not marked read: %s" % (m["seq"], e))
                continue
            job = (self.project_plans.get(board) or (self.pm_jobs.get(board),))[0]
            if job and self._has_pm(job):
                self._pm_event(key, event, job, "The owner wrote to board %s." % board, m["text"])
            elif event not in self.pm_waits:
                self.pm_waits.add(event)
                self.log("message %d waits: board %s has no project manager or no job here yet" % (m["seq"], board))
