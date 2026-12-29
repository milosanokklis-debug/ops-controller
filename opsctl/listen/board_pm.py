"""The project manager (PM, role `pm`) of an AI-managed project or a standing board: one run per event, before
BigBossSteven and Devops, one run per board at a time (_launch_aux). What each event needs: docs/hub/pm.md.

Events of the job loop (`_pm_first`: a question, a stalled or devops flag, used-up CI, a HELPMEE; in a project also
QA Kevin's findings) hold today's path while the run waits or lasts; what the PM leaves goes on that path. Events of a
board (`_pm_event`: a job that failed or died, an owner message, in a project every fault of project_manager.faults)
wait in pm_q (saved) until their run ended. A run counts in tries as `pm:<event>`.
Limits: PM_RUNS a board and UTC day (pm_runs, saved); at the cap the owner gets one HELPMEE that day, a project's events
and owner messages wait for the next day, the rest of a standing board takes today's path. RETURNS runs on one problem (a
job and kind; pm_tries, saved): the next return is one HELPMEE and no run, and the flag takes today's path.
A run that crashed, could not start or was stopped after AUX_MAX is a day's run but no try on its problem: what only the PM
takes stays queued, a question or flag takes today's path. BROKEN of them in a row on a board (pm_down, saved) are one
notice to the owner with why and what waits, then one attempt per DOWN_WAIT until a run ends well.
Every run gets what the board's PM remembers, one that an owner message started also the chat and the results of earlier
runs (hub v3.113); such a run starts before the board's other events. An owner message on a board with no job known here
reads that board once; with no job at all it gets NO_JOB_REPLY, once, and waits.
Hub reads: the unread messages once per full job list, a board job that left the open list once, the chat once per run. A classic project, a
hub before v3.109 and standing_board_pm false keep today's path.
"""
import os

from opsctl import agents, limits, managed, rules, runs
from opsctl.hub import HubError, seconds
from opsctl.listen.common import AUX_MAX, ENDED, MERGE_REFUSED, _active, _day, update_notice
from opsctl.listen.fast_fix import FLAG
from opsctl.listen.owner_items import ITEM, RETURNS, problem
from opsctl.listen.project_scribe import JOB_KEYS
from opsctl.pmcli import PREFIX, RETRYABLE

PM_JOB_KEYS = JOB_KEYS + ("board_id",)
PM_RUNS = 20
BROKEN, SOON, DOWN_WAIT = 2, 300, 3600  # failed runs in a row before the owner hears of it; seconds to the next attempt
NEVER_A_RETURN = ("message", "review", "verify")  # each one is new work, not a problem that came back
TEXT_MAX = 4000
WAITING_MAX = 5  # events a notice names
NO_JOB_REPLY = ("Your message is kept. The project manager starts once this board has a job, and reads it then. "
                "(Automatic reply)")
PROJECT_ONLY = ("qa-fail",)
FLAGGED = ("question", "stalled", "devops", "ci", "helpmee", "owner")  # from _pm_first and _owner_items: gone from the queue once the job no longer shows them
WHAT = {"question": "an open question", "stalled": "a stalled flag", "devops": "a devops flag, before Devops",
        "ci": "red CI after the Builder's own tries", "helpmee": "a HELPMEE flag to the owner",
        "qa-fail": "QA Kevin failed its PR (the Builder is resumed with his findings after your run)"}


def _owners(helpmee):
    """The PM's own HELPMEE of a limit, or one about what only the owner decides."""
    return helpmee.startswith((limits.PREFIX, PREFIX)) or rules.needs_owner(helpmee)


def _owner_first(item):
    """Sorts pm_q: the owner's messages in the order they were written, then the rest as queued."""
    kind, _, ref = item[1]["event"]["key"].partition(":")
    return (0, int(ref)) if kind == "message" else (1, 0)


def _about(job, text):
    return "%s\n\n%s" % (job.get("title") or "", str(text or "")[:TEXT_MAX])


