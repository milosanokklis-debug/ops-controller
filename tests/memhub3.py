"""In-memory hub for contract v3 (ops-hub docs/contract.md, "Contract v3: coding jobs").

World holds the data and the person routes; World.device(id, lane) gives a hub object with the same methods as
opsctl.hub.CliHub. The rules the listener depends on are enforced: lane 403, holder checks, 409 lease_lost and
bad_state, lease expiry (building back to approved, attempts + 1, dead at 3), question audiences and the flags
they set and clear, helpmee cleared only by a person, last_activity_at on device writes except flags.
"""
import copy
import itertools
import re
import time
from datetime import datetime

from opsctl import agents
from opsctl.hub import HubError, LeaseLost

LEASE = 600
KINDS = ("stalled", "question", "helpmee", "devops", "usage")


def _pm_report_ok(now, steps, state):
    """What the hub checks of a PM log report (ops-hub src/routes/pm-log.ts); it counts text in UTF-16 units."""
    def text(v, most, pattern=r"(?s).+"):
        return isinstance(v, str) and len(v.encode("utf-16-le", "surrogatepass")) // 2 <= most and bool(re.fullmatch(pattern, v))

    def seconds(v):
        return datetime.fromisoformat(v).timestamp() if text(v, 40, r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z") else float("inf")

    def past(v):
        return seconds(v) <= now + 600

    def count(v, least=0):
        return type(v) is int and v >= least

    def about(f):
        return text(f["kind"], 40, "[a-z][a-z-]*") and text(f["line"], 300)

    def event(f):
        return about(f) and text(f["event"], 200) and (f["job_id"] is None or text(f["job_id"], 200))

    def step_ok(s):
        s = {"job_id": None, **s}
        ends = {"queued": (), "started": (), "ended": ("done", "failed", "stopped", "unknown"),
                "dropped": ("gone", "returned", "capped", "not_started")}.get(s.get("step"))
        need = {"step", "event", "kind", "line", "at", "job_id"} | ({"outcome"} if ends else set())
        may = {"run_key"} | ({"started_at"} if s.get("step") == "ended" else set())
        return ends is not None and need <= set(s) <= need | may and event(s) and past(s["at"]) \
            and (not ends or s["outcome"] in ends) and text(s.get("run_key", "-"), 100, "[A-Za-z0-9._:-]+") \
            and seconds(s.get("started_at", s["at"])) <= seconds(s["at"])

    def state_ok(s):
        if set(s) != {"at", "running", "waiting", "runs", "runs_day", "limit", "hold"}:
            return False
        r, w = s["running"], s["waiting"]
        return past(s["at"]) and count(s["runs"]) and count(s["limit"]) and s["hold"] in (None, "login", "usage", "blocked", "retry") \
            and (s["runs_day"] is None or text(s["runs_day"], 10, r"\d{4}-\d\d-\d\d")) \
            and (r is None or set(r) == {"event", "kind", "line", "job_id", "since"} and event(r) and past(r["since"])) \
            and (w is None or set(w) == {"count", "kind", "line", "since"} and about(w) and count(w["count"], 1)
                 and (w["since"] is None or past(w["since"])))

    return len(steps) <= 20 and bool(steps or state) and all(map(step_ok, steps)) and (state is None or state_ok(state))


def _err(status, code, detail=None):
    if status == 409 and code == "lease_lost":
        raise LeaseLost(code, status, {"error": code})
    raise HubError("%s: %s" % (code, detail) if detail else code, status, {"error": code, **({"detail": detail} if detail else {})})


class World:
    def __init__(self, now=1795640000):
        self.now = now
        self.jobs = {}
        self.questions = []
        self.flags = []
        self.progress = []
        self.events = []
        self.usage = {}
        self.heartbeats = []
        self.commands = []         # v3.11 device commands
        self.updates = []          # UpdateResults of timer and manual runs
        self.command_routes = True  # False: an older hub, the command routes answer 404
        self.multi_repo = False    # True: a hub with related_repos on qualify and pr_urls on progress (else 422)
        self.multi_pr = True       # False: a hub before v3.98, one merged PR ends the job and prs/settle answers 404
        self.not_achieved = True   # False: a hub before v3.102, complete answers 422 to not_achieved
        self.reopens = {}          # v3.98: job id -> how often it was reopened (after 2: review with a devops flag)
        self.merged_sent = []      # the merged_prs of each complete
        self.pr_rows = {}          # v3.98: job id -> PRs in job_prs only
        self.settled = {}          # v3.98: (job id, PR url) -> "merged" or the reason it was dropped
        self.done_at = {}          # v3.98: job id -> when it was done (GET /prs?unfinished=1; missing: now)
        self.done_progress = True  # False: a hub before v3.14, progress on a done job is 409
        self.qualifier_answers = True  # False: a hub before v3.17, a device answering an owner question is 403
        self.complete_queued = False  # True: complete waits in the outbox (returns None, applied on the next flush)
        self.queued = []
        self.seq = itertools.count(1)
        self.chat = []             # v3.25: job chat messages (seq, job_id, role, kind, body, actor, client_id)
        self.estimates = True      # False: a hub before v3.32, qualify answers 422 to the estimate key
        self.history = []          # GET /jobs/history rows (v3.32), newest first
        self.numbers = {}          # job id -> its GET /jobs/history?job=<id> row (v3.114)
        self.proposals = []        # efficiency proposals (v3.114), with their evidence
        self.efficiency = None     # 404 or 422: what a hub before v3.114 answers to its routes and parameters
        self.chat_routes = True    # False: a hub before v3.25, the chat routes answer 404
        self.projects = {}         # v3.27 projects (sections and changes inside)
        self.fast_fixes = {}       # v3.115 fast fix records, by id
        self.fast_fix_routes = True  # False: a hub before v3.115, no `fast_fixes` on a project and 404 on the routes
        self.section_start = True  # False: a hub before v3.39, POST /projects/:id/sections/start answers 404
        self.finish_route = True   # False: a hub before v3.77, POST /projects/:id/finish answers 404
        self.settings = {}         # GET /settings
        self.summary = None        # v3.31 GET /runs/summary?since= (None: a hub without it)
        self.summary_since = []
        self.hub_errors = set()    # calls that raise HubError 500, e.g. {"get_settings"}
        self.no_progress_since = False  # True: a hub before v3.33, progress_since is 422
        self.findings = []         # v3.42 findings (fix_job_id set by spawn_fix)
        self.target_notes = []
        self.kill_switch = False   # v3.42 GET /admin/auditors
        self.auditors_on = {"agent-audit": True, "hub-audit": True, "lane-sweep": True}
        self.selftests = []        # POST /admin/auditors/:key/selftest as (key, passed, details)
        self.usage_rows = {}       # GET /admin/usage rows by `by`
        self.stale_helpmee = False  # True: a v3.85 hub, a device clears a helpmee whose job state changed since it was set
        self.flag_state = {}       # flag id -> the job's state when it was set
        self.kit_faults = []       # v3.53 POST /kit-faults audit rows
        self.kit_fault_route = True  # False: a hub before v3.53, POST /kit-faults answers 404
        self.infra = True          # False: a hub before v3.60, no infra_estimate on qualify, no grafana usage
        self.fix_approval = True   # False: a hub before v3.61, the fix route answers 422 to `approval`
        self.fix_bodies = []       # the bodies POST /admin/findings/:id/fix received
        self.proposals = []        # v3.65 POST /queue/:id/project as (job id, body)
        self.propose_route = True  # False: a hub before v3.65, the route answers 404
        self.proofs = []           # v3.78 job proofs
        self.proof_routes = True   # False: a hub before v3.78, the proof routes answer 404
        self.checks = []           # v3.97 the Taskmaster's checks (with their plain token)
        self.check_fixes = []
        self.owner_todos = []
        self.after_merge = True    # False: a hub before v3.101, after_merge on qualify is 422, its route 404
        self.check_routes = True   # False: a hub before v3.97, the check and to-do routes answer 404
        self.board_routes = True   # False: a hub before v3.109, the board log and message routes answer 404
        self.board_entries = []    # v3.109 a board's log and the owner's messages
        self.board_chat = True     # False: a hub before v3.113, the chat, reply and memory routes answer 404
        self.board_memory = []     # v3.113 what the PMs remember
        self.pm_log_routes = True  # False: a hub before v3.121, the PM log route answers 404
        self.pm_steps = []         # v3.121 the steps of the PM log as (board, step), each stored once
        self.pm_states = {}        # board -> its PM's last reported state
        self.pm_refuses = None     # a HubError every POST of the PM log raises
        self.pm_reports = []       # every POST of the PM log as (time, board, body), refused ones too
        self.no_boards = set()     # boards the hub does not know
        self.plan_questions = True  # False: a hub before v3.117, a device answers no owner question of a PLAN job
        self.self_approve = True   # the lane's self-approve setting: a device approves AUTO jobs outside managed projects

    # ---- helpers
    def claim_proof(self, jid, kind, sha):
        """Seeds a v3.82 claim proof record (kind qa, review, answer or fix) at sha, as `opsctl job qa|review` stores it."""
        self.proofs.append({"id": self._id("pf"), "job_id": jid, "step": kind, "kind": kind, "repo": None, "sha": sha,
                            "command": "python3 -m unittest", "exit_code": 0, "link": None, "actor": "device:d1",
                            "excerpt": '[{"kind": "cmd", "command": "python3 -m unittest", "exit": 0}]',
                            "created_at": self.now})

    def _id(self, p):
        return "%s%d" % (p, next(self.seq))

    def event(self, actor, type, subject):
        self.events.append({"at": self.now, "actor": actor, "type": type, "subject_id": subject})

    def device(self, device_id, lane):
        return DeviceHub(self, device_id, lane)

    def view(self, j, since=None):
        """since (v3.33): only progress with seq > since; seq is the entry's place in the append-only log."""
        out = copy.deepcopy(j)
        out["questions"] = [copy.deepcopy(q) for q in self.questions if q["job_id"] == j["id"]]
        out["flags"] = [copy.deepcopy(f) for f in self.flags if f["job_id"] == j["id"]]
        if since is None:
            out["progress"] = [copy.deepcopy(p) for p in self.progress if p["job_id"] == j["id"]]
        else:
            out["progress"] = [dict(copy.deepcopy(p), seq=n) for n, p in enumerate(self.progress, 1)
                               if p["job_id"] == j["id"] and n > since]
            out["progress_cursor"] = len(self.progress)
        if self.chat_routes:
            mine = [m for m in self.chat if m["job_id"] == j["id"]]
            read = j.get("chat_read_seq") or 0
            out["chat"] = {"last_seq": max([m["seq"] for m in mine] or [0]), "read_seq": read,
                           "unread_owner": len([m for m in mine if m["role"] == "owner" and m["seq"] > read])}
        out.pop("chat_device", None)
        out.pop("chat_read_seq", None)
        return out

    def unread_owner(self, jid):
        """v3.25: a PLAN job's owner chat messages its Qualifier has not read."""
        j = self.jobs[jid]
        return j.get("drive") == "plan" and any(m["job_id"] == jid and m["role"] == "owner"
                                                 and m["seq"] > (j.get("chat_read_seq") or 0) for m in self.chat)

    def post_chat(self, jid, text, actor="person:owner"):
        """POST /v1/jobs/:id/chat: needs_answers answers every open owner question, awaiting_approval rejects."""
        j = self.jobs[jid]
        if j.get("drive") != "plan" or j["state"] not in ("draft", "qualifying", "needs_answers", "awaiting_approval"):
            _err(409, "bad_state")
        m = {"seq": len(self.chat) + 1, "job_id": jid, "role": "owner", "kind": "text", "body": {"text": text},
             "actor": actor, "created_at": self.now, "client_id": None}
        self.chat.append(m)
        if j["state"] == "needs_answers":
            for q in self.open_questions(jid, "owner"):
                self._answer(q["id"], text, actor)
            j.update(state="qualifying", holder=None, lease_expires_at=None)
        elif j["state"] == "awaiting_approval":
            j.update(state="qualifying", holder=None, lease_expires_at=None, decision_note=text)
        return copy.deepcopy(m)

    def board_entry(self, bid, kind, text, actor, job_id=None, reply_to=None, proposal=None):
        e = {"seq": len(self.board_entries) + 1, "board_id": bid, "kind": kind, "job_id": job_id, "text": text,
             "actor": actor, "created_at": self.now, "read_at": None, "reply_to": reply_to, "proposal": proposal}
        self.board_entries.append(e)
        return copy.deepcopy(e)

    def owner_message(self, bid, text):
        """POST /v1/boards/:id/messages."""
        return self.board_entry(bid, "message", text, "person:owner")["seq"]

    def board_log(self, bid):
        return [e["text"] for e in self.board_entries if e["board_id"] == bid and e["kind"] == "log" and not e["reply_to"]]

    def replies(self, bid):
        """[(the message, the PM's reply)] on the board."""
        return [(e["reply_to"], e["text"]) for e in self.board_entries if e["board_id"] == bid and e["reply_to"]]

    def active_flag(self, jid, kind):
        for f in self.flags:
            if f["job_id"] == jid and f["kind"] == kind and f["cleared_at"] is None:
                return f
        return None

    def _set_flag(self, jid, kind, reason, actor):
        if kind not in KINDS:
            _err(422, "bad_kind")
        if not self.active_flag(jid, kind):
            fid = self._id("f")
            self.flags.append({"id": fid, "job_id": jid, "kind": kind, "reason": reason, "set_by": actor,
                               "set_at": self.now, "cleared_at": None, "cleared_by": None})
            self.flag_state[fid] = self.jobs[jid]["state"]
            self.event(actor, "flag.set", jid)

    def _clear_flag(self, jid, kind, actor):
        f = self.active_flag(jid, kind)
        if f:
            f["cleared_at"], f["cleared_by"] = self.now, actor
            self.event(actor, "flag.cleared", jid)

    def open_questions(self, jid, audience=None):
        return [q for q in self.questions if q["job_id"] == jid and q["answer"] is None
                and (audience is None or q["audience"] == audience)]

    def create_project(self, lane, title, repos, doc="", doc_version=0, state="planning", sections=()):
        pid = self._id("p")
        self.projects[pid] = {"id": pid, "lane": lane, "title": title, "repos": list(repos), "doc": doc,
                              "doc_version": doc_version, "state": state, "drive": "plan",
                              "sections": [dict(s, job_id=s.get("job_id")) for s in sections], "changes": []}
        return pid

    def project_view(self, p):
        """GET /projects/:id: section state derived from its job (contract v3.27), jobs and changes."""
        out = copy.deepcopy(p)
        done = set()
        for s in out["sections"]:
            j = self.jobs.get(s.get("job_id") or "")
            if j:
                st = j["state"]
                s["state"] = "done" if st == "done" else "failed" if st in ("failed", "dead", "cancelled") else "active"
                s["job"] = {"id": j["id"], "state": st}
            else:
                s["state"] = "ready" if all(d in done for d in s.get("depends_on") or []) else "blocked"
                s["job"] = None
            if s["state"] == "done":
                done.add(s["key"])
            s.pop("job_id", None)
        out["jobs"] = [{"id": j["id"], "state": j["state"], "project_role": j.get("project_role"),
                        "last_activity_at": j.get("last_activity_at"), "open_questions": len(self.open_questions(j["id"])),
                        "flags": [f["kind"] for f in self.flags if f["job_id"] == j["id"] and f["cleared_at"] is None]}
                       for j in self.jobs.values() if j.get("project_id") == p["id"]]
        if self.fast_fix_routes:
            out["fast_fixes"] = [copy.deepcopy(f) for f in self.fast_fixes.values() if f["project_id"] == p["id"]]
        return out

    # ---- person routes
    def create_job(self, lane, repo, title, prompt, flow="v3", path="", **extra):
        jid = self._id("j")
        j = {"id": jid, "lane": lane, "repo": repo, "path": path, "title": title, "prompt": prompt,
             "flow": flow, "state": "draft" if flow == "v3" else "ready", "lease_expires_at": None, "holder": None,
             "attempts": 0, "pr_url": None, "pr_urls": [], "note": None, "handoff": None, "brief": None, "agent": None,
             "tier": None, "mode": None, "reasoning": None, "decision_note": None, "session_ref": None, "branch": None,
             "last_activity_at": None}
        j.update(extra)
        self.jobs[jid] = j
        self.event("person", "job.created", jid)
        return jid

    def create_commands(self, device_ids, kind="update"):
        """POST /v1/commands: one per device, idempotent while that device has one pending or running."""
        out = []
        for d in device_ids:
            c = next((c for c in self.commands if c["device_id"] == d and c["state"] != "done"), None)
            if c is None:
                c = {"id": self._id("c"), "kind": kind, "device_id": d, "state": "pending", "created_at": self.now,
                     "created_by": "person:owner", "started_at": None, "finished_at": None, "result": None}
                self.commands.append(c)
                self.event("person", "command.created", c["id"])
            out.append(copy.deepcopy(c))
        return out

    def submit(self, jid):
        j = self.jobs[jid]
        if j["state"] != "draft":
            _err(409, "bad_state")
        j["state"] = "qualifying"
        self.event("person", "job.submitted", jid)

    def approve(self, jid, note=None):
        """The owner's approve (v3.62: also qualifying or needs_answers with a stored handoff; ends the run)."""
        j = self.jobs[jid]
        if not (j["state"] == "awaiting_approval" or (j["state"] in ("qualifying", "needs_answers") and j.get("handoff"))):
            _err(409, "bad_state")
        if not j["repo"]:
            _err(409, "no_repo")
        for q in self.open_questions(jid, "owner"):
            self._answer(q["id"], "(closed: the owner approved the handoff)", "person:owner")
        j.update(state="approved", attempts=0, decision_note=note, holder=None, lease_expires_at=None)
        self.event("person", "job.approved", jid)

    def reject(self, jid, note):
        j = self.jobs[jid]
        if j["state"] != "awaiting_approval":
            _err(409, "bad_state")
        j.update(state="qualifying", holder=None, lease_expires_at=None, decision_note=note)
        self.event("person", "job.rejected", jid)

    def person_answer(self, qid, text):
        self._answer(qid, text, "person:owner")

    def person_clear_flag(self, jid, kind):
        self._clear_flag(jid, kind, "person:owner")

    def _answer(self, qid, text, actor):
        q = next(q for q in self.questions if q["id"] == qid)
        q.update(answer=text, answered_at=self.now, answered_by=actor)
        self.event(actor, "question.answered", qid)
        j = self.jobs[q["job_id"]]
        if q["audience"] == "owner" and j["state"] == "needs_answers" and not self.open_questions(j["id"], "owner"):
            j.update(state="qualifying", holder=None, lease_expires_at=None)
            self.event("hub", "job.qualifying", j["id"])
        if q["audience"] == "steven" and not self.open_questions(j["id"], "steven"):
            self._clear_flag(j["id"], "question", actor)
        if q["audience"] == "owner" and j["state"] in ("building", "review") and not self.open_questions(j["id"], "owner"):
            self._clear_flag(j["id"], "helpmee", actor)

    def prs(self, j):
        """Every PR the hub knows of the job; a job_prs row stays when a later pr_urls list is shorter."""
        return list(dict.fromkeys(u for u in [j.get("pr_url")] + list(j.get("pr_urls") or []) + self.pr_rows.get(j["id"], []) if u))

    def open_prs(self, j):
        return [u for u in self.prs(j) if (j["id"], u) not in self.settled]

    def after_merge_open(self, j, merged=()):
        """v3.101: the after-merge items without a passing proof; none when every PR was dropped and this write merges none."""
        prs = self.prs(j)
        if prs and not merged and all(self.settled.get((j["id"], u), "merged") != "merged" for u in prs):
            return []
        good = {p["step"] for p in self.proofs if p["job_id"] == j["id"] and p["kind"] not in ("test-red", "rerun")
                and (p.get("exit_code") == 0 or (p.get("exit_code") is None and p.get("link")
                                                 and p["kind"] in ("screenshot", "file", "commit")))}
        return [k for k in j.get("after_merge") or [] if k not in good]

    # ---- v3.97 the Taskmaster's checks
    def queue_check(self, jid, trigger="done"):
        """What loop:checks does for a finished job: one waiting check, unless one is open."""
        if any(c["job_id"] == jid and c["state"] != "settled" for c in self.checks):
            return None
        c = {"id": self._id("k"), "job_id": jid, "lane": self.jobs[jid]["lane"], "trigger": trigger, "state": "waiting",
             "round": 1 + sum(1 for c in self.checks if c["job_id"] == jid), "outcome": None, "items": None,
             "versions": None, "reason": None, "job_closed_at": None, "device_id": None, "tries": 0, "not_before": None,
             "queued_at": self.now, "claimed_at": None, "lease_expires_at": None, "settled_at": None, "token": None}
        self.checks.append(c)
        return c["id"]

    def todo_done(self, tid):
        """The owner ticks a to-do: a finished job gets a fresh check."""
        t = next(t for t in self.owner_todos if t["id"] == tid)
        t.update(state="done", closed_by="person:owner", closed_at=self.now)
        if self.jobs[t["job_id"]]["state"] == "done":
            self.queue_check(t["job_id"], "todo_ticked")

    # ---- the minute timer
    def webhook_merged(self, pr_url):
        """The PR webhook: a job of this PR that is not done or dead becomes done (claimed_by kept), from v3.98 only
        with its last unsettled PR."""
        for j in self.jobs.values():
            if pr_url not in (self.prs(j) if self.multi_pr else [j.get("pr_url")]):
                continue
            self.settled[j["id"], pr_url] = "merged"
            if j["state"] not in ("done", "dead") and not (self.multi_pr and self.open_prs(j)) and not self.after_merge_open(j, [pr_url]):
                j.update(state="done", lease_expires_at=None)
                self.event("github", "job.done", j["id"])

    def tick(self, now):
        self.now = now
        for j in self.jobs.values():
            if j["state"] != "review" and j["lease_expires_at"] is not None and j["lease_expires_at"] <= now:
                self._retry(j, "job.lease_expired")

    def _retry(self, j, event):
        j["holder"], j["lease_expires_at"] = None, None
        j["attempts"] += 1
        if j["attempts"] >= 3:
            j["state"] = "dead"
            for q in self.open_questions(j["id"]):
                q.update(answer="", answered_by="hub", answered_at=self.now)
        elif j["state"] == "building":
            j["state"] = "approved"
        elif j["state"] in ("claimed", "running"):
            j["state"] = "ready"
        self.event("hub", event, j["id"])


class DeviceHub:
    """One device: the CliHub method surface, lane-scoped like /d/v1."""

    def __init__(self, world, device_id, lane):
        self.w, self.id, self.lane = world, device_id, lane
        self.actor = "device:%s" % device_id
        self.calls = []

    def _job(self, jid):
        j = self.w.jobs.get(str(jid))
        if j is None:
            _err(404, "not_found")
        if j["lane"] != self.lane:
            _err(403, "wrong_lane")
        return j

    def _held(self, j):
        return j["holder"] == self.id and j["lease_expires_at"] is not None and j["lease_expires_at"] > self.w.now

    def _touch(self, j):
        j["last_activity_at"] = self.w.now

    def _log(self, *a):
        self.calls.append(a)

    def _review_held(self, j):
        return j["state"] == "review" and j["holder"] == self.id

    def flush(self):
        q, self.w.queued = self.w.queued, []
        for f in q:
            try:
                f()
            except HubError:
                pass
        return len(q)

    def heartbeat(self, running_jobs, disk_free_gb, metrics=None):
        self._log("heartbeat", running_jobs)
        self.w.heartbeats.append((self.id, self.w.now, running_jobs))
        return True

    def _since(self, progress_since):
        if progress_since is not None and self.w.no_progress_since:
            _err(422, "bad_body")

    def job(self, job_id, progress_since=None):
        self._log(*(("job", job_id) if progress_since is None else ("job", job_id, progress_since)))
        self._since(progress_since)
        j = self.w.jobs.get(job_id)
        return self.w.view(j, progress_since) if j and j["lane"] == self.lane else None

    def changes(self, since):
        """A hub before v3.43 (no GET /changes): the listener lists every poll."""
        return None

    def jobs(self, flag=None, state=None, open_only=False, progress_since=None):
        self._log(*(("jobs", flag, state) if progress_since is None else ("jobs", flag, state, open_only, progress_since)))
        self._since(progress_since)
        out = []
        for j in self.w.jobs.values():
            if j["lane"] != self.lane:
                continue
            if open_only and j["state"] in ("done", "failed", "cancelled", "dead"):
                continue
            if state and j["state"] != state:
                continue
            if flag and not self.w.active_flag(j["id"], flag):
                continue
            out.append(self.w.view(j, progress_since))
        return out

    def claim(self):
        return self.claim_stage(None)

    def claim_stage(self, stage, exclude_projects=False, agent=None, exclude_repos=()):
        self._log(*(("claim", stage, "exclude_projects") if exclude_projects else ("claim", stage)),
                  *(("agent", agent) if agent else ()), *(("exclude_repos", tuple(exclude_repos)) if exclude_repos else ()))
        u = self.w.usage.get(self.lane)
        if u == "near_limit":
            return None
        busy = {(j["repo"], j["path"]) for j in self.w.jobs.values() if j["state"] in ("building", "claimed", "running")}
        want = {"qualifying": "qualifying", "approved": "approved", "audit": "approved", None: "ready"}[stage]
        # v3.103: the lowest priority number, then the oldest; sorted() keeps the creation order of ties
        for j in sorted(self.w.jobs.values(), key=lambda j: j["priority"] if j.get("priority") in (0, 1, 2, 3) else 2):
            if j["lane"] != self.lane or j["state"] != want:
                continue
            if stage in ("approved", "audit") and bool(j.get("auditor")) != (stage == "audit"):
                continue
            if stage == "qualifying" and j["holder"]:
                continue
            if exclude_projects and j.get("project_role") in ("plan", "section"):
                continue
            if agent and j.get("agent") != agent:
                continue
            if stage == "approved" and {r.lower() for r in [j["repo"] or ""] + list(j.get("related_repos") or [])} \
                    & {r.lower() for r in exclude_repos}:
                continue
            if stage != "qualifying" and (j["repo"], j["path"]) in busy:
                continue
            j["holder"], j["lease_expires_at"] = self.id, self.w.now + LEASE
            j["chat_device"] = self.id if stage == "qualifying" else None
            j["state"] = {"approved": "building", "audit": "building", None: "claimed"}.get(stage, j["state"])
            self._touch(j)
            self.w.event(self.actor, "job.claimed", j["id"])
            return self.w.view(j)
        return None

    def renew(self, jid):
        self._log("renew", jid)
        j = self._job(jid)
        if self._review_held(j):  # review holds no lease: renew only checks the holder
            self._touch(j)
            return self.w.view(j)
        if not self._held(j):
            _err(409, "lease_lost")
        j["lease_expires_at"] = self.w.now + LEASE
        self._touch(j)
        return self.w.view(j)

    def ask(self, jid, text, audience=None):
        self._log("ask", jid, audience)
        j = self._job(jid)
        if not self._held(j) and j["state"] != "review":
            _err(409, "lease_lost")
        if j["state"] == "qualifying":
            if self.w.unread_owner(jid):
                _err(409, "bad_state")
            audience = audience or "owner"
            if audience != "owner":
                _err(422, "bad_audience")
            j.update(state="needs_answers", holder=None, lease_expires_at=None)
        elif j["state"] in ("building", "review"):
            audience = audience or "steven"
            self.w._set_flag(jid, "question" if audience == "steven" else "helpmee", text[:2000], self.actor)
            if j["state"] == "building":
                j["lease_expires_at"] = self.w.now + LEASE
        else:
            _err(409, "bad_state")
        q = {"id": self.w._id("q"), "job_id": jid, "text": text, "answer": None, "asked_at": self.w.now,
             "answered_at": None, "audience": audience, "answered_by": None}
        self.w.questions.append(q)
        self._touch(j)
        return True

    def answer(self, qid, text):
        self._log("answer", qid)
        q = next((q for q in self.w.questions if q["id"] == qid), None)
        if q is None:
            _err(404, "not_found")
        j = self._job(q["job_id"])
        audit = None
        if q["audience"] != "steven":
            # v3.17: a lane device answers a Qualifier question (job needs_answers); an answered one is the usual 422
            if not (self.w.qualifier_answers and (j["state"] == "needs_answers" or q["answer"] is not None)):
                _err(403, "forbidden")
            audit = "answered qualifier question %s as %s (BigBossSteven, v3.17)" % (qid, self.actor)
            if agents.is_plan(j):
                project = self.w.projects.get(j.get("project_id")) or {}
                asked = [x["id"] for x in agents.pm_questions(self.w.view(j))]
                if not (self.w.plan_questions and project.get("mode") == "managed" and qid in asked):
                    _err(403, "forbidden", "only the owner answers for a PLAN job")
                audit = "answered qualifier question %s as %s (project manager, v3.117)" % (qid, self.actor)
        if q["answer"] is not None:
            _err(422, "bad_body")
        if audit:
            self.w.progress.append({"id": self.w._id("p"), "job_id": j["id"], "at": self.w.now, "actor": self.actor,
                                    "text": audit, "issue_url": None, "pr_url": None, "step": None, "of": None,
                                    "pr_urls": None})
        self.w._answer(qid, text, self.actor)
        self._touch(j)
        return True

    def qualify(self, jid, handoff, brief, agent, tier, reasoning, related_repos=None, mode=None, estimate=None,
                repo=None, infra_estimate=None, after_merge=None):
        self._log("qualify", jid)
        self.w.qualify_after_merge = after_merge
        if after_merge is not None and not self.w.after_merge:
            _err(422, "bad_body", "unknown field(s): after_merge")
        if infra_estimate is not None and not self.w.infra:
            _err(422, "bad_body", "unknown field(s): infra_estimate")
        if estimate is not None and not self.w.estimates:
            _err(422, "bad_body", "unknown field(s): estimate")
        if related_repos is not None and not self.w.multi_repo:
            _err(422, "bad_body")
        j = self._job(jid)
        if j["state"] != "qualifying" or self.w.open_questions(jid, "owner") or self.w.unread_owner(jid):
            _err(409, "bad_state")
        if not self._held(j):
            _err(409, "lease_lost")
        if tier not in ("opus", "sonnet"):
            _err(422, "bad_tier")
        if mode not in (None, "light", "critical"):
            _err(422, "bad_body")
        if repo is not None and j["repo"] and j["repo"].lower() != repo.lower():
            _err(409, "bad_state")
        if repo is not None and not j["repo"]:
            j["repo"] = repo
        j.update(state="awaiting_approval", holder=None, lease_expires_at=None, handoff=handoff, brief=brief,
                 agent=agent, tier=tier, reasoning=reasoning, mode=mode or "light", estimate=estimate, after_merge=list(after_merge or []))
        if infra_estimate is not None:
            j["infra_estimate"] = dict(copy.deepcopy(infra_estimate), approval=None)
        if related_repos is not None:
            j["related_repos"] = list(related_repos)
        self._touch(j)
        self.w.event(self.actor, "job.qualified", jid)
        return self.w.view(j)

    def grafana_usage(self, exclude=None):
        """v3.60: the live work-lane jobs' Grafana numbers (the review's final when present, else the estimate's)."""
        self._log("grafana_usage", exclude)
        if not self.w.infra:
            _err(404, "not_found")
        out = {"active_series": 0, "logs_gb_month": 0, "traces_gb_month": 0, "jobs": 0}
        for j in self.w.jobs.values():
            e = j.get("infra_estimate")
            if j["lane"] != "work" or not e or j["id"] == exclude or j["state"] == "cancelled":
                continue
            n = (j.get("infra_review") or {}).get("final") or e
            for k in ("active_series", "logs_gb_month", "traces_gb_month"):
                out[k] += n["grafana_" + k]
            out["jobs"] += 1
        return out

    def put_infra_review(self, jid, review):
        """v3.60 PUT /jobs/:id/infra-review: an approval in the body (source task) is taken; else the old review's
        stays when no final number is higher."""
        self._log("put_infra_review", jid)
        if not self.w.infra:
            _err(404, "not_found")
        j = self._job(jid)
        if j["lane"] != "work" or j["state"] not in ("building", "review"):
            _err(409, "bad_state")
        old = j.get("infra_review") or {}
        r = copy.deepcopy(review)
        if r.get("approval"):
            r["approval"] = dict(r["approval"], by=self.actor, at=self.w.now)
        elif old.get("approval") and all(r["final"][k] <= old["final"][k] for k in r["final"]):
            r["approval"] = old["approval"]
        else:
            r["approval"] = None
        j["infra_review"] = r
        return self.w.view(j)

    PROOF_KINDS = ("test-red", "test-green", "lint", "typecheck", "ci", "commit", "screenshot", "command", "file",
                   "simplicity", "rerun", "qa", "review", "answer", "fix")
    CLAIM_KINDS = ("qa", "review", "answer", "fix")  # v3.82: a claim proof's items as the excerpt, up to 4000

    def add_proof(self, jid, proof):
        """v3.78 POST /jobs/:id/proofs: a lane device, the job building or review, at most 300; capped fields."""
        self._log("add_proof", jid, proof.get("step"), proof.get("kind"))
        if not self.w.proof_routes:
            _err(404, "not_found")
        j = self._job(jid)
        if j["state"] not in ("building", "review") + (("needs_answers",) if proof.get("kind") == "answer" else ()):
            _err(409, "bad_state")
        if proof.get("kind") not in self.PROOF_KINDS or set(proof) - {"step", "kind", "repo", "sha", "command",
                                                                       "exit_code", "excerpt", "link"}:
            _err(422, "bad_body")
        if len([p for p in self.w.proofs if p["job_id"] == jid]) >= 300:
            _err(409, "proof_cap")
        p = {k: proof.get(k) for k in ("step", "kind", "repo", "sha", "command", "exit_code", "excerpt", "link")}
        p.update(id=self.w._id("pf"), job_id=jid, actor=self.actor, created_at=self.w.now,
                 command=(p["command"] or None) and p["command"][:500], excerpt=(p["excerpt"] or None) and p["excerpt"][-(4000 if p["kind"] in self.CLAIM_KINDS else 2000):])
        self.w.proofs.append(p)
        self._touch(j)
        return copy.deepcopy(p)

    def proofs(self, jid):
        """v3.78 GET /jobs/:id/proofs, oldest first."""
        self._log("proofs", jid)
        if not self.w.proof_routes:
            _err(404, "not_found")
        self._job(jid)
        return [copy.deepcopy(p) for p in self.w.proofs if p["job_id"] == jid]

    def job_history(self, repo=None, limit=None):
        self._log("job_history", repo, limit)
        return [r for r in self.w.history if repo in (None, r["repo"])][:limit or 50]

    # ---- v3.114 numbers per job and efficiency proposals
    def _efficiency_routes(self):
        if self.w.efficiency:
            _err(self.w.efficiency, "bad_body" if self.w.efficiency == 422 else "not_found")

    def job_numbers(self, jid=None):
        self._log("job_numbers", jid)
        self._efficiency_routes()
        rows = self.w.history if jid is None else [self.w.numbers[jid]] if jid in self.w.numbers else []
        return copy.deepcopy(rows[:50])

    def propose_efficiency(self, body):
        self._log("propose_efficiency", body["cause"])
        self._efficiency_routes()
        if set(body) != {"cause", "board_id", "title", "job_id", "evidence", "excess_minutes", "excess_usd"} \
                or re.search(r"\s", body["cause"]) or body["board_id"] not in ("hub-fixes", "agent-improvement") \
                or len(body["title"]) > 200 or len(body["evidence"]) > 4000:
            _err(422, "bad_body")
        if self._job(body["job_id"])["lane"] != self.lane:
            _err(403, "wrong_lane")
        p = next((p for p in self.w.proposals if p["cause"] == body["cause"] and p["state"] == "open"), None)
        created = p is None
        if created:
            p = {**{k: body[k] for k in ("cause", "board_id", "title")}, "id": "e%d" % (len(self.w.proposals) + 1),
                 "state": "open", "created_at": self.w.now, "evidence": []}
            self.w.proposals.append(p)
        added = body["job_id"] not in [e["job_id"] for e in p["evidence"]]
        if added:
            p["evidence"].append({"job_id": body["job_id"], "at": self.w.now, "text": body["evidence"],
                                  **{k: body[k] for k in ("excess_minutes", "excess_usd")}})
        return {**{k: p[k] for k in ("id", "cause", "board_id", "state")}, "created": created, "added": added}

    def _hub_lane(self):
        self._efficiency_routes()
        if self.lane != "hub":
            _err(403, "forbidden")

    def efficiency_proposals(self):
        self._log("efficiency_proposals")
        self._hub_lane()
        return [dict(copy.deepcopy(p), saving={k: sum(e["excess_" + k] for e in p["evidence"]) for k in ("minutes", "usd")})
                for p in self.w.proposals if p["state"] == "open"]

    def decide_efficiency(self, proposal_id, body):
        self._log("decide_efficiency", proposal_id, body["decision"])
        self._hub_lane()
        p = next((p for p in self.w.proposals if p["id"] == proposal_id), None) or _err(404, "not_found")
        fix = body.get("fix_job_id")
        if set(body) - {"decision", "fix_job_id", "reason"} or (body["decision"] == "accept") != bool(fix) \
                or (fix and self._job(fix).get("board_id") != p["board_id"]):
            _err(422, "bad_body")
        if p["state"] != "open":
            _err(409, "bad_state")
        p.update(state="accepted" if fix else "dismissed", fix_job_id=fix, decision_note=body["reason"])
        return copy.deepcopy(p)

    # ---- v3.25 job chat
    def _chat_job(self, jid):
        if not self.w.chat_routes:
            _err(404, "not_found")
        return self._job(jid)

    def job_chat(self, jid, after=None):
        self._log("job_chat", jid, after)
        self._chat_job(jid)
        msgs = [copy.deepcopy(m) for m in self.w.chat if m["job_id"] == jid and (after is None or m["seq"] > after)]
        return msgs[-200:] if after is None else msgs[:200]

    def append_job_chat(self, jid, messages):
        self._log("append_job_chat", jid, [m.get("id") for m in messages])
        j = self._chat_job(jid)
        if j.get("chat_device") != self.id:
            _err(403, "forbidden")
        if j.get("drive") != "plan":
            _err(409, "bad_state")
        for m in messages:
            if m.get("id") and any(x["job_id"] == jid and x["client_id"] == m["id"] for x in self.w.chat):
                continue
            self.w.chat.append({"seq": len(self.w.chat) + 1, "job_id": jid, "role": "qualifier", "kind": m["kind"],
                                "body": m["body"], "actor": self.actor, "created_at": self.w.now,
                                "client_id": m.get("id")})
        return self.w.view(j)["chat"]

    def read_job_chat(self, jid, seq):
        self._log("read_job_chat", jid, seq)
        j = self._chat_job(jid)
        if j.get("chat_device") != self.id:
            _err(403, "forbidden")
        last = max([m["seq"] for m in self.w.chat if m["job_id"] == jid] or [0])
        j["chat_read_seq"] = max(j.get("chat_read_seq") or 0, min(seq, last))
        return self.w.view(j)["chat"]

    def progress(self, jid, text, **kw):
        self._log("progress", jid, text)
        j = self._job(jid)
        done_ok = self.w.done_progress and j["state"] == "done" and j["holder"] == self.id
        if not (self._held(j) or self._review_held(j) or done_ok):
            _err(409, "lease_lost")
        bad = set(kw) - {"issue_url", "pr_url", "step", "of", "session_ref", "branch"} - (
            {"pr_urls"} if self.w.multi_repo else set())
        if bad or not text:
            _err(422, "bad_body")
        self.w.progress.append({"id": self.w._id("p"), "job_id": jid, "at": self.w.now, "actor": self.actor,
                                "text": text, "issue_url": kw.get("issue_url"), "pr_url": kw.get("pr_url"),
                                "step": kw.get("step"), "of": kw.get("of")})
        for k in ("pr_url", "pr_urls", "session_ref", "branch"):
            if kw.get(k):
                j[k] = kw[k]
        self._touch(j)
        return self.w.view(j)

    def raise_mode(self, jid, mode, reason):
        self._log("raise_mode", jid, mode)
        j = self._job(jid)
        if not self._held(j) or j["state"] != "building":
            _err(409, "bad_state")
        if mode != "critical" or not reason or j.get("mode") == "critical":
            _err(409 if mode == "light" or j.get("mode") == "critical" else 422, "bad_state")
        j["mode"] = "critical"
        self.w.progress.append({"id": self.w._id("p"), "job_id": jid, "at": self.w.now, "actor": self.actor,
                                "text": "mode raised to critical: %s" % reason, "issue_url": None, "pr_url": None,
                                "step": None, "of": None})
        self._touch(j)
        return self.w.view(j)

    def report(self, jid, note, state=None, pr_url=None):
        self._log("report", jid, state)
        j = self._job(jid)
        if not (self._held(j) or self._review_held(j)):
            _err(409, "lease_lost")
        if pr_url:
            j["pr_url"] = pr_url
        if state == "review" and j["state"] == "building":
            j.update(state="review", holder=self.id)
        j["note"] = note
        self._touch(j)
        return True

    def complete(self, jid, result, pr_url=None, note=None, merged_prs=None, question_id=None):
        self._log("complete", jid, result)
        self.w.merged_sent.append(merged_prs)
        if self.w.complete_queued:
            self.w.queued.append(lambda: self._complete(jid, result, pr_url, note, merged_prs, question_id))
            return None
        return self._complete(jid, result, pr_url, note, merged_prs, question_id)

    def _complete(self, jid, result, pr_url=None, note=None, merged_prs=None, question_id=None):
        j = self._job(jid)
        if result == "not_achieved":
            return self._not_achieved(j, note, question_id)
        if not (self._held(j) or self._review_held(j)):
            _err(409, "lease_lost")
        if result == "done":
            if j["state"] not in ("building", "review", "claimed", "running"):
                _err(409, "bad_state")
            merged = list(merged_prs or [])
            known = dict.fromkeys(self.w.prs(j) + [u for u in [pr_url] + merged if u])
            left = [u for u in known if u not in merged and (jid, u) not in self.w.settled]
            if self.w.multi_pr and len(known) > 1 and left:
                _err(409, "prs_open", "the job is not done: %s not merged" % ", ".join(left))
            due = self.w.after_merge_open(j, merged)
            if due:
                _err(409, "after_merge_open", "the job is not done: no passing proof yet for the after-merge items %s" % ", ".join(due))
            self.w.settled.update({(jid, u): "merged" for u in merged})
            j.update(state="done", lease_expires_at=None, pr_url=pr_url or j["pr_url"], note=note)
            for q in self.w.open_questions(jid):
                q.update(answer="", answered_by="hub", answered_at=self.w.now)
            self.w.event(self.actor, "job.done", jid)
        else:
            j["note"] = note
            self.w._retry(j, "job.failed")
        self._touch(j)
        return True

    def _not_achieved(self, j, note, question_id):
        """v3.102: the holder's building local job ends failed once Steven approved; one approval ends one run."""
        if not self.w.not_achieved or not note or not question_id:
            _err(422, "bad_body")
        if j.get("agent") != "local-builder" or j["state"] != "building" or not self._held(j):
            _err(409, "bad_state")
        ended = max([e["at"] for e in self.w.events if e["type"] == "job.not_achieved" and e["subject_id"] == j["id"]] or [0])
        q = next((q for q in self.w.questions if q["id"] == question_id and q["job_id"] == j["id"]), None)
        if (q is None or q["audience"] != "steven" or not q["text"].startswith("NOT ACHIEVED:")
                or not (q["answer"] or "").startswith("APPROVED") or q["asked_at"] <= ended):
            _err(409, "not_approved")
        j.update(state="failed", note="not achieved: %s" % note, holder=None, lease_expires_at=None)
        for q in self.w.open_questions(j["id"]):
            q.update(answer="", answered_by="hub", answered_at=self.w.now)
        self.w.event(self.actor, "job.not_achieved", j["id"])
        self._touch(j)
        return True

    def settle_pr(self, jid, url, state, reason=None):
        self._log("settle_pr", jid, url, state)
        j = self._job(jid) if self.w.multi_pr else None
        if j is None or url not in self.w.prs(j):
            _err(404, "not_found")
        if state not in ("merged", "dropped") or (state == "dropped" and not reason):
            _err(422, "bad_body")
        self.w.settled[jid, url] = reason if state == "dropped" else "merged"
        if j["state"] == "review" and j["holder"] is None and not self.w.open_prs(j) and not self.w.after_merge_open(j):  # nobody is left to complete it
            j["state"] = "done"
        return self.w.view(j)

    def reopen_job(self, jid, reason, open_prs):
        self._log("reopen_job", jid, list(open_prs))
        if not self.w.multi_pr:
            _err(404, "not_found")
        j = self._job(jid)
        mine = j["state"] == "done" or (j["state"] == "review" and j["holder"] == self.id)
        taken = [o["id"] for o in self.w.jobs.values() if o["id"] != jid and o["lane"] == j["lane"]
                 and o["state"] not in ("done", "failed", "dead")
                 and any(n in " ".join([o["prompt"], o["handoff"] or ""] + self.w.prs(o)) for n in [jid] + list(open_prs))]
        if not mine or j.get("reopen_hold") or taken or not set(open_prs) <= set(self.w.open_prs(j)):
            _err(409, "bad_state", "not reopened")
        n = self.w.reopens[jid] = self.w.reopens.get(jid, 0) + 1
        for kind in ("stalled", "devops", "usage"):
            self.w._clear_flag(jid, kind, self.actor)
        j.update(state="approved" if n <= 2 else "review", holder=None, lease_expires_at=None, attempts=0)
        if n > 2:
            self.w._set_flag(jid, "devops", "reopened with a PR still open: %s: %s" % (", ".join(open_prs), reason), self.actor)
        self.w.event(self.actor, "job.reopened", jid)
        return self.w.view(j)

    def unfinished_prs(self):
        self._log("unfinished_prs")
        if "unfinished_prs" in self.w.hub_errors:
            _err(500, "boom")
        if not self.w.multi_pr:
            _err(404, "not_found")
        return [{"url": u, "job_id": j["id"], "job_title": j["title"], "repo": "/".join(u.split("/")[3:5]), "lane": j["lane"],
                 "state": "open", "job_done_at": self.w.done_at.get(j["id"], self.w.now)} for j in self.w.jobs.values()
                if j["lane"] == self.lane and j["state"] == "done" and not j.get("reopen_hold") for u in self.w.open_prs(j)][:20]

    def set_flag(self, jid, kind, reason):
        self._log("set_flag", jid, kind)
        j = self._job(jid)
        if self.w.multi_pr and j["state"] == "done" and not (kind == "helpmee" and (
                j.get("project_role") == "plan" or not j.get("project_id") and reason.startswith(("PM: ", "PM limit: ")))):
            _err(409, "job_done", "nobody acts on a flag of a done job; reopen the job first")
        self.w._set_flag(jid, kind, reason, self.actor)
        return self.w.view(self.w.jobs[jid])

    def clear_flag(self, jid, kind):
        self._log("clear_flag", jid, kind)
        self._job(jid)
        f = self.w.active_flag(jid, kind)
        if kind == "helpmee" and not (self.w.stale_helpmee and f and self.w.flag_state.get(f["id"]) != self.w.jobs[jid]["state"]):
            _err(403, "forbidden")
        self.w._clear_flag(jid, kind, self.actor)
        return self.w.view(self.w.jobs[jid])

    def create_job(self, body):
        self._log("create_job", body.get("title"))
        if body.get("flow") != "v3":
            _err(404, "not_found")
        if body.get("lane", self.lane) != self.lane:
            _err(403, "wrong_lane")
        for j in self.w.jobs.values():
            if body.get("idempotency_key") and j.get("idempotency_key") == body["idempotency_key"]:
                return self.w.view(j)
        priority = body.get("priority", 2)
        board = "general-" + self.lane if self.lane != "hub" or priority == 2 else \
            "agent-improvement" if priority == 3 else "hub-fixes"
        if str(body.get("idempotency_key")).startswith("pm:") and sum(
                1 for j in self.w.jobs.values() if j.get("board_id") == board and not j.get("project_id")
                and str(j.get("idempotency_key")).startswith("pm:")) >= 3:
            _err(429, "manager_limit")
        jid = self.w.create_job(self.lane, body.get("repo"), body["title"], body["prompt"], flow="v3",
                                idempotency_key=body.get("idempotency_key"), priority=priority, board_id=board,
                                related_repos=list(body.get("related_repos") or []))
        return self.w.view(self.w.jobs[jid])

    def submit_job(self, jid):
        self._log("submit_job", jid)
        self._job(jid)
        self.w.submit(jid)
        return self.w.view(self.w.jobs[jid])

    def approve_job(self, jid):
        self._log("approve_job", jid)
        j = self._job(jid)
        p = self.w.projects.get(j.get("project_id")) or {}
        by_limits = p.get("mode") == "managed" and p.get("state") == "active" and \
            ((p.get("limits") or {}).get("rules") or {}).get("approve") != "ask"
        if j.get("drive") == "plan" or not (by_limits or self.w.self_approve):
            _err(403, "forbidden")
        if j["state"] != "awaiting_approval":
            _err(409, "bad_state")
        self.w.approve(jid)
        return self.w.view(j)

    def set_priority(self, jid, priority):
        self._log("set_priority", jid, priority)
        self._job(jid)["priority"] = priority
        return self.w.view(self.w.jobs[jid])

    def move_job(self, jid, board_id):
        self._log("move_job", jid, board_id)
        j = self._job(jid)
        if j.get("project_role") in ("plan", "section"):
            _err(409, "bad_state", "a project's %s job stays on its project" % j["project_role"])
        if board_id in self.w.projects:
            j.update(project_id=board_id, project_role="change", board_id=None)
        else:
            j.update(project_id=None, project_role=None, board_id=board_id)
        return self.w.view(j)

    def cancel_job(self, jid, note=None):
        self._log("cancel_job", jid, note)
        j = self._job(jid)
        if j["state"] not in ("done", "failed", "dead", "cancelled"):
            j.update(state="cancelled", note="cancelled: %s" % note if note else "cancelled", holder=None, lease_expires_at=None)
        return self.w.view(j)

    def retry_job(self, jid, note):
        self._log("retry_job", jid, note)
        j = self._job(jid)
        if j["state"] not in ("failed", "dead"):
            _err(409, "bad_state")
        j.update(state="approved" if j.get("handoff") else "qualifying", attempts=0, holder=None, lease_expires_at=None)
        return self.w.view(j)

    # ---- v3.103 boards, v3.109 their log and messages
    def _board_routes(self):
        if not self.w.board_routes:
            _err(404, "not_found", "no such route")

    def board(self, bid):
        self._log("board", bid)
        p = self.w.projects.get(bid)
        jobs = {}
        for j in self.w.jobs.values():
            if (j.get("project_id") or j.get("board_id")) != bid:
                continue
            v = self.w.view(j)
            jobs.setdefault(j["state"], []).append({
                **{k: v.get(k) for k in ("id", "lane", "repo", "title", "state", "pr_url", "priority", "pr_urls", "project_role")},
                "state_since": j.get("state_since", self.w.now), "open_questions": len(self.w.open_questions(j["id"])),
                "flags": [f["kind"] for f in v["flags"] if f["cleared_at"] is None]})
        out = {"board": {"id": bid, "lane": self.lane, "kind": "project" if p else "standing", "name": p["title"] if p else bid,
                         "mode": p.get("mode") if p else None, "goal": None, "state": p["state"] if p else None}, "jobs": jobs}
        if self.w.fast_fix_routes:
            out["fast_fixes"] = [copy.deepcopy(f) for f in self.w.fast_fixes.values() if f["project_id"] == bid]
        if self.w.board_routes:
            out["log"] = [copy.deepcopy(e) for e in reversed(self.w.board_entries) if e["board_id"] == bid and not e["reply_to"]][:20]
        return out

    def project_mode(self, pid):
        return self.board(pid)["board"]["mode"]

    def log_board(self, bid, text, job_id=None):
        self._log("log_board", bid)
        self._board_routes()
        if bid in self.w.projects:
            _err(409, "bad_state")
        if job_id and self._job(job_id).get("board_id") != bid:
            _err(422, "bad_body")
        return self.w.board_entry(bid, "log", text, self.actor, job_id)

    def board_messages(self):
        self._log("board_messages")
        self._board_routes()
        return [copy.deepcopy(e) for e in self.w.board_entries if e["kind"] == "message" and e["read_at"] is None]

    def read_board_message(self, seq):
        self._log("read_board_message", seq)
        self._board_routes()
        e = next(e for e in self.w.board_entries if e["seq"] == seq and e["kind"] == "message")
        e["read_at"] = e["read_at"] or self.w.now
        return copy.deepcopy(e)

    # ---- v3.121 the PM log
    def report_pm(self, bid, steps, state):
        self._log("report_pm", bid)
        self.w.pm_reports.append((self.w.now, bid, copy.deepcopy({"steps": steps, "state": state})))
        if self.w.pm_refuses:
            raise self.w.pm_refuses
        if not self.w.pm_log_routes:
            _err(404, "not_found", "no such route")
        if bid in self.w.no_boards:
            _err(404, "not_found", "no such board")
        if not _pm_report_ok(self.w.now, steps, state):
            _err(422, "bad_body", repr((steps, state)))
        for s in steps:
            same = (bid, s["event"], s["step"], s.get("run_key") or s["at"])
            if same not in [(b, x["event"], x["step"], x.get("run_key") or x["at"]) for b, x in self.w.pm_steps]:
                self.w.pm_steps.append((bid, copy.deepcopy(s)))
        if state:
            self.w.pm_states[bid] = copy.deepcopy(state)

    # ---- v3.113 the board's chat and what its PM remembers
    def _chat_board(self, bid, write=True):
        if not self.w.board_chat:
            _err(404, "not_found", "no such route")
        p = self.w.projects.get(bid)
        if p and p["lane"] != self.lane:
            _err(403, "wrong_lane")
        if write and p and (p.get("mode") != "managed" or p["state"] == "archived"):
            _err(409, "bad_state")
        return p

    def _owner_message(self, bid, seq):
        if not any(e["seq"] == seq and e["board_id"] == bid and e["kind"] == "message" for e in self.w.board_entries):
            _err(422, "bad_body")

    def board_chat(self, bid):
        self._log("board_chat", bid)
        p = self._chat_board(bid, write=False)
        entries = [e for e in self.w.board_entries if e["board_id"] == bid]
        changes = [{"seq": n, "job_id": c["job_id"], "text": c["text"], "actor": self.actor, "created_at": self.w.now}
                   for n, c in enumerate(p["changes"], 1)] if p else \
            [{k: e[k] for k in ("seq", "job_id", "text", "actor", "created_at")}
             for e in entries if e["kind"] == "log" and not e["reply_to"]]
        return copy.deepcopy({"board": {"id": bid}, "messages": [e for e in entries if e["kind"] == "message" or e["reply_to"]][-30:],
                              "memory": [{k: v for k, v in m.items() if k != "board_id"} for m in self.w.board_memory
                                         if m["board_id"] == bid],
                              "results": [c for c in reversed(changes) if c["text"].startswith("manager:")][:20]})

    def reply_board(self, bid, reply_to, text, proposal=None):
        self._log("reply_board", bid, reply_to)
        if not self._chat_board(bid) and proposal:
            _err(422, "bad_body")
        self._owner_message(bid, reply_to)
        return self.w.board_entry(bid, "log", text, self.actor, reply_to=reply_to, proposal=proposal)

    def remember_on_board(self, bid, kind, text, message_seq=None, replaces=None):
        self._log("remember_on_board", bid)
        self._chat_board(bid)
        if kind not in ("decision", "preference", "open") or len(text) > 300:
            _err(422, "bad_body")
        if message_seq is not None:
            self._owner_message(bid, message_seq)
        mine = [m for m in self.w.board_memory if m["board_id"] == bid]
        new = {"kind": kind, "text": text, "message_seq": message_seq, "actor": self.actor, "created_at": self.w.now}
        if replaces is not None:
            m = next((m for m in mine if m["id"] == replaces), None) or _err(404, "not_found")
            m.update(new)
        elif len(mine) >= 30:
            _err(409, "memory_full")
        else:
            m = dict(new, id=int(self.w._id("")), board_id=bid)
            self.w.board_memory.append(m)
        return copy.deepcopy(m)

    def forget_on_board(self, bid, item):
        self._log("forget_on_board", bid, item)
        self._chat_board(bid)
        m = next((m for m in self.w.board_memory if m["board_id"] == bid and m["id"] == item), None) or _err(404, "not_found")
        self.w.board_memory.remove(m)
        return copy.deepcopy(m)

    # ---- v3.27 projects
    def _project(self, pid):
        p = self.w.projects.get(str(pid))
        if p is None:
            _err(404, "not_found")
        if p["lane"] != self.lane:
            _err(403, "wrong_lane")
        return p

    def get_project(self, pid):
        self._log("get_project", pid)
        return self.w.project_view(self._project(pid))

    def list_projects(self, lane=None, state=None):
        self._log("list_projects", state)
        return [{k: p[k] for k in ("id", "lane", "title", "state", "drive", "doc_version", "mode") if k in p}
                for p in self.w.projects.values() if p["lane"] == self.lane and (state is None or p["state"] == state)]

    def put_project_doc(self, pid, doc, base_version, note=None):
        self._log("put_project_doc", pid, base_version)
        p = self._project(pid)
        if base_version != p["doc_version"]:
            _err(409, "version_conflict")
        p.update(doc=doc, doc_version=p["doc_version"] + 1)
        p["changes"].append({"kind": "doc", "text": note or "doc updated", "job_id": None, "section_key": None})
        return self.w.project_view(p)

    def put_project_limits(self, pid, limits):
        """v3.108: a device writes the draft of a planning project; the owner's start approves it."""
        self._log("put_project_limits", pid)
        p = self._project(pid)
        if p["state"] != "planning":
            _err(403, "forbidden", "only the owner changes limits")
        p["limits_draft"] = copy.deepcopy(limits)
        return self.w.project_view(p)

    def put_project_goal(self, pid, goal):
        self._log("put_project_goal", pid)
        p = self._project(pid)
        if p["state"] != "planning":
            _err(403, "forbidden", "a device sets the goal and the limits draft only while the project is planning")
        p["goal"] = goal.strip()
        return self.w.project_view(p)

    def put_project_sections(self, pid, sections, estimate=None):
        self._log("put_project_sections", pid)
        if estimate is not None and not self.w.estimates:
            _err(422, "bad_body", "unknown field(s): estimate")
        p = self._project(pid)
        if estimate is not None:
            for j in self.w.jobs.values():
                if j.get("project_id") == pid and j.get("project_role") == "plan":
                    j["estimate"] = estimate
        old = {s["key"]: s.get("job_id") for s in p["sections"]}
        p["sections"] = [dict(copy.deepcopy(s), job_id=old.get(s["key"])) for s in sections]
        p["changes"].append({"kind": "plan", "text": "sections set (%d)" % len(sections), "job_id": None, "section_key": None})
        return self.w.project_view(p)

    def start_project_sections(self, pid, keys):
        self._log("start_project_sections", pid, list(keys))
        if not self.w.section_start:
            _err(404, "not_found", "no such route")
        p = self._project(pid)
        view = {s["key"]: s for s in self.w.project_view(p)["sections"]}
        for k in keys:
            if k not in view:
                _err(404, "not_found", "no such section: %s" % k)
            if view[k]["state"] != "ready":
                _err(409, "bad_state", "only ready sections start; %s is %s" % (k, view[k]["state"]))
        for s in p["sections"]:
            if s["key"] in keys and p.get("state") == "active":
                s["job_id"] = "job-%s" % s["key"]
            elif s["key"] in keys:
                s["start_requested_at"] = self.w.now
        p["changes"].append({"kind": "section", "text": "sections %s marked to start together" % ", ".join(keys),
                             "job_id": None, "section_key": None})
        return self.w.project_view(p)

    def create_project_job(self, pid, title, prompt, key, repo=None, related_repos=None):
        self._log("create_project_job", pid, key)
        p = self._project(pid)
        mine = [j for j in self.w.jobs.values() if j.get("project_id") == pid and j.get("project_role") == "change"]
        old = next((j for j in mine if j.get("idempotency_key") == key), None)
        if old:
            return self.w.view(old)
        if key.startswith("pm:") and sum(1 for j in mine if (j.get("idempotency_key") or "").startswith("pm:")) >= 3:
            _err(429, "manager_limit")
        jid = self.w.create_job(self.lane, repo or (p["repos"] or [""])[0], title, prompt, state="qualifying", drive=p["drive"],
                                idempotency_key=key, project_id=pid, project_role="change", related_repos=list(related_repos or []))
        p["changes"].append({"kind": "job", "text": "job %s started: %s" % (jid, title), "job_id": jid, "section_key": None})
        return self.w.view(self.w.jobs[jid])

    # ---- v3.115 fast fixes
    def _fast_fix_project(self, pid):
        if not self.w.fast_fix_routes:
            _err(404, "not_found", "no such route")
        p = self._project(pid)
        if p.get("mode") != "managed" or p["state"] != "active":
            _err(409, "bad_state")

    def open_fast_fix(self, body):
        self._log("open_fast_fix", body["fast_pr"])
        j = self._job(body["job_id"])
        self._fast_fix_project(j.get("project_id"))
        old = next((f for f in self.w.fast_fixes.values() if f["fast_pr"] == body["fast_pr"]), None)
        if old:
            return copy.deepcopy(old)
        fid = "%08d-fast" % next(self.w.seq)
        self.w.fast_fixes[fid] = dict(
            {k: None for k in ("permanent_pr", "permanent_sha", "undo_pr", "undo_sha", "undo_reason", "merged_at",
                               "permanent_at", "undo_at", "ended_at")},
            **body, id=fid, project_id=j["project_id"], lane=self.lane, state="open", started_by=self.actor,
            created_at=self.w.now, updated_at=self.w.now)
        return copy.deepcopy(self.w.fast_fixes[fid])

    def set_fast_fix(self, fid, body):
        self._log("set_fast_fix", fid, sorted(body))
        f = self.w.fast_fixes.get(fid)
        if f is None or not self.w.fast_fix_routes:
            _err(404, "not_found")
        st = body.get("state")
        if not st:  # a state is recorded also after the project stopped
            self._fast_fix_project(f["project_id"])
        if st == f["state"]:
            return copy.deepcopy(f)
        came = {"merged": "open", "dropped": "open"}.get(st, "merged") if st else "open" if "fast_sha" in body else "merged"
        need = {"closed": "permanent_pr", "undone": "undo_pr"}.get(st)
        if f["state"] != came or (need and not f[need]) or ("permanent_pr" in body and f["undo_pr"]):
            _err(409, "bad_state")
        f.update(body, updated_at=self.w.now)
        if "permanent_pr" in body:
            f.update(permanent_sha=body.get("permanent_sha"), permanent_at=self.w.now)
        if "undo_pr" in body:
            f["undo_at"] = self.w.now
        if st:
            f["merged_at" if st == "merged" else "ended_at"] = self.w.now
        return copy.deepcopy(f)

    def retry_project_section(self, pid, key):
        self._log("retry_project_section", pid, key)
        p = self._project(pid)
        st = {s["key"]: s["state"] for s in self.w.project_view(p)["sections"]}
        if key not in st:
            _err(404, "not_found")
        if st[key] != "failed":
            _err(409, "bad_state")
        s = next(s for s in p["sections"] if s["key"] == key)
        s["job_id"] = None
        p["changes"].append({"kind": "section", "text": "section %s retried" % key, "job_id": None, "section_key": key})
        return self.w.project_view(p)

    def finish_project(self, pid, proof):
        """v3.77: an active AUTO project with every section done or skipped and no open non-plan job goes done."""
        self._log("finish_project", pid)
        if not self.w.finish_route:
            _err(404, "not_found", "no such route")
        p = self._project(pid)
        view = self.w.project_view(p)
        open_jobs = [j for j in view["jobs"] if j["project_role"] != "plan" and j["state"] not in ("done", "failed", "dead")]
        if p["state"] != "active" or p["drive"] != "auto" or not view["sections"] or open_jobs \
                or any(s["state"] != "done" and not s.get("skipped_at") for s in view["sections"]):
            _err(409, "not_ready")
        p.update(state="done", verified_at=self.w.now)
        p["changes"].append({"kind": "scope", "text": "manager: verified: " + proof, "job_id": None, "section_key": None})
        return self.w.project_view(p)

    def add_project_change(self, pid, kind, text, job_id=None, section_key=None):
        self._log("add_project_change", pid, kind)
        p = self._project(pid)
        if kind not in ("note", "scope", "job"):
            _err(422, "bad_body")
        p["changes"].append({"kind": kind, "text": text, "job_id": job_id, "section_key": section_key})
        return self.w.project_view(p)

    def set_usage(self, state, ttl_min=None, hit=False):
        self._log("set_usage", state, *(("hit",) if hit else ()))
        self.w.usage[self.lane] = state
        return True

    def post_run(self, body):
        self._log("post_run", body["run_key"])
        self.runs = getattr(self, "runs", []) + [body]
        return True

    def put_usage_windows(self, windows, source, observed_at):
        self._log("put_usage_windows", source)
        self.windows = getattr(self, "windows", []) + [(windows, source, observed_at)]
        return True

    def get_settings(self):
        if "get_settings" in self.w.hub_errors:
            raise HubError("GET /settings: 500", 500)
        return dict(self.w.settings)

    def runs_summary(self, since):
        if "runs_summary" in self.w.hub_errors:
            raise HubError("GET /runs/summary: 500", 500)
        self.w.summary_since.append(since)
        return self.w.summary

    def usage_get(self):
        return [{"lane": self.lane, "state": self.w.usage.get(self.lane, "ok")}]

    def claim_command(self):
        self._log("claim_command")
        if not self.w.command_routes:
            return False
        for c in self.w.commands:
            if c["device_id"] == self.id and c["state"] == "pending":
                c.update(state="running", started_at=self.w.now)
                return copy.deepcopy(c)
        return None

    def command_result(self, cid, result):
        self._log("command_result", cid)
        c = next((c for c in self.w.commands if c["id"] == cid), None)
        if not self.w.command_routes or c is None:
            return False
        if c["device_id"] != self.id:
            return False  # 403
        if c["state"] != "done":
            c.update(state="done", finished_at=self.w.now, result=copy.deepcopy(result))
        return True  # a repeat (409) counts as delivered

    def post_update(self, result):
        self._log("post_update")
        if not self.w.command_routes:
            return False
        self.w.updates.append((self.id, copy.deepcopy(result)))
        return True

    # ---- v3.42 auditors (admin routes a hub-lane device may call)
    def _admin(self):
        if self.lane != "hub":
            _err(403, "forbidden")

    def admin_usage(self, by, range_="30d"):
        self._log("admin_usage", by, range_)
        self._admin()
        rows = copy.deepcopy(self.w.usage_rows.get(by, []))
        return {"by": by, "range": range_, "totals": {"runs": sum(r.get("runs", 0) for r in rows)}, "rows": rows}

    def auditors(self):
        self._log("auditors")
        self._admin()
        return {"kill_switch": self.w.kill_switch,
                "auditors": [{"key": k, "enabled": v, "selftest": self._selftest(k)}
                             for k, v in sorted(self.w.auditors_on.items())]}

    def _selftest(self, key):
        last = [(p, d) for k, p, d in self.w.selftests if k == key][-1:]
        return {"state": ("passed" if last[0][0] else "failed") if last else None, "at": self.w.now if last else None,
                "details": copy.deepcopy(last[0][1]) if last else None}

    def post_selftest(self, key, passed, details):
        self._log("post_selftest", key)
        self._admin()
        self.w.selftests.append((key, passed, copy.deepcopy(details)))
        return {"key": key, "selftest": self._selftest(key)}

    def _fix_job(self, f):
        j = self.w.jobs.get(f.get("fix_job_id") or "")
        return {"id": j["id"], "state": j["state"], "pr_url": j["pr_url"], "pr_urls": None} if j else None

    def findings(self, target, auditor):
        self._log("findings", target, auditor)
        self._admin()
        fs = [dict(copy.deepcopy(f), notes=[], fix_job=self._fix_job(f)) for f in reversed(self.w.findings)
              if f["target"] == target and f["auditor"] == auditor]
        notes = [copy.deepcopy(n) for n in reversed(self.w.target_notes)
                 if n["target"] == target and n["auditor"] == auditor]
        return {"findings": fs, "target_notes": notes}

    def post_finding(self, body):
        self._log("post_finding", body.get("fingerprint"))
        self._admin()
        if not body.get("proof"):
            _err(422, "proof_required", "a finding needs a proof")
        same = [f for f in self.w.findings if f["fingerprint"] == body["fingerprint"]]
        if any(f["fix_job_id"] and self.w.jobs[f["fix_job_id"]]["state"] not in ("dead", "failed") for f in same):
            return 409, {"error": "duplicate"}
        for f in same:
            if f["state"] == "open" and not f["fix_job_id"]:
                return 200, copy.deepcopy(f)
        f = dict(body, id=self.w._id("F"), state="open", fix_job_id=None, after_fix=None, created_by=self.actor)
        self.w.findings.append(f)
        return 201, copy.deepcopy(f)

    def spawn_fix(self, fid, body, dry_run=False):
        self._log("spawn_fix", fid, *(["dry_run"] if dry_run else []))
        self._admin()
        self.w.fix_bodies.append(copy.deepcopy(body))
        owner = body.get("approval") == "owner"
        if "approval" in body and not self.w.fix_approval:
            _err(422, "bad_body", "unknown field(s): approval")
        state, drive = ("awaiting_approval", "plan") if owner else ("approved", "auto")
        if dry_run:
            return {"dry_run": True, "job": dict(copy.deepcopy(body), lane="hub", state=state, drive=drive)}
        f = next((f for f in self.w.findings if f["id"] == fid), None)
        if f is None:
            _err(404, "not_found")
        if f["fix_job_id"] and self.w.jobs[f["fix_job_id"]]["state"] not in ("dead", "failed"):
            _err(409, "duplicate")
        if not f.get("proof"):
            _err(409, "finding_unproven", "the finding has no proof")
        jid = self.w.create_job("hub", body["repo"], body["title"], body["prompt"], drive=drive,
                                related_repos=body.get("related_repos"))
        self.w.jobs[jid].update(state=state, handoff=body["handoff"], brief=body.get("brief") or body["title"],
                                agent=body["agent"], tier=body["tier"], mode=body.get("mode") or "light")
        f.update(fix_job_id=jid, state="fixing")
        return {"finding": copy.deepcopy(f), "job": self.w.view(self.w.jobs[jid])}

    def propose_project(self, jid, body):
        """v3.65 POST /queue/:id/project: the holder of a running hub-improver audit job; one project per job."""
        self._log("propose_project", jid)
        if not self.w.propose_route:
            _err(404, "not_found")
        j = self._job(jid)
        if not self._held(j) or j.get("auditor") != "hub-improver" or body.get("idempotency_key") != "hub-improver:%s" % jid:
            _err(403, "forbidden")
        self.w.proposals.append((jid, copy.deepcopy(body)))
        pid = next((p for p, b in enumerate(self.w.proposals) if b[0] == jid), 0)
        return {"id": "P%d" % pid, "lane": "hub", "state": "planning", "drive": "plan"}

    def kit_fault(self, body):
        """v3.53 POST /kit-faults: a hub-lane qualifying job, or a sighting on the open one of the same fingerprint."""
        self._log("kit_fault", body.get("fingerprint"))
        if not self.w.kit_fault_route:
            _err(404, "not_found")
        self._job(body["source_job_id"])
        fp = body["fingerprint"].lower()
        for f in self.w.kit_faults:
            j = self.w.jobs[f["job_id"]]
            if f["fingerprint"] == fp and j["state"] not in ("done", "failed", "dead", "cancelled"):
                self.w.progress.append({"id": self.w._id("p"), "job_id": j["id"], "at": self.w.now, "actor": self.actor,
                                        "text": "kit-fault sighting from %s/%s: job %s: %s"
                                        % (self.lane, self.id, body["source_job_id"], body["evidence"][:2000])})
                return {"sighting": True, "job": self.w.view(j)}
        jid = self.w.create_job("hub", body["repo"], body["title"], "%s\n\n%s" % (body["evidence"], body["fix_wanted"]),
                                path=".", drive="auto", related_repos=body.get("related_repos"), state="qualifying")
        self.w.kit_faults.append({"fingerprint": fp, "job_id": jid})
        return {"sighting": False, "job": self.w.view(self.w.jobs[jid])}

    def post_target_note(self, auditor, target, text):
        self._log("post_target_note", target)
        self._admin()
        n = {"id": self.w._id("n"), "auditor": auditor, "target": target, "text": text, "actor": self.actor,
             "created_at": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(self.w.now))}
        self.w.target_notes.append(n)
        return copy.deepcopy(n)

    # ---- v3.97 the Taskmaster's checks and the owner's to-dos
    TRIGGERS = ("fix_done", "todo_ticked", "done", "backlog")
    ENDED = ("done", "failed", "dead", "cancelled")

    def _checks_route(self, *call):
        self._log(*call)
        if not self.w.check_routes:
            _err(404, "not_found")

    def _check_view(self, c):
        return {k: copy.deepcopy(v) for k, v in c.items() if k != "token"}

    def _held_check(self, cid, token):
        c = next((c for c in self.w.checks if c["id"] == cid), None)
        if c is None:
            _err(404, "not_found")
        if c["lane"] != self.lane:
            _err(403, "wrong_lane")
        if c["state"] != "checking" or c["lease_expires_at"] <= self.w.now:
            _err(409, "check_lost")
        if token != c["token"]:
            _err(403, "forbidden")
        return c

    def claim_check(self, idle):
        self._checks_route("claim_check", idle)
        mine = [c for c in self.w.checks if c["lane"] == self.lane]
        if any(c["state"] == "checking" for c in mine):
            return None
        ready = [c for c in mine if c["state"] == "waiting" and (c["not_before"] or 0) <= self.w.now
                 and self.w.jobs[c["job_id"]]["state"] == "done" and (idle or c["queued_at"] <= self.w.now - 6 * 3600)]
        if not ready:
            return None
        c = min(ready, key=lambda c: (self.TRIGGERS.index(c["trigger"]), c["not_before"] or c["queued_at"]))
        c.update(state="checking", tries=c["tries"] + 1, token=self.w._id("tok"), device_id=self.id, claimed_at=self.w.now,
                 lease_expires_at=self.w.now + 5400, not_before=None, reason=None)
        return dict(self._check_view(c), token=c["token"])

    def release_check(self, cid, token, reason, failed=False):
        self._checks_route("release_check", cid, reason, failed)
        c = self._held_check(cid, token)
        c.update(state="waiting", token=None, lease_expires_at=None, reason=reason)
        if not failed:
            c.update(tries=c["tries"] - 1, not_before=self.w.now + 3600)
        elif c["tries"] >= 2:
            c.update(state="settled", outcome="cannot_verify", settled_at=self.w.now)
        return self._check_view(c)

    def _refused(self, c, body):
        """Why the hub refuses this outcome, or None."""
        jid, outcome, items = c["job_id"], body["outcome"], body["items"]
        todos = [t for t in self.w.owner_todos if t["job_id"] == jid]
        if outcome == "problems":
            return None if any(f["check_id"] == c["id"] for f in self.w.check_fixes) else "problems needs a fix job"
        if outcome == "waits_owner":
            return None if any(t["state"] == "open" for t in todos) else "waits_owner needs an open to-do"
        if outcome == "cannot_verify":
            return None if body.get("reason") else "cannot_verify needs a reason"
        for i in items:
            if i["status"] != "pass":
                return "item %r did not pass" % i["title"]
            if not any(p["kind"] != "cmd" or p["exit"] == 0 for p in i.get("proof") or []):
                return "item %r has no evidence that it passed" % i["title"]
        j = self.w.jobs[jid]
        urls = {u for u in (j.get("pr_urls") or []) + [j.get("pr_url")] if u}
        repos = {"/".join(u.split("/")[3:5]).lower() for u in urls} or {str(j["repo"]).lower()}
        if not any(i["kind"] == "e2e" for i in items):
            return "no item is an end-to-end test"
        if not body["cleaned_up"]:
            return "test data was left behind"
        if repos - set(body["versions"]):
            return "no tested version of %s" % sorted(repos - set(body["versions"]))[0]
        if any(self.w.jobs[f["fix_job_id"]]["state"] not in self.ENDED for f in self.w.check_fixes if f["job_id"] == jid):
            return "a fix job is open"
        return "a to-do is not done" if any(t["state"] != "done" for t in todos) else None

    def settle_check(self, cid, body):
        self._checks_route("settle_check", cid, body["outcome"])
        c = self._held_check(cid, body.get("token"))
        why = self._refused(c, body)
        if why:
            _err(422, "refused_outcome", "not %s: %s" % (body["outcome"], why))
        c.update(state="settled", outcome=body["outcome"], reason=body.get("reason"), items=copy.deepcopy(body["items"]),
                 versions=dict(body["versions"]), settled_at=self.w.now, token=None, lease_expires_at=None)
        return self._check_view(c)

    def fix_check(self, cid, body):
        self._checks_route("fix_check", cid, body["fingerprint"])
        c = self._held_check(cid, body.get("token"))
        fp, mine = body["fingerprint"].lower(), [f for f in self.w.check_fixes if f["job_id"] == c["job_id"]]
        if len({f["check_id"] for f in mine if f["check_id"] != cid}) >= 2:
            return {"linked": False, "todo": self.add_owner_todo(c["job_id"], {
                "fingerprint": "fix-rounds-used", "title": "Decide what to do: still broken after 2 fix rounds",
                "steps": "- %s: %s" % (body["title"], body["fix_wanted"]), "blocks": "The job does not do everything it promised."})}
        same = body.get("existing_job_id") or next(
            (f["fix_job_id"] for f in self.w.check_fixes if f["fingerprint"] == fp and (
                f["check_id"] == cid or self.w.jobs[f["fix_job_id"]]["state"] not in self.ENDED)), None)
        fix = {"check_id": cid, "job_id": c["job_id"], "fingerprint": fp, "created_at": self.w.now}
        if same:
            self.w.check_fixes.append(dict(fix, fix_job_id=same, created=False))
            return {"linked": True, "job": self.w.view(self._job(same))}
        if len([f for f in mine if f["created"] and f["check_id"] == cid]) >= 3:
            _err(409, "bad_state", "a check files at most 3 fix jobs")
        jid = self.w.create_job(self.lane, body["repo"], body["title"], "%s\n\n%s" % (body["evidence"], body["fix_wanted"]),
                                drive="auto", related_repos=body.get("related_repos"), state="qualifying")
        self.w.check_fixes.append(dict(fix, fix_job_id=jid, created=True))
        return {"linked": False, "job": self.w.view(self.w.jobs[jid])}

    def checks(self, state=None):
        self._checks_route("checks", state)
        return [dict(self._check_view(c), job_title=self.w.jobs[c["job_id"]]["title"]) for c in self.w.checks
                if c["lane"] == self.lane and state in (None, c["state"])]

    def job_check(self, jid):
        self._checks_route("job_check", jid)
        j = self._job(jid)
        history = [self._check_view(c) for c in self.w.checks if c["job_id"] == jid][::-1]
        fixes = [dict(f, title=self.w.jobs[f["fix_job_id"]]["title"], state=self.w.jobs[f["fix_job_id"]]["state"])
                 for f in self.w.check_fixes if f["job_id"] == jid]
        todos = [dict(t) for t in self.w.owner_todos if t["job_id"] == jid]
        current = history[0] if history else None
        return {"job_id": jid, "current": current, "history": history, "fixes": fixes, "todos": todos,
                "checked": bool(current and current["outcome"] == "confirmed" and j["state"] == "done"
                                and all(t["state"] == "done" for t in todos))}

    def add_owner_todo(self, jid, body):
        self._checks_route("add_owner_todo", jid, body["fingerprint"])
        self._job(jid)
        jid = next((f["job_id"] for f in self.w.check_fixes if f["fix_job_id"] == jid and f["created"]), jid)
        fp = body["fingerprint"].lower()
        text = {k: body[k] for k in ("title", "steps", "blocks")}
        t = next((t for t in self.w.owner_todos if t["job_id"] == jid and t["fingerprint"] == fp), None)
        if t is None:
            t = {"id": self.w._id("o"), "lane": self.lane, "job_id": jid, "fingerprint": fp, "state": "open",
                 "created_by": self.actor, "created_at": self.w.now, "closed_by": None, "closed_at": None, **text}
            self.w.owner_todos.append(t)
        elif t["state"] == "done":
            t.update(state="open", closed_by=None, closed_at=None, **text)
        return dict(t)
