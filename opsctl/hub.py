"""Hub client over the ops-hub CLI (client-v0.1.0): `ops-hub call METHOD PATH [JSON]`.

The CLI signs each device call (paths go under /d/v1) and prints "<status> <text>" on stderr and the body on
stdout. It exits 1 on a non-2xx status and on a network failure; only the status line tells them apart.
opsctl never touches the device key: the CLI loads it from the keychain or its own 0600 file.
"""
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from urllib.parse import quote

from opsctl import instance

_STATUS = re.compile(r"^(\d{3})\b", re.M)
_RETRY_AFTER = re.compile(r"^retry-after:\s*(\d+)\s*$", re.M | re.I)
MAX_ARG_BYTES = 131072 - 1  # Linux MAX_ARG_STRLEN caps one argv string at 131072 bytes incl. the NUL
QUOTA_MIN_WAIT = 300  # hub v3.43: never ask a hub out of D1 reads again sooner than this


class HubError(Exception):
    def __init__(self, msg, status=None, body=None, retry_after=None):
        super().__init__(msg)
        self.status, self.body, self.retry_after = status, body, retry_after

    @property
    def quota(self):
        """hub v3.43: 503 d1_quota, the hub's D1 daily read limit is used up until 00:00 UTC."""
        return self.status == 503 and isinstance(self.body, dict) and self.body.get("error") == "d1_quota"

    def quota_wait(self, now):
        """Seconds to wait after a quota error: Retry-After (else the time to 00:00 UTC), at least QUOTA_MIN_WAIT."""
        after = self.retry_after if self.retry_after is not None else 86400 - int(now) % 86400
        return max(QUOTA_MIN_WAIT, after)


def quota_line(wait):
    return "hub D1 daily read limit reached (503 d1_quota); next try in %d s" % wait


class Unreachable(HubError):
    pass


class LeaseLost(HubError):
    pass


FLAGS = ("stalled", "question", "helpmee", "devops", "usage")
# STATES, copied: https://github.com/milosanokklis-debug/ops-hub/blob/main/src/routes/jobs/shared.ts
JOB_STATES = ("ready", "claimed", "questions", "running", "draft", "qualifying", "needs_answers", "awaiting_approval",
              "approved", "building", "review", "done", "failed", "dead", "cancelled")
UPDATE_PATHS = {"claim": "/commands/claim", "result": "/commands/%s/result", "updates": "/updates"}  # v3.11
MAX_TEXT = 4000  # notes and questions are capped, so argv never gets near the OS limit
MAX_NOTE, MAX_BOARD_LOG = 5000, 4000  # the hub's limits on a retry note and a board log entry
TARGET_NOTE_MAX = 10_000
SELFTEST_KEYS = ("agent-audit", "hub-audit", "lane-sweep")  # the auditors POST /admin/auditors/:key/selftest knows


def _jid(job_id):
    s = str(job_id)
    if s in ("", ".", ".."):
        raise HubError("bad job id: %r" % s)
    return quote(s, safe="")