class BoardPmMixin:
    """Methods of Listener (opsctl/listener.py); its state: pm_q, pm_watch, pm_jobs, pm_runs, pm_tries,
    pm_down, pm_routes (saved), pm_unread, pm_waits, pm_seen (memory)."""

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
                or (kind == "devops" and text.startswith((PREFIX, FLAG))):
            return False
        key, event = "pm:%s:%s" % (kind, ref), "%s:%s" % (kind, ref)
        if kind == "question":  # it moves with its job (`opsctl pm move`), and the new board's PM has its own try
            key += ":" + agents.board_id(job)
        if kind == "devops":
            pr, used_up = self._ci_flag(jid, text)
            if pr and not used_up:
                return False
            if pr:
                kind, event = "ci", "ci:%s" % pr
        self.pm_seen.add(key)
        if self._pm_held(key, now):
            return True
        if self.tries.get(key) or (pid and self._manager_blocked(now)) or (not pid and self._pm_capped(job, now, event)):
            return False
        self._pm_event(key, event, job, jid, "Job %s (%s): %s." % (jid, agents._one(job.get("state"), 20), WHAT[kind]),
                       _about(job, text))
        return True

    def _pm_event(self, key, event, job, about, line, text):
        """Queue the event once, with the problem of the job (or project) `about` it, on the project's plan job or the
        standing board's own job."""
        if self.tries.get(key) or key in self.pm_q:
            return
        plan = (self.project_plans.get(job.get("project_id")) or (None,))[0]
        kind = event.split(":")[0]
        problem = event if kind in ("question", "ci") else "%s:%s" % ("failed" if kind == "dead" else kind, about)
        self.pm_q[key] = {"job": {k: (plan or job).get(k) for k in PM_JOB_KEYS},
                          "event": {"key": event, "kind": kind, "line": line, "text": text}, "problem": problem,
                          "flagged": kind in FLAGGED and key in self.pm_seen}
        self.log("board %s: %s goes to the project manager" % (agents.board_id(job), event))

    def _pm_held(self, key, now):
        """True while the run for `key` lasts, or waits in pm_q and may still start."""
        if any(a.get("key") == key for a in self.aux.values()):
            return True
        e = self.pm_q.get(key)
        return bool(e) and not self.tries.get(key) and not (e["job"].get("project_id") and self._manager_blocked(now))

    def _pm_start(self, now):
        owed = set()  # boards with an owner message that has not run
        for key, e in sorted(self.pm_q.items(), key=_owner_first):
            if key not in self.pm_q or any(a.get("key") == key for a in self.aux.values()):  # not in it: it shared a run
                continue
            kind, job = e["event"]["kind"], e["job"]
            if not e.get("returned") and (self.tries.get(key) or (e["flagged"] and key not in self.pm_seen)):  # it ran, or is gone
                del self.pm_q[key]
                continue
            if kind == "message":
                if agents.board_id(job) in owed:
                    continue
                owed.add(agents.board_id(job))
            if now < self.recover_next.get(key, 0) or (job.get("project_id") and self._manager_blocked(now)):
                continue
            if self._pm_is_down(job, now):
                if not self._only_pm(key, e):
                    self.tries[key] = 1
                continue
            if e.get("returned") or (kind not in NEVER_A_RETURN and self.pm_tries.get(e["problem"], 0) >= RETURNS):
                e["returned"] = self.tries[key] = 1  # today's path goes on; the entry stays until the owner has the HELPMEE
                if kind == "helpmee" or self._pm_helpmee(job, now, key, "came back after %d runs of the project manager: %s %s"
                                                         % (RETURNS, e["event"]["line"], " ".join(e["event"]["text"].split())[:500])):
                    del self.pm_q[key]
                continue
            if self._pm_capped(job, now):
                if not job.get("project_id") and kind != "message" and not key.startswith(ITEM):
                    del self.pm_q[key]
                continue
            board = agents.board_id(job)
            if self._aux_held(board, now):
                continue
            also = self._items_with(key, board)
            k, event = "%s:pm" % job["id"], dict(e["event"], chat=self._pm_chat(board))
            for other in [self.pm_q[o]["event"] for o in also]:
                event["text"] += "\n\n---\nAlso for this run: event %s. %s\n%s" % (other["key"], other["line"], other["text"])
            if self._launch_aux(str(job["id"]), "pm", job, now, key, agents.prompt("pm", job, event=event, env=self.env),
                                problem=e["problem"]):
                self.aux[k]["also"] = also
                self._pm_count(self.aux[k], 1)
                for o in also:
                    del self.pm_q[o]
            else:
                self._pm_broke(board, key, "it cannot start: %s" % self.launch_error, now)

    @staticmethod
    def _only_pm(key, e):
        """Nobody else takes this event: it waits for the PM."""
        return key.startswith(ITEM) or not e["flagged"] and e["event"]["kind"] != "qa-fail"

    def _pm_ended(self, a, rc, killed, now):
        """A PM run is over. rc None: its process ended out of sight (a listener restart), so its log has to say how."""
        results = runs.results(a["log"]) if a.get("log") and os.path.exists(a["log"]) else None
        cut = results is not None and (not results or results[-1].get("is_error"))
        if not (killed or rc or rc is None and cut):
            self.pm_down.pop(a["board"], None)
            return
        self._pm_count(a, -1, day=False)
        self._pm_broke(a["board"], a["key"], "it ran for %d minutes without an end and was stopped" % (AUX_MAX // 60) if killed
                       else "it crashed" + (" (exit %s)" % rc if rc else ""), now)

    def _pm_broke(self, board, key, why, now):
        n = (self.pm_down.get(board) or {}).get("n", 0) + 1
        self.pm_down[board] = {**(self.pm_down.get(board) or {}), "n": n, "why": why[:200],
                               "until": now + (SOON if n < BROKEN else DOWN_WAIT)}
        self.log("board %s: its project manager failed %d times in a row: %s" % (board, n, why))
        e = self.pm_q.get(key)
        if e and self._only_pm(key, e):
            self.tries.pop(key, None)
            self.pm_q[key] = self.pm_q.pop(key)  # last in the queue: one event that breaks the run does not block the others

    def _pm_is_down(self, job, now):
        """True while the board's next attempt is not due; the owner hears of it once, until a run ends well."""
        board = agents.board_id(job)
        down, once = self.pm_down.get(board), "pm-down:" + board
        if not down or now >= down["until"]:
            return False
        if down["n"] >= BROKEN and not down.get("told") and now >= self.recover_next.get(once, 0):
            down["told"] = self._pm_helpmee(job, now, once, "cannot run: %s. It is tried again every hour. Board %s waits with: %s"
                                            % (down["why"], board, self._pm_waiting(job)))
        return True

    def _pm_chat(self, board):
        """The board's chat and memory, None when they cannot be read: the run starts without them."""
        try:
            return self.hub.board_chat(board)
        except HubError as e:
            self.log("board %s: chat not read, its project manager starts without memory: %s" % (board, e))
            return None

    def _pm_count(self, a, n, day=True):
        """Count the PM run `a` (its aux record) on its board's day and its problem; n -1: it was stopped, not run.
        day False: only on the problem."""
        if day:
            today, board = _day(a["started_at"]), a["board"]
            ran = self.pm_runs.get(board)
            self.pm_runs[board] = [today, max(0, (ran[1] if ran and ran[0] == today else 0) + n)]
        for p in [a["problem"]] + [problem(o[len(ITEM):]) for o in a.get("also") or []]:
            self.pm_tries[p] = self.pm_tries.get(p, 0) + n

    def _pm_waiting(self, job, *more):
        """What waits for the board's PM, in words, as much as one HELPMEE holds. more: event keys that are not queued."""
        board = agents.board_id(job)
        found = {e["event"]["key"]: e["event"]["text"].partition("\n\n")[2] or e["event"]["text"] for k, e in self.pm_q.items()
                 if agents.board_id(e["job"]) == board and not self.tries.get(k)}
        said = ["%s%s" % (k, t and " (%s)" % " ".join(t.split())[:80]) for k, t in {**dict.fromkeys(more, ""), **found}.items()]
        rest = len(said) - WAITING_MAX
        return "; ".join(said[:WAITING_MAX]) + ("; and %d more" % rest if rest > 0 else "")

    def _pm_capped(self, job, now, *more):
        """True once the board had its PM_RUNS today; the owner hears it once a day, unless he knows that the PM cannot run."""
        board, day = agents.board_id(job), _day(now)
        ran = self.pm_runs.get(board)
        if not ran or ran[0] != day or ran[1] < PM_RUNS:
            return False
        once = "pm-cap:%s:%s" % (board, day)
        if not self.tries.get(once) and not (self.pm_down.get(board) or {}).get("told") and now >= self.recover_next.get(once, 0) and self._pm_helpmee(
                job, now, once, "had its %d runs of today. Board %s waits with: %s" % (PM_RUNS, board, self._pm_waiting(job, *more))):
            self.tries[once] = 1
        return True

    def _pm_helpmee(self, job, now, key, text):
        """True when the owner has this HELPMEE. The hub keeps an older one that is still open instead, and refuses one on
        a job that is done: tried again after MERGE_REFUSED."""
        reason = "%s project manager: %s" % (limits.PREFIX, text)
        try:
            shown = _active(self.hub.set_flag(str(job["id"]), "helpmee", reason) or {}, "helpmee")
        except HubError as e:
            self.log("job %s: HELPMEE not set: %s" % (job["id"], e))
            shown = None
        if shown and shown.get("reason") == reason:
            return True
        self.recover_next[key] = now + MERGE_REFUSED
        return False

    def _pm_faults(self, p, plan, found):
        """The faults() of an AI-managed project; its classic manager has nothing to do any more."""
        self.manager_q = {k: e for k, e in self.manager_q.items() if e["job"].get("project_id") != p["id"]}
        cancelled = {"failed:%s" % j.get("id") for j in p.get("jobs") or [] if j.get("state") == "cancelled"}
        for fault, line, *said in found:  # said: outside text, data for the PM
            if fault in cancelled:
                continue
            event = ":".join(fault.split(":")[:2]) if fault.startswith("dead:") else fault
            about = fault.split(":")[1:3 if fault.startswith("fast-fix:") else 2]  # each trouble of a fast fix is its own problem
            self._pm_event("pm:%s" % event, event, plan, ":".join(about), line, "".join(said))

    def _pm_jobs(self, jobs, now):
        """A board job that left the open list and failed or died is an event; one that is open again may be one again."""
        listed = {str(j["id"]): j for j in jobs if isinstance(j, dict) and j.get("flow") == "v3" and not update_notice(j)}
        opened = {jid: j for jid, j in listed.items() if j.get("state") not in ENDED}
        for jid, j in opened.items():
            for state in RETRYABLE:
                self.tries.pop("pm:%s:%s" % (state, jid), None)
                self.pm_q.pop("pm:%s:%s" % (state, jid), None)
            if self._has_pm(j) and j.get("project_role") != "section":  # faults() has the sections
                self.pm_watch[jid] = j.get("project_id")
                if not j.get("project_id") and (self.pm_jobs.get(j["board_id"]) or {}).get("id") not in opened:
                    self.pm_jobs[j["board_id"]] = {k: j.get(k) for k in PM_JOB_KEYS}
        for jid in [k for k, pid in self.pm_watch.items() if k not in opened and (not pid or pid in self.project_modes)]:
            job = listed.get(jid) or self._fresh(jid)
            if job is False:
                continue
            del self.pm_watch[jid]
            if job and job.get("state") in RETRYABLE and self._has_pm(job):
                event = "%s:%s" % (job["state"], jid)
                self._pm_event("pm:%s" % event, event, job, jid, "Job %s of this board is %s." % (jid, job["state"]),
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

    def _pm_find_job(self, board, now):
        """The job a message to a board with no job known here runs on: a project's plan job, whatever its state, or a
        standing board's newest job. None without one."""
        view = self.hub.board(board)
        if view["board"].get("kind") == "project":
            p = self.hub.get_project(board)
            self.project_modes[board] = (now, p.get("mode"))
            return self._plan_job(p)
        jobs = [j for js in view["jobs"].values() for j in js]
        if not jobs:
            return None
        newest = max(jobs, key=lambda j: seconds(j.get("state_since")) or 0)
        self.pm_jobs[board] = {k: dict(newest, board_id=board).get(k) for k in PM_JOB_KEYS}
        return self.pm_jobs[board]

    def _pm_no_job(self, m):
        """The one fixed reply to a message of a board that has no job."""
        once = "pm-nojob:%d" % m["seq"]
        if self.tries.get(once):
            return
        try:
            self.hub.reply_board(m["board_id"], m["seq"], NO_JOB_REPLY)
        except HubError as e:
            if e.status != 404:  # a hub without the chat takes no reply
                raise
        self.tries[once] = 1

    def _pm_messages(self, now):
        """Each unread message is an event of its board, and read once its run started. One that has to wait holds back the
        later ones of its board."""
        late = set()
        for m in list(self.pm_unread):
            board, event = m["board_id"], "message:%d" % m["seq"]
            key = "pm:%s" % event
            if self.tries.get(key):
                try:
                    self.hub.read_board_message(m["seq"])
                    self.pm_unread.remove(m)
                    self.tries.pop("pm-nojob:%d" % m["seq"], None)
                except HubError as e:
                    self.log("message %d not marked read: %s" % (m["seq"], e))
                continue
            job = (self.project_plans.get(board) or (self.pm_jobs.get(board),))[0]
            if not job and event not in self.pm_waits and now >= self.recover_next.get(key, 0):
                try:
                    job = self._pm_find_job(board, now)
                    if not job and (self.standing_board_pm or board in self.project_modes):  # else it has no PM at all
                        self._pm_no_job(m)
                except HubError as e:
                    self.log("message %d: board %s not read or answered: %s" % (m["seq"], board, e))
                    self.recover_next[key] = now + MERGE_REFUSED
            if now < self.recover_next.get(key, 0):
                late.add(board)
                continue
            if job and self._has_pm(job):
                if board not in late:
                    self._pm_event(key, event, job, board, "The owner wrote to board %s." % board, m["text"])
                continue
            late.add(board)
            if event not in self.pm_waits:
                self.pm_waits.add(event)
                self.log("message %d waits: board %s has no project manager or no job here yet" % (m["seq"], board))