def seconds(v):
    """A hub time as epoch seconds, or None. Hub times are ISO 8601 UTC strings; the test hub uses numbers."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    if isinstance(v, str) and v:
        try:
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
    return None


def _cap(s, cap=MAX_TEXT):
    s = str(s if s is not None else "")
    return s if len(s) <= cap else s[:cap - 3] + "..."


class CliHub:
    def __init__(self, cli="ops-hub", env=None, outbox=None, timeout=30):
        self.cli, self.env, self.outbox, self.timeout = cli, instance.hub_env(env), outbox, timeout
        self.retry_after = None  # the last answer's Retry-After (a client from hub v3.43 prints it)

    def call(self, method, path, body=None):
        """(status, parsed body or None). Raises Unreachable when no status came back."""
        arg = json.dumps(body) if body is not None else None
        size = len(arg.encode()) if arg is not None else 0
        if size > MAX_ARG_BYTES:
            raise HubError("body too large for the ops-hub CLI argv: %d bytes > limit %d" % (size, MAX_ARG_BYTES), 413)
        argv = [self.cli, "call", method, path] + ([arg] if arg is not None else [])
        try:
            p = subprocess.run(argv, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                               timeout=self.timeout)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise Unreachable("ops-hub call failed: %s" % e)
        m = _STATUS.search(p.stderr or "")
        if not m:
            raise Unreachable("hub unreachable: %s" % " ".join((p.stderr or "").split())[:200])
        status = int(m.group(1))
        ra = _RETRY_AFTER.search(p.stderr or "")
        self.retry_after = int(ra.group(1)) if ra else None
        out = (p.stdout or "").strip()
        try:
            data = json.loads(out) if out else None
        except ValueError:
            data = out
        if status == 422 and body and "merged_prs" in body:  # a hub before v3.98 does not know the field
            return self.call(method, path, {k: v for k, v in body.items() if k != "merged_prs"})
        return status, data

    def _ok(self, method, path, body=None):
        status, data = self.call(method, path, body)
        if not 200 <= status < 300:
            raise HubError("%s %s: %d %s" % (method, path, status, data), status, data, self.retry_after)
        return status, data

    def _send_status(self, method, path, body):
        try:
            status = self.call(method, path, body)[0]
        except HubError as e:
            if e.status == 413:
                return 413
            raise
        if status == 409 and re.match(r"^/commands/[^/]+/result$", path):
            return 200  # a repeated command result: the hub has it already
        return status

    def _deliver(self, method, path, body):
        """Queue behind anything already waiting, then flush. True when this call landed, None while it waits in
        the outbox, False when the hub refused it with a 4xx (logged in dropped.log)."""
        if self.outbox is None:  # an agent's `opsctl job`: send now and say what happened
            status = self._send_status(method, path, body)
            if 200 <= status < 300:
                return True
            if 400 <= status < 500:
                return False
            raise HubError("%s %s: %d" % (method, path, status), status)
        f = self.outbox.put(method, path, body)
        self.flush()
        if f in self.outbox.dropped:
            return False
        return None if os.path.exists(f) else True

    def flush(self):
        return self.outbox.flush(self._send_status) if self.outbox else 0

    # ---- contract v1, device routes
    def claim(self):
        status, data = self._ok("POST", "/queue/claim")
        return None if status == 204 or not data else data

    def renew(self, job_id):
        path = "/queue/%s/renew" % _jid(job_id)
        status, data = self.call("POST", path)
        if status == 409:
            raise LeaseLost("lease lost for job %s" % job_id, status, data)
        if not 200 <= status < 300:
            raise HubError("POST %s: %d %s" % (path, status, data), status, data)
        return data

    def heartbeat(self, running_jobs, disk_free_gb, metrics=None, units=None):
        body = {"running_jobs": running_jobs, "disk_free_gb": disk_free_gb}
        if metrics:
            body["metrics"] = metrics
        if units:
            body["units"] = units
        try:
            self._ok("POST", "/heartbeat", body)
            return True
        except HubError:
            return False

    def report(self, job_id, note, state=None, pr_url=None):
        body = {"note": _cap(note)}
        if state:
            body["state"] = state
        if pr_url:
            body["pr_url"] = pr_url
        return self._deliver("POST", "/queue/%s/report" % _jid(job_id), body)

    def ask(self, job_id, text, audience=None):
        body = {"text": _cap(text)}
        if audience:
            body["audience"] = audience
        return self._deliver("POST", "/queue/%s/ask" % _jid(job_id), body)

    def set_usage(self, state, ttl_min=None, hit=False):
        """PUT /usage (contract v2.6). True when the hub took it; False for any other status (a v1 hub has no
        such route). Latest state wins, so it never goes through the ordered outbox. hit (v3.28): a run stopped on
        the limit; the hub emails the owner once per lane per limit period (an older hub answers 422: False)."""
        body = {"state": state}
        if ttl_min is not None:
            body["ttl_min"] = int(ttl_min)
        if hit:
            body["hit"] = True
        return 200 <= self.call("PUT", "/usage", body)[0] < 300

    def complete(self, job_id, result, pr_url=None, note=None, merged_prs=None, question_id=None):
        """merged_prs (v3.98): the PRs of a multi-PR job seen merged; the hub refuses done (409 prs_open) while another
        one is open. An agent's call has no outbox: its refusal raises with the hub's reason. question_id (v3.102):
        BigBossSteven's approved question, for the result not_achieved."""
        path, body = "/queue/%s/complete" % _jid(job_id), {"result": result}
        if pr_url:
            body["pr_url"] = pr_url
        if note:
            body["note"] = _cap(note)
        if merged_prs:
            body["merged_prs"] = list(merged_prs)
        if question_id:
            body["question_id"] = question_id
        if self.outbox is None:
            self._held(path, body)
            return True
        return self._deliver("POST", path, body)

    def reopen_job(self, job_id, reason, open_prs):
        """v3.98: a done job, or a review job this device holds, with these PRs open goes back to the build queue (after
        two reopens to review with a devops flag). Atomic on the hub: one device's call wins, the others get 409."""
        return self._ok("POST", "/jobs/%s/reopen" % _jid(job_id),
                        {"reason": _cap(reason, 1000), "open_prs": list(open_prs)})[1]

    def unfinished_prs(self):
        """v3.98: [{url, job_id, job_done_at, ...}], the lane's done jobs' PRs that are neither merged nor dropped, at most 20.
        An older hub ignores the query and lists every PR, without job_done_at: raised as a 404."""
        rows = self._ok("GET", "/prs?unfinished=1")[1] or []
        if any("job_done_at" not in r for r in rows):
            raise HubError("GET /prs does not know unfinished=1", 404)
        return rows

    def settle_pr(self, job_id, url, state, reason=None):
        """v3.98: one of the job's PRs is settled, state merged or dropped (with a reason)."""
        body = {"url": url, "state": state}
        if reason:
            body["reason"] = _cap(reason, 2000)
        return self._ok("POST", "/jobs/%s/prs/settle" % _jid(job_id), body)[1]

    # ---- contract v3, device routes (docs/contract.md "Contract v3: coding jobs"). These answer at once, never
    # through the outbox: the caller (listener or an agent's `opsctl job`) needs the result or the refusal.
    def put_usage_windows(self, windows, source, observed_at):
        """v3.18: this PC's Claude windows; the newest observed_at wins on the hub, so no outbox. True on 2xx; False
        otherwise (an old hub answers 404) and when the hub cannot be reached."""
        try:
            return 200 <= self.call("PUT", "/usage/windows", {"windows": windows, "source": source,
                                                              "observed_at": observed_at})[0] < 300
        except HubError:
            return False

    def post_run(self, body):
        """v3.18: one run's counts, through the ordered outbox (an old hub's 404 is dropped there, never blocks).
        True when sent, None while queued, False when refused or on any error: never raises into the listener."""
        try:
            return self._deliver("POST", "/runs", body)
        except (HubError, OSError, ValueError):
            return False

    def claim_stage(self, stage, exclude_projects=False, agent=None, exclude_repos=()):
        """Claim the oldest qualifying (held, state unchanged) or approved (moves to building) job, or None.
        exclude_projects (v3.31): skip project plan and section jobs, while the lane is over its project cap.
        agent (v3.83): only that agent's jobs; a hub before v3.83 ignores it.
        exclude_repos (v3.86): skip approved jobs on these repos (this device has no room there); an older hub ignores it."""
        body = {"stage": stage}
        if exclude_projects:
            body["exclude_projects"] = True
        if agent:
            body["agent"] = agent
        if exclude_repos:
            body["exclude_repos"] = list(exclude_repos)
        status, data = self._ok("POST", "/queue/claim", body)
        return None if status == 204 or not data else data

    def _held(self, path, body):
        status, data = self.call("POST", path, body)
        if status == 409 and isinstance(data, dict) and data.get("error") == "lease_lost":
            raise LeaseLost("lease lost: %s" % path, status, data)
        if not 200 <= status < 300:
            raise HubError("POST %s: %d %s" % (path, status, data), status, data)
        return data

    def qualify(self, job_id, handoff, brief, agent, tier, reasoning, related_repos=None, mode=None, estimate=None,
                repo=None, infra_estimate=None, after_merge=None):
        body = {"handoff": handoff, "brief": brief, "agent": agent, "tier": tier, "reasoning": reasoning}
        if repo is not None:  # hub v3.51: the main repo of a job created without one
            body["repo"] = repo
        if mode is not None:
            body["mode"] = mode
        if related_repos is not None:  # a hub before multi-repo jobs answers 422 to the unknown field
            body["related_repos"] = list(related_repos)
        if estimate is not None:  # a hub before v3.32 answers 422 to the unknown field
            body["estimate"] = estimate
        if infra_estimate is not None:  # a hub before v3.60 answers 422 to the unknown field
            body["infra_estimate"] = infra_estimate
        if after_merge:  # a hub before v3.101 answers 422 to the unknown field
            body["after_merge"] = after_merge
        return self._held("/queue/%s/qualify" % _jid(job_id), body)

    def put_infra_review(self, job_id, review):
        """hub v3.60: QA Kevin's final infra numbers (or BigBossSteven's task approval) on a work-lane job."""
        return self._ok("PUT", "/jobs/%s/infra-review" % _jid(job_id), review)[1]

    def grafana_usage(self, exclude=None):
        """hub v3.60: the live work-lane jobs' combined Grafana numbers, without job `exclude`."""
        return self._ok("GET", "/infra/grafana-usage" + ("?exclude=%s" % _jid(exclude) if exclude else ""))[1]

    def add_proof(self, job_id, proof):
        """hub v3.78: records a proof on a building or review job of this lane (409 proof_cap past 300)."""
        return self._ok("POST", "/jobs/%s/proofs" % _jid(job_id), proof)[1]

    def proofs(self, job_id):
        """hub v3.78: the job's proofs, oldest first. A hub before it answers 404 (HubError)."""
        return (self._ok("GET", "/jobs/%s/proofs" % _jid(job_id))[1] or {}).get("proofs") or []

    def progress(self, job_id, text, **fields):
        body = {"text": _cap(text)}
        body.update({k: v for k, v in fields.items() if v is not None})
        return self._held("/queue/%s/progress" % _jid(job_id), body)

    def raise_mode(self, job_id, mode, reason):
        """hub v3.21: the holder raises its building job's mode (409 when it is not building or already critical)."""
        return self._held("/queue/%s/mode" % _jid(job_id), {"mode": mode, "reason": _cap(reason)[:2000]})

    def set_flag(self, job_id, kind, reason):
        if kind not in FLAGS:
            raise HubError("unknown flag kind: %r" % kind)
        return self._ok("POST", "/jobs/%s/flags" % _jid(job_id), {"kind": kind, "reason": _cap(reason)[:2000]})[1]

    def clear_flag(self, job_id, kind):
        if kind not in FLAGS:
            raise HubError("unknown flag kind: %r" % kind)
        return self._ok("POST", "/jobs/%s/flags/%s/clear" % (_jid(job_id), kind))[1]

    def cancel_job(self, job_id, note=None):
        return self._ok("POST", "/jobs/%s/cancel" % _jid(job_id), {"note": _cap(note)[:2000]} if note else {})[1]

    def answer(self, question_id, text):
        return self._ok("POST", "/questions/%s/answer" % _jid(question_id), {"answer": _cap(text)})[1]

    def raise_question(self, question_id, note):
        """hub v3.121: a question marked for the PM becomes the owner's, with the PM's note (404 on a hub before it)."""
        return self._ok("POST", "/questions/%s/raise" % _jid(question_id), {"note": _cap(note)})[1]

    def jobs(self, flag=None, state=None, open_only=False, progress_since=None):
        """open_only (hub v3.19): leave out done, failed and dead jobs, so a poll does not read the whole history.
        progress_since (hub v3.33): only the progress entries after that cursor, with seq and progress_cursor."""
        since = None if progress_since is None else "%d" % progress_since
        q = "&".join("%s=%s" % (k, quote(v, safe="")) for k, v in (("flag", flag), ("state", state), ("open", "1" if open_only else None), ("progress_since", since)) if v)
        return self._ok("GET", "/jobs" + ("?" + q if q else ""))[1] or []

    def changes(self, since):
        """hub v3.43: {seq, changed} since the last seq seen (None: changed); None from a hub before it (404)."""
        try:
            return self._ok("GET", "/changes" + ("" if since is None else "?since=%d" % since))[1]
        except HubError as e:
            if e.status == 404:
                return None
            raise

    def job_history(self, repo=None, limit=None):
        """hub v3.32: the lane's done jobs, newest first, with steps, builder/wall minutes, rejects and estimate."""
        q = "&".join("%s=%s" % (k, quote(str(v), safe="")) for k, v in (("repo", repo), ("limit", limit)) if v)
        return self._ok("GET", "/jobs/history" + ("?" + q if q else ""))[1] or []

    def job_numbers(self, job_id=None):
        """hub v3.114: job_history rows with waiting_minutes, ci_runs, cost_usd and tokens: the lane's 50 newest done jobs,
        or [the one job], in any state."""
        return self._ok("GET", "/jobs/history?" + ("detail=1" if job_id is None else "job=%s" % _jid(job_id)))[1] or []

    def propose_efficiency(self, body):
        """hub v3.114: evidence on the one live proposal of its cause: {id, cause, board_id, state, created, added}."""
        return self._ok("POST", "/efficiency-proposals", body)[1]

    def efficiency_proposals(self):
        """hub v3.114, hub lane only: the open proposals with their evidence and saving {minutes, usd}, oldest first."""
        return self._ok("GET", "/efficiency-proposals?state=open")[1] or []

    def decide_efficiency(self, proposal_id, body):
        return self._ok("POST", "/efficiency-proposals/%s/decide" % _jid(proposal_id), body)[1]

    def job(self, job_id, progress_since=None):
        """One job by id (any state), or None when the hub does not know it. progress_since: as in jobs()."""
        q = "" if progress_since is None else "?progress_since=%d" % progress_since
        try:
            return self._ok("GET", "/jobs/%s%s" % (_jid(job_id), q))[1]
        except HubError as e:
            if e.status == 404:
                return None
            raise

    # ---- contract v3.25: a PLAN job's chat. A hub before v3.25 answers 404 (HubError): callers log and go on.
    def job_chat(self, job_id, after=None):
        """The job's chat messages, oldest first (after: those past that seq; default the latest 200)."""
        return self._ok("GET", "/jobs/%s/chat%s" % (_jid(job_id), "?after=%d" % after if after is not None else ""))[1] or []

    def append_job_chat(self, job_id, messages):
        """The Qualifier's output; only the device that last claimed the job's qualifying stage may append."""
        return self._ok("POST", "/queue/%s/chat" % _jid(job_id), {"messages": list(messages)})[1]

    def read_job_chat(self, job_id, seq):
        return self._ok("POST", "/queue/%s/chat/read" % _jid(job_id), {"seq": int(seq)})[1]

    def get_settings(self):
        return self._ok("GET", "/settings")[1] or {}

    def runs_summary(self, since):
        """v3.31: the lane's run sums (with `projects`) since an ISO time; None from a hub without `since` (404/422)."""
        try:
            return self._ok("GET", "/runs/summary?since=%s" % quote(since, safe=""))[1]
        except HubError as e:
            if e.status in (404, 422):
                return None
            raise

    def usage_get(self):
        return self._ok("GET", "/usage")[1] or []

    def create_job(self, body):
        return self._ok("POST", "/jobs", body)[1]

    def submit_job(self, job_id):
        return self._ok("POST", "/jobs/%s/submit" % _jid(job_id), {})[1]

    def approve_job(self, job_id):
        """An AUTO job: 403 when the project's limits or the lane's self-approve setting leave it to the owner."""
        return self._ok("POST", "/jobs/%s/approve" % _jid(job_id), {})[1]

    def set_priority(self, job_id, priority):
        return self._ok("POST", "/jobs/%s/priority" % _jid(job_id), {"priority": priority})[1]

    def move_job(self, job_id, board_id):
        """v3.103: to another board of the lane; 409 for a project's plan or section job, 403 where the owner must approve."""
        return self._ok("POST", "/jobs/%s/board" % _jid(job_id), {"board_id": board_id})[1]

    def retry_job(self, job_id, note):
        return self._ok("POST", "/jobs/%s/retry" % _jid(job_id), {"note": _cap(note, MAX_NOTE)})[1]

    # ---- contract v3.103 boards; their log and the owner's messages are v3.109 (404 on a hub before it)
    def board(self, board_id):
        """{board, jobs: {state: [job]}, log}: the open jobs and the newest closed ones."""
        return self._ok("GET", "/boards/%s" % _jid(board_id))[1]

    def project_mode(self, project_id):
        """The project's mode from its board: about 45 rows, where get_project reads hundreds."""
        return self.board(project_id)["board"]["mode"]

    def log_board(self, board_id, text, job_id=None):
        """A standing board's log; a project logs with add_project_change."""
        body = {"text": _cap(text, MAX_BOARD_LOG)}
        if job_id:
            body["job_id"] = job_id
        return self._ok("POST", "/boards/%s/log" % _jid(board_id), body)[1]

    def board_messages(self):
        """The owner's messages to this lane's boards that no manager has read, oldest first."""
        return self._ok("GET", "/boards/messages")[1] or []

    def read_board_message(self, seq):
        return self._ok("POST", "/boards/messages/%d/read" % seq, {})[1]

    # ---- contract v3.113 a board's chat and its PM's memory (404 on a hub before it)
    def board_chat(self, board_id):
        """{messages: the newest, oldest first (kind message: the owner's; reply_to: a reply), memory, results: newest first}."""
        return self._ok("GET", "/boards/%s/chat" % _jid(board_id))[1]

    def reply_board(self, board_id, reply_to, text, proposal=None):
        """proposal: {goal?, limits?} the owner may save; nothing changes before."""
        body = {"reply_to": reply_to, "text": text}
        if proposal:
            body["proposal"] = proposal
        return self._ok("POST", "/boards/%s/replies" % _jid(board_id), body)[1]

    def remember_on_board(self, board_id, kind, text, message_seq=None, replaces=None):
        """message_seq: the owner message it comes from. 409 memory_full at 30 items."""
        body = {"kind": kind, "text": text}
        body.update({k: v for k, v in (("message_seq", message_seq), ("replaces", replaces)) if v is not None})
        return self._ok("POST", "/boards/%s/memory" % _jid(board_id), body)[1]

    def forget_on_board(self, board_id, item):
        return self._ok("POST", "/boards/%s/memory/%d/remove" % (_jid(board_id), item), {})[1]

    # ---- contract v3.27 projects (docs/contract.md "v3.27 Projects"). A stale doc base_version is HubError 409
    # with body {"error": "version_conflict"}.
    def get_project(self, project_id):
        return self._ok("GET", "/projects/%s" % _jid(project_id))[1]

    def list_projects(self, lane=None, state=None):
        q = "&".join("%s=%s" % (k, quote(v, safe="")) for k, v in (("lane", lane), ("state", state)) if v)
        return self._ok("GET", "/projects" + ("?" + q if q else ""))[1] or []

    def put_project_doc(self, project_id, doc, base_version, note=None):
        body = {"doc": doc, "base_version": int(base_version)}
        if note:
            body["note"] = _cap(note)
        return self._ok("PUT", "/projects/%s/doc" % _jid(project_id), body)[1]

    def put_project_limits(self, project_id, limits):
        """v3.108: the PM limits of a managed project; a device writes the draft the owner approves with Start project."""
        return self._ok("PATCH", "/projects/%s" % _jid(project_id), {"limits": limits})[1]

    def put_project_goal(self, project_id, goal):
        """v3.103: a device sets it only while the project is planning."""
        return self._ok("PATCH", "/projects/%s" % _jid(project_id), {"goal": goal})[1]

    def put_project_sections(self, project_id, sections, estimate=None):
        body = {"sections": list(sections)}
        if estimate is not None:  # a hub before v3.32 answers 422 to the unknown field
            body["estimate"] = estimate
        return self._ok("PUT", "/projects/%s/sections" % _jid(project_id), body)[1]

    def start_project_sections(self, project_id, keys):
        """v3.39: marks ready sections to start together (a hub before it answers 404 no such route)."""
        return self._ok("POST", "/projects/%s/sections/start" % _jid(project_id), {"keys": list(keys)})[1]

    def create_project_job(self, project_id, title, prompt, key, repo=None, related_repos=None):
        """A change job in the project; idempotent on key. hub v3.68: a `pm:` key past 3 a day is HubError 429 manager_limit."""
        body = {"title": title, "prompt": _cap(prompt), "idempotency_key": key}
        body.update({k: v for k, v in (("repo", repo), ("related_repos", list(related_repos or []))) if v})
        return self._ok("POST", "/projects/%s/jobs" % _jid(project_id), body)[1]

    # ---- contract v3.115 fast fixes (404 on a hub before it)
    def open_fast_fix(self, body):
        """{job_id, repo, reason, fast_pr, fast_sha, starter}; the same fast_pr again answers with its record as it is."""
        return self._ok("POST", "/fast-fixes", body)[1]

    def set_fast_fix(self, fix_id, body):
        """One step: {fast_sha}, {permanent_pr, permanent_sha?}, {undo_pr, undo_sha, undo_reason} or {state}. Out of
        order it is 409 bad_state."""
        return self._ok("POST", "/fast-fixes/%s" % _jid(fix_id), body)[1]

    def retry_project_section(self, project_id, key):
        """A failed section drops its job; the hub starts it again (409 bad_state when it is not failed)."""
        return self._ok("POST", "/projects/%s/sections/%s/retry" % (_jid(project_id), _jid(key)), {})[1]

    def finish_project(self, project_id, proof):
        """v3.77: the manager's verify passed; an active AUTO project goes done (409 not_ready, 404 on an older hub)."""
        return self._ok("POST", "/projects/%s/finish" % _jid(project_id), {"proof": proof})[1]

    def add_project_change(self, project_id, kind, text, job_id=None, section_key=None):
        body = {"kind": kind, "text": _cap(text)}
        body.update({k: v for k, v in (("job_id", job_id), ("section_key", section_key)) if v})
        return self._ok("POST", "/projects/%s/changes" % _jid(project_id), body)[1]

    # ---- contract v3.41/v3.42 admin reads and auditor writes (a hub-lane device; others get 403)
    def admin_usage(self, by, range_="30d"):
        return self._ok("GET", "/admin/usage?by=%s&range=%s" % (quote(by, safe=""), quote(range_, safe="")))[1] or {}

    def auditors(self):
        return self._ok("GET", "/admin/auditors")[1] or {}

    def findings(self, target, auditor):
        """The auditor's memory of a target: {findings: [... notes, fix_job], target_notes: [...]}."""
        return self._ok("GET", "/admin/findings?target=%s&auditor=%s" % (quote(target, safe=""),
                                                                         quote(auditor, safe="")))[1] or {}

    def post_finding(self, body):
        """(status, body): 201 new, 200 the open finding, 409 a duplicate of open or merged work (not an error)."""
        status, data = self.call("POST", "/admin/findings", body)
        if status != 409 and not 200 <= status < 300:
            raise HubError("POST /admin/findings: %d %s" % (status, data), status, data)
        return status, data

    def post_sweep(self, body):
        """A sweep's report (any lane); a command_id of this device's running sweep command finishes it."""
        return self._ok("POST", "/admin/sweeps", body)[1]

    def spawn_fix(self, finding_id, body, dry_run=False):
        """201 {finding, job}: an approved AUTO fix job; 403 not_hub_repo and 409 duplicate raise HubError.
        dry_run: 200 {dry_run, job}, nothing written (v3.52: also for an unknown finding id)."""
        if dry_run:
            body = dict(body, dry_run=True)
        return self._ok("POST", "/admin/findings/%s/fix" % _jid(finding_id), body)[1]

    def post_selftest(self, key, passed, details):
        """v3.42: an auditor's self-test result; a failed one blocks its cycles on the hub."""
        if key not in SELFTEST_KEYS:
            raise ValueError("no such auditor: %r" % (key,))
        return self._ok("POST", "/admin/auditors/%s/selftest" % key, {"passed": bool(passed), "details": details})[1]

    def propose_project(self, jid, body):
        """hub v3.65 POST /queue/:id/project: the hub-improver job's one project (201 new, 200 the same one again)."""
        return self._ok("POST", "/queue/%s/project" % _jid(jid), body)[1]

    def kit_fault(self, body):
        """hub v3.53 POST /kit-faults: {sighting, job}, a new hub-lane job (201) or a sighting on the open one (200)."""
        return self._ok("POST", "/kit-faults", body)[1]

    def post_target_note(self, auditor, target, text):
        return self._ok("POST", "/admin/target-notes", {"auditor": auditor, "target": target,
                                                         "text": _cap(text, TARGET_NOTE_MAX)})[1]

    # ---- contract v3.97: the Taskmaster's checks and the owner's to-dos (a hub before it answers 404)
    def claim_check(self, idle):
        """The next finished job to test, with its one-time token, or None. idle False: only one queued 6 hours ago."""
        status, data = self._ok("POST", "/checks/claim", {"idle": bool(idle)})
        return None if status == 204 or not data else data

    def release_check(self, check_id, token, reason, failed=False):
        """Gives a check back: not ready (asked again in an hour), or failed: the run ended without a result."""
        body = {"token": token, "reason": _cap(reason, 2000)}
        if failed:
            body["failed"] = True
        return self._ok("POST", "/checks/%s/release" % _jid(check_id), body)[1]

    def settle_check(self, check_id, body):
        """{token, outcome, reason?, versions, items, cleaned_up}; 422 names what a refused outcome lacks."""
        return self._ok("POST", "/checks/%s/result" % _jid(check_id), body)[1]

    def fix_check(self, check_id, body):
        """{linked, job} or, after the last fix round, {linked, todo}."""
        return self._ok("POST", "/checks/%s/fix" % _jid(check_id), body)[1]

    def checks(self, state=None):
        return self._ok("GET", "/checks" + ("?state=%s" % quote(state, safe="") if state else ""))[1]["checks"]

    def job_check(self, job_id):
        """{checked, current, history, fixes, todos} of a job."""
        return self._ok("GET", "/jobs/%s/check" % _jid(job_id))[1]

    def add_owner_todo(self, job_id, body):
        """{fingerprint, title, steps, blocks}: a step only the owner can do; the same fingerprint is one to-do."""
        return self._ok("POST", "/jobs/%s/owner-todos" % _jid(job_id), body)[1]

    # ---- contract v3.11 device commands (docs/update.md). A hub without the routes answers 404: never raise.
    def claim_command(self):
        """The oldest pending command of this device (now running); None when there is none or the hub could not
        answer; False when this hub has no such route (404)."""
        try:
            status, data = self.call("POST", UPDATE_PATHS["claim"])
        except HubError:
            return None
        if status == 404:
            return False
        return data if 200 <= status < 300 and isinstance(data, dict) and data.get("id") else None

    def command_result(self, command_id, result):
        """An UpdateResult for a command, through the outbox (a repeat answered 409 counts as delivered)."""
        return self._deliver("POST", UPDATE_PATHS["result"] % _jid(command_id), result)

    def report_connections(self, items, command_id=None, source=None):
        """hub v3.66 POST /connections: this device's connection set (never a token); command_id closes that
        connections command; source (v3.71) is sent only when given. Raises HubError (a hub before v3.66 answers 404)."""
        body = {"connections": items}
        if command_id:
            body["command_id"] = command_id
        if source:
            body["source"] = source
        return self._ok("POST", "/connections", body)[1]

    # ---- contract v3.105: a sign-in started on the site, to Claude or (v3.107) an MCP server of the lane
    # (opsctl/claude_login.py). 409: it is over.
    def claude_login_url(self, command_id, url):
        return self._ok("POST", "/claude-logins/%s/url" % _jid(command_id), {"url": url})[1]

    def claude_login_code(self, command_id):
        """The owner's one-time code, given once, or None while there is none."""
        return self._ok("POST", "/claude-logins/%s/take-code" % _jid(command_id), {})[1]["code"]

    def claude_login_result(self, command_id, ok, note):
        return self._ok("POST", "/claude-logins/%s/result" % _jid(command_id), {"ok": ok, "note": note})[1]

    # ---- contract v3.110: a credential the owner sends from the site, sealed to a one-time key (opsctl/credential.py).
    def credential_key(self, command_id, public_key):
        return self._ok("POST", "/credentials/%s/key" % _jid(command_id), {"public_key": public_key})[1]

    def credential_take(self, command_id):
        """The sealed text, given once, or None while there is none."""
        return self._ok("POST", "/credentials/%s/take" % _jid(command_id), {})[1]["sealed"]

    def credential_result(self, command_id, ok, note):
        return self._ok("POST", "/credentials/%s/result" % _jid(command_id), {"ok": ok, "note": note})[1]

    # ---- contract v3.110: a job's branch moved back to a commit once the owner approved it (opsctl/branch_repair.py).
    def ask_branch_repair(self, job_id, body):
        """{repo, tip, target, commits, why}: the owner is asked to move the job's branch back to target. With kind delete
        (v3.111, the body of ref_delete.ask and why): to delete one ref."""
        return self._ok("POST", "/jobs/%s/branch-repairs" % _jid(job_id), body)[1]

    def branch_repair(self, repair_id):
        """The request as the hub holds it, with the command the owner's approve made. Only the device that asked."""
        return self._ok("GET", "/branch-repairs/%s" % _jid(repair_id))[1]

    def branch_repair_result(self, repair_id, state, note, **backup):
        """state: done, failed or outdated; backup, for a deletion that is done: backup_path and backup_sha256."""
        return self._ok("POST", "/branch-repairs/%s/result" % _jid(repair_id), dict(backup, state=state, note=note))[1]

    def post_update(self, result):
        """An UpdateResult of a timer or manual run, through the outbox."""
        return self._deliver("POST", UPDATE_PATHS["updates"], result)
