"""The listener: the always-on part of the coding setup. It runs no model itself.

It polls the hub for its lane's jobs and starts the agent a job needs: a Qualifier for a qualifying job nobody holds,
a Builder for an approved one. It holds the lease of every job it claimed and renews it every `beat` seconds while
the job's slot exists, whether the agent runs, waits for an answer (it exited after asking) or is dead (it exited
without finishing, or was killed). A Builder that exits rc 0 with its work unfinished (job building, or review
with a PR unmerged, no QA Kevin request pending and no auto-merge armed; no flag, question or usage pause) gets an
auto-resume of its session, at most AUTO_RESUMES (2) in a row, in slot state `resume` while it waits for build room;
past the cap its slot is dead and the job gets a stalled flag. Not after a listener restart. A dead Builder whose job
had a devops or helpmee flag is resumed once that flag is cleared and nobody else is on the job. Any other dead agent
is never relaunched by the listener on its own: the watchdog marks the job stalled and Devops asks for a restart. A
dead slot held longer than `hold_dead` is completed failed, so the hub retries the job. An agent that stopped on the
Claude usage limit is not dead: its slot waits in state `usage` and resumes its session after the reset
(docs/design.md "Usage limit"); one that stopped on an expired Claude login waits in state `login` until the login
works (docs/design.md "Claude login").

State: state.json key "listener" holds the slots (job id -> role, pid, session id, cwd, state ...). A restarted
listener adopts them: a live agent is kept, a gone one is dead. Stopping the listener leaves agents running.

Build slots: at most `max_builds` Builders (settings, default 2) and at most `max_builds_per_repo` (default 3) on
one repo. A job counts on its repo and every repo in its `related_repos` while its slot is running or waiting; a
dead slot takes no room. A job's branch (job.branch, else ops/<job id>) is held on each of its repos while its slot
runs, waits or is dead (its worktree stays on it): two jobs on one branch never run at once. The hub picks the
approved job a claim returns, so a job without room here is held as a "queued" slot: its lease is renewed, nothing
runs, and it starts (by the hub's priority, 0 to 3 and 2 when it sends none, then the oldest) once its repos have room,
its branch is free, a build slot is open and usage is not near the limit. Before a held job takes a slot, a more urgent
approved job that has room is claimed, at most one such claim per poll, also while the held queue is full. Resumes
follow the same order and go before held jobs. A running job is never stopped for a more urgent one. A restart or
resume waits for room on its repos too. Qualifiers have their own limit (QUALIFIERS) and never count toward max_builds. A held slot runs nothing, so it takes no build slot: only
running Builders count toward max_builds (held slots have their own cap of `max_builds`, so claims on a busy repo
cannot pile up). While held slots are full, a build slot is free and a repo is at max_builds_per_repo, the claim asks
the hub (v3.86) to skip the busy and held repos, so a job on a free repo still starts, only while such a job is listed
(more than the hub's 60 repos, or a hub before v3.86, stops the claims as before). The watchdog does not flag approved jobs while running or held slots block the claim. A local-builder (no repo, no worktree) takes no build slot, held slot, repo room or branch: while
the slots are full and an approved local-builder is listed, the claim asks the hub (v3.83) for local-builders only
(a hub before v3.83 that hands out another job is not asked again: that job is held).
While an update waits for builders (a pending update command or queued merge, or its pass running) no new Builder is claimed.
Driven by tick(now), once a second in production and with a fake clock in tests.

Hub "update" commands (docs/update.md): each poll claims one (never while opsctl-update.service is active or an
earlier one is pending), writes $STATE/update/pending.json and starts the unit with --no-block; the pass runs in
its own unit, so a listener restart mid-pass does not stop it. A hub without the route (404): retried after 1 h.

CI of a job's PR (docs/design.md): once a review job's Builder has stopped here, each poll reads its PRs' checks with
gh (at most once a minute per PR). Green or pending: nothing. Red and behind its base: the branch is updated on GitHub
(a merge, never a force). Still red, or conflicting: the devops flag, so Devops fixes it or hands it back to the
Builder; again each time, with a back-off that doubles every `ci_attempts` tries (up to 4 h), never a HELPMEE. Every
step posts a hub note. Nothing acts while an agent of the job runs here or a stalled, devops, helpmee or question
flag is up: one writer per branch.

Code layout: this module keeps Listener.__init__, tick, the poll core (_poll, on_poll, usage) and main, and
re-exports the old module surface. The rest lives in opsctl/listen/: common (constants, helpers, plan, dry_run),
lease (heartbeat, renew, state.json), stages (launch, reap, relaunch), slots (build slots, the queue),
aux_agents (Steven, Devops, restart requests), updates (update commands), ci_watch (CI and merged PRs) and
qa_watch (QA Kevin runs).
main also starts the lane console (opsctl/console.py) in its own thread.
"""
import json
import os
import re
import shutil
import sys
import time
import uuid

from opsctl import agents, claude, progress, projectcap, rules, settings, state
from opsctl.usage import WINDOWS, _num, utc
from opsctl.hub import HubError, LeaseLost, quota_line
from opsctl.listen.common import (  # re-exported: the old module surface
    AUX_MAX, AUX_TRIES, CI_EVERY, MODE_WAIT_MAX, CI_HANDBACK, CI_HOLD, CI_QUIET, CI_SETTLE, CMD_BACKOFF, ESCALATED, GONE, MAIN,
    MERGE_REFUSED, MERGE_SETTLE, QUALIFIERS, RUNNING, UPDATE_POLL, UPDATE_UNIT, PidHandle, _active, _add_dirs, _open_questions, _pid_alive,
    _sid, _unheld_qualifying, _utc, dry_run, plan, priority, session_exists, update_job_device, update_notice)
from opsctl.listen.audit import AuditMixin
from opsctl.listen.aux_agents import AuxMixin
from opsctl.listen.board_pm import BoardPmMixin
from opsctl.listen.ci_watch import CiWatchMixin
from opsctl.listen import efficiency
from opsctl.listen.fast_fix import FastFixMixin
from opsctl.listen.lease import LeaseMixin
from opsctl.listen.login import LoginMixin
from opsctl.listen.slots import LOCAL, SlotsMixin
from opsctl.listen.stages import StagesMixin
from opsctl.listen.pm_log import PmLogMixin
from opsctl.listen.qualifier_chat import ChatMixin
from opsctl.listen.qa_watch import QaWatchMixin
from opsctl.listen.project_manager import ManagerMixin
from opsctl.listen.project_scribe import ScribeMixin
from opsctl.listen.recover import RecoverMixin
from opsctl.listen.taskmaster import TaskmasterMixin
from opsctl.listen.updates import UpdatesMixin, _systemctl, poll_git

FULL_POLL = 300  # hub v3.43: seconds between full job lists while GET /changes says nothing changed
CAP_KEYS = {"personal": "project_usage_cap_pct", "work": "project_usage_cap_pct_work", "hub": "project_usage_cap_pct_hub"}


class Listener(LeaseMixin, ManagerMixin, StagesMixin, SlotsMixin, UpdatesMixin, AuxMixin, CiWatchMixin, ChatMixin,
               QaWatchMixin, ScribeMixin, AuditMixin, RecoverMixin, TaskmasterMixin, LoginMixin, BoardPmMixin,
               PmLogMixin, efficiency.EfficiencyMixin, FastFixMixin):
    def __init__(self, hub, launcher, state_dir, lane, env, prepare, usage=None, threshold=90, poll=30, beat=60,
                 max_builds=2, hold_dead=6 * 3600, log=None, new_sid=None, pid_alive=None, disk_free=None,
                 session_exists=session_exists, device="this device", systemctl=None, owner=None, gh=None, poll_git=None,
                 ci_attempts=3, max_builds_per_repo=3, qa_kevin=False, siblings=(), connections=False,
                 taskmaster=False, standing_board_pm=False):
        if lane not in settings.LANES:
            raise ValueError("the listener needs the device's lane (personal, work or hub) in the settings")
        self.hub, self.launcher, self.state_dir, self.lane = hub, launcher, state_dir, lane
        self.env, self.prepare, self.usage, self.threshold = dict(env), prepare, usage, threshold
        self.poll, self.beat, self.max_builds, self.hold_dead = poll, beat, max_builds, hold_dead
        self.max_builds_per_repo = max_builds_per_repo  # Builders at once on one repo; max_builds stays the overall cap
        self.owner = owner  # github.default: the owner a bare repo name resolves to
        self.cpu_prev = None  # the last heartbeat's /proc/stat cpu sample (opsctl/metrics.py)
        self.siblings = list(siblings)  # other instances' state dirs: their running Builders count to max_builds
        self.qa_kevin = qa_kevin  # settings qa_kevin: QA Kevin in the personal lane too (the work lane always has him)
        self.log = log or (lambda m: sys.stderr.write("opsctl listen: %s\n" % m))
        self.new_sid = new_sid or _sid
        self.pid_alive = pid_alive or _pid_alive
        self.disk_free = disk_free or (lambda: round(shutil.disk_usage(state_dir).free / 1e9, 1))
        self.session_exists = session_exists
        self.device = device
        self.systemctl = systemctl  # argv -> (rc, stdout); None: no update commands (tests that do not need them)
        self.next_cmd, self.cmd_off = 0, False
        self.poll_git = poll_git  # updates.poll_git(): the main poll's git; None: no main poll
        self.main_next, self.main_err = 0, {}  # the main poll: its next time, path -> its last error (memory only)
        self.conn_on = connections  # hub v3.66 connections reports; False: none (tests that do not need them)
        self.conn_handle, self.conn_cmd, self.conn_next, self.conn_hold, self.conn_off = None, None, 0, 0, False  # (memory only)
        self.login_handle = None  # the Claude sign-in child whose end _login_tick has not seen yet (memory only)
        self.update_hold = False
        self.queue_since = None  # when the hold came to rest on queue entries alone (memory only)
        self.hold_since, self.hold_why = None, None  # when the current Builder hold began and why (memory only)
        self.retried = None  # the last.json retry.next_at this process started a pass for (memory only)
        self.hold_gave = None  # job ids queued when the hold gave up: they hold no more (memory only)
        self.gh, self.ci_attempts = gh, ci_attempts  # gh(repo, argv) -> (rc, stdout); None: no CI watch
        self.ci = {}           # PR url -> {job_id, attempts, acted_at, fp, busy, ...} (saved)
        self.ci_next = {}      # PR url -> next time its checks may be read (memory only)
        self.gh_rules = {}     # the cache of ci.Reads: required check names per repo and base branch (memory only)
        self.pr_seen = {}      # PR url -> (read at, ci.read() or None): one gh read per CI_EVERY (memory only)
        self.merge_next = {}   # job id -> next time its PRs are checked for a merge (memory only)
        self.recover_next = {}  # job id or manager-cap key -> next try (memory only)
        self.reopen_off = False  # the hub has no POST /jobs/:id/reopen (before v3.98): asked and logged once (memory only)
        self.net_next, self.net_off = 0, False  # the safety net's next pass; a hub without its route (memory only)
        self.resume_next = {}  # job id -> next time a cleared flag is checked against the hub (memory only)
        self.park_next = {}  # parked job id -> next time the job it waits for may be read (memory only)
        self.merge_wait = set()  # jobs whose complete waits in the outbox: never sent twice (memory only)
        self.merge_seen = set()  # jobs queued for a merge update by this process (memory only)
        self.after_merge = {}  # job id -> (its state when its proofs were read, the open after-merge items) (memory only)
        self.unended = {}  # id of a job no device holds -> since when its PRs are unreadable, or merged and all proven (memory only)
        self.after_merge_wait = {}  # job id -> (when its proofs may be read again, the wait before that) (memory only)
        self.settle_wait = {}  # job id -> (when its merged PRs may be settled again, the wait before that) (memory only)
        self.merge_tried = {}  # job id -> when its merge pass was started (memory only)
        self.closed_noted = []  # PR urls closed without a merge that got their one note (saved)
        os.makedirs(state_dir, mode=0o700, exist_ok=True)
        self.slots = {}        # job id -> slot dict (saved)
        self.handles = {}      # job id -> process handle (memory only)
        self.jobs = {}         # job id -> the latest job seen
        self.near = False
        self.near_sent = None  # the usage state last PUT to the hub
        self.usage_until = 0   # a run stopped on the usage limit: no aux run starts before this (saved)
        self.login_hold = None  # a run stopped on the expired Claude login: nothing starts, opsctl/listen/login.py (saved)
        self.login_flag = None  # {id, job, state} of the last sign-in HELPMEE that may still be up (saved)
        self.login_released = None  # {at, repeats} of the last hold's end (saved)
        self.login_probe, self.login_probe_at = None, 0  # the running `claude auth status` child and its start (memory only)
        self.win_sent = None   # (windows body, when) last PUT to /usage/windows (memory only)
        self.paused = None     # why claims stopped (lane mismatch)
        self.started = False
        self.next_poll = self.next_beat = 0
        self._saved, self._saved_at = None, 0
        self.aux = {}          # "job:role" -> {job_id, role, pid, key, started_at} for Steven and Devops (saved)
        self.aux_handles = {}  # "job:role" -> handle
        self.tries = {}        # "steven:<question id>", "qsteven:<question id>" or "devops:<flag id>" -> launches so far; "merged:<job id>" and "settled:<job id>" -> its PRs (saved)
        self.refused = set()   # (job id, reason): a Builder refused for its agent or tier, said once per listener run
        self.qsteven = {}      # job id -> {questions: [owner question ids], at}: this device's Qualifier asked (saved)
        self.chat_tails = {}   # job id -> a PLAN Qualifier's log tail into the job's chat (memory only)
        self.plan_next = {}    # job id -> next legacy-merge check of a parked PLAN job's PRs (memory only)
        self.infra_rev = {}    # job id -> its infra review when the infra gate last held it (memory only)
        self.scribe_q = {}     # trigger key -> {job, trigger}: a project-scribe run waiting to start (saved)
        self.project_seen = {}  # project id -> hash of its sections when last seen active (saved)
        self.manager_q = {}    # "manager:<fault>" -> {job, trigger}: a project-manager run waiting to start (saved)
        self.manager_runs = {}  # project id -> [UTC day, project-manager runs that day] (saved)
        self.standing_board_pm = standing_board_pm  # settings standing_board_pm; False: only AI-managed projects have a PM
        self.pm_q = {}         # "pm:<event>" -> {job, event, problem, flagged, returned, at, fact, ran}: a PM run waiting to start or not ended (saved)
        self.pm_watch = {}     # id of an open job on a board with a PM -> its project, None on a standing board (saved)
        self.pm_jobs = {}      # standing board -> an open job of it, or its last one: a message's run needs one (saved)
        self.pm_runs = {}      # board -> [UTC day, PM runs that day] (saved)
        self.pm_tries = {}     # problem -> PM runs on it (saved)
        self.pm_steps = []     # [board, step] of the hub's PM log that the hub has not taken yet, oldest first (saved)
        self.pm_told = {}      # board -> the state of its PM the hub has (saved)
        self.pm_log_next = 0   # its next report after an error (memory only)
        self.fast_fixes = {}   # id -> its entry (fast_fix._entry) of a managed project's fast fix that has not ended (saved)
        self.pm_unread, self.pm_waits = [], set()  # owner messages not read; those logged as waiting (memory only)
        self.pm_seen = set()   # the flag and question events this poll still shows (memory only)
        self.pm_routes = None  # True or False once the hub answered or refused (before v3.109) /boards/messages (saved)
        self.efficiency = efficiency.saved(None)  # slow and repeating jobs, opsctl/listen/efficiency.py (saved)
        self.efficiency_next = 0  # its next hub read after an error; never with a hub before v3.114 (memory only)
        self.stuck_since = {}  # project id -> when it was first seen with nothing running (memory only)
        self.project_plans = {}  # project id -> (its plan job, drive), from the project poll or an owner message (memory only)
        self.project_next = 0  # next project poll (memory only)
        self.project_rows = {}  # project id -> (row_signature, time of its last full fetch) (memory only)
        self.mode_unread = {}  # project id -> (when _is_managed may read its mode again after a failed read, the wait) (memory only)
        self.project_modes = {}  # project id -> (time of its last read, its mode), for managed.additions (memory only)
        self.cap = None        # the lane's last project cap check, projectcap.check() (memory only)
        self.cap_next = 0
        self.open_ok = True    # False: the hub answered 422 to open=1 (before v3.19)
        self.progress_ok = True  # False: the hub answered 422 to progress_since (before v3.33)
        self.progress = {}     # job id -> {cursor, entries}: v3.33 progress of the listed and slot jobs (saved)
        self.changes_ok = True  # False: the hub answered 404 to GET /changes (before v3.43)
        self.agent_claim_ok = True  # False: the hub ignored a claim's agent (before v3.83) (memory only)
        self.repo_claim_ok = True  # False: the hub ignored a claim's exclude_repos (before v3.86) (memory only)
        self.unclaimed = {}  # approved job id -> why the listener last did not claim it (logged once per reason)
        self.change_seq = None  # hub v3.43: the change stamp at the last full list (memory only)
        self.listed, self.listed_at = [], 0  # that list and when it was read (memory only)
        self.audit = None      # the claimed audit job's cycle, opsctl/listen/audit.py (saved)
        self.audit_handle = None
        self.selftest_tried = {}  # auditor -> the files hash its self-test last ran on (saved)
        self.selftest_handle = None
        self.taskmaster = taskmaster  # hub v3.97 checks of finished jobs; False: none (tests that do not need them)
        self.check = None      # the claimed check {id, job_id, token, versions} while its Taskmaster runs (saved)
        self.check_next, self.check_old_hub = 0, False  # (memory only)

    def tick(self, now):
        if not self.started:
            self.started = True
            self._adopt(now)
            self._leftover_update()
            self._leftover_deletions(now)
            self.next_poll = self.next_beat = now
        self.hub.flush()
        self._reap(now)
        self._login_tick(now)
        self._take_parks(now)
        self._chat_tick(now)
        if now >= self.next_beat:
            self.next_beat = now + self.beat
            self._heartbeat(now)
            self._renew_all(now)
            self._audit_renew(now)
        if now >= self.next_poll:
            self.next_poll = now + self.poll
            self._poll(now)
        self._save(now)
        self._pm_report(now)

    def _qa_on(self, job):
        """The job's PRs need QA Kevin's PASS because of its lane (opsctl/qa.py `required`)."""
        from opsctl import qa
        return qa.required(job, {"lane": self.lane, "qa_kevin": self.qa_kevin})

    def _is_managed(self, job, now):
        """The job belongs to an AI-managed project. The project poll brings the mode of every active one. Any other is
        read again once its mode is MODE_WAIT_MAX old, since the owner may plan a project again and change it: at most 144
        small reads a day per project while a job of it is held. One that cannot be read counts as classic; the wait after
        a failed read doubles from CI_EVERY to MODE_WAIT_MAX: at most 148 a day."""
        pid = job.get("project_id")
        if not pid:
            return False
        at, known = self.project_modes.get(pid, (None, None))
        if at is not None and now - at < MODE_WAIT_MAX:
            return known == "managed"
        due, wait = self.mode_unread.get(pid, (0, CI_EVERY / 2))
        if due > now:
            return False
        try:
            known = self.hub.project_mode(pid)
        except HubError as e:
            wait = min(wait * 2, MODE_WAIT_MAX)
            self.mode_unread[pid] = (now + wait, wait)
            self.log("job %s: project %s not read, QA Kevin follows the job's lane: %s" % (job.get("id"), pid, e))
            return False
        self.mode_unread.pop(pid, None)
        self.project_modes[pid] = (now, known)
        return known == "managed"

    def _qa_why(self, job, now, heads=None):
        """Why the job's PRs need QA Kevin's PASS, or None (qa.why). heads: {pr: head sha}; without it the job's PRs are
        read (_read_pr)."""
        from opsctl import qa
        in_managed = self._is_managed(job, now)
        if in_managed and heads is None:
            sts = {pr: self._read_pr(str(job.get("id")), pr, now) for pr in self._job_prs(job, now)}
            heads = {pr: st and st["head"] for pr, st in sts.items()}
        return qa.why(job, {"lane": self.lane, "qa_kevin": self.qa_kevin}, in_managed, self._reads(now), heads)

    def _qa_said(self, job, now):
        """What the Builder's prompt says of QA Kevin: True, False, or agents.ON_RISK while only the changed files decide."""
        from opsctl import risk
        if not self._is_managed(job, now):
            return self._qa_on(job)
        return True if risk.reason(job, []) else agents.ON_RISK

    def _near_now(self, now):
        """The last poll's reading, or the local usage reading right now (it can trip between polls)."""
        if self.near or self.usage is None:
            return self.near
        try:
            return (self.usage.current(now, self.threshold) or {}).get("state") == "near_limit"
        except Exception:
            return False

    def _push_windows(self, now):
        """v3.18: the newer of the stream and statusline readings goes to the hub when it changed, or every 5 min."""
        try:
            d = self.usage._load() or {}
            rs = [(r["at"], k, r["windows"]) for k, r in ((k, d.get(k)) for k in ("stream", "statusline"))
                  if isinstance(r, dict) and _num(r.get("at")) and isinstance(r.get("windows"), dict)]
            if not rs:
                return
            at, src, ws = max(rs, key=lambda r: r[0])
            out = {}
            for w in WINDOWS:
                x = ws.get(w)
                if isinstance(x, dict):
                    pct, rst, st = x.get("pct"), x.get("resets_at"), x.get("status")
                    out[w] = {"pct": max(0, min(1000, pct)) if _num(pct) else None,
                              "resets_at": int(rst) if _num(rst) else None,
                              "status": st[:32] if isinstance(st, str) else None}
            if not out:
                return
            body = {"windows": out, "source": src, "observed_at": utc(at)}
            if self.win_sent and self.win_sent[0] == body and now - self.win_sent[1] < 300:
                return
            self.win_sent = (body, now)  # also when refused: an old hub is asked again in 5 min, not every poll
            self.hub.put_usage_windows(**body)
        except Exception as e:  # noqa: BLE001  # must never stop the poll
            self.log("usage windows not sent: %r" % e)

    def _check_usage(self, now):
        near_local = False
        if self.usage is not None:
            try:
                self.usage.scan(now)
                cur = self.usage.current(now, self.threshold) or {}
            except Exception as e:  # an unreadable usage file must not stop the queue
                self.log("usage: %s" % e)
                cur = {}
            self._push_windows(now)
            near_local = cur.get("state") == "near_limit"
            want = "near_limit" if near_local else "ok"
            if want != self.near_sent:
                if want == "ok" and self.near_sent is None:
                    self.near_sent = "ok"  # nothing to lift at start
                else:
                    ttl = max(1, min(1440, int(((cur.get("until") or now + 3600) - now) // 60))) if near_local else None
                    try:
                        if self.hub.set_usage(want, ttl):
                            self.near_sent = want  # else try again next poll
                    except HubError as e:
                        self.log("usage flag not sent: %s" % e)
        near_hub = False
        try:
            for u in self.hub.usage_get() or []:
                if isinstance(u, dict) and u.get("lane") == self.lane and u.get("state") == "near_limit":
                    near_hub = True
        except HubError:
            pass
        was, self.near = self.near, near_local or near_hub
        if self.near != was:
            self.log("usage %s: Builders %s" % ("near the limit" if self.near else "ok",
                                                "paused" if self.near else "resume"))

    def _projects_capped(self, now):
        """Over the lane's project usage cap (settings CAP_KEYS[lane])? Re-read at
        most every 5 min. A read error keeps the last state; with none yet, nothing is capped."""
        blocked = bool(self.cap and self.cap["blocked"])
        if now < self.cap_next:
            return blocked
        self.cap_next = now + 300
        key = CAP_KEYS.get(self.lane, "project_usage_cap_pct_work")
        try:
            weekly = self.usage.weekly(now) if self.usage is not None else None
            cap = summary = None
            if weekly:
                cap = self.hub.get_settings().get(key)
                summary = self.hub.runs_summary(utc(weekly["resets_at"] - 7 * 86400))
            cur = projectcap.check(weekly, summary, cap)
        except Exception as e:  # noqa: BLE001  # must never stop the claims
            self.log("cannot read the project cap: %s" % e)
            return blocked
        if cur["blocked"] and not blocked:
            share = "?" if cur["share"] is None else "%d%%" % round(cur["share"])
            self.log("project cap %s >= %d%% (%s lane) until %s" % (share, cap, self.lane, utc(cur["until"])))
        elif blocked and not cur["blocked"]:
            self.log("project cap lifted (%s lane)" % self.lane)
        self.cap = cur
        return cur["blocked"]

    def _changed_jobs(self, now):
        """hub v3.43: GET /changes each poll; the full list only when the hub changed since the last list, at least
        every FULL_POLL s (a change the stamp missed), and every poll from a hub without /changes (404, asked once)."""
        c = self.hub.changes(self.change_seq) if self.changes_ok else None
        self.changes_ok = c is not None
        if isinstance(c, dict) and not c.get("changed") and now - self.listed_at < FULL_POLL:
            return self.listed
        self.listed = self._list_jobs()
        self.listed_at = now
        self.change_seq = c.get("seq") if isinstance(c, dict) else None
        return self.listed

    def _list_jobs(self):
        """The lane's open jobs (hub v3.19 open=1: no done, failed or dead history, which is most of the rows the hub
        reads per poll), plus any slot's job that closed since (a Builder held after its PR merged): one GET each.
        A hub older than v3.19 answers 422 to open=1: the full list, and not asked again.
        v3.33: each poll sends the smallest stored progress cursor and gets only the new progress entries; every job
        handed on still carries its full progress log, merged from the stored entries (progress.py)."""
        jobs, sent = progress.list_jobs(self.hub, self, progress.since(self.progress) if self.progress_ok else None,
                                        self.log)
        pairs = [(j, sent) for j in jobs]
        if self.open_ok:
            listed = {str(j.get("id")) for j in jobs if isinstance(j, dict)}
            for jid, sl in list(self.slots.items()):
                if jid not in listed and isinstance(sl, dict) and sl.get("role") == "builder":
                    own = None if sent is None else progress.cursor(self.progress.get(jid)) or 0
                    pairs.append((self.hub.job(jid, progress_since=own), own))
        return self._absorb(pairs)

    def _absorb(self, pairs):
        """v3.33: sets each job's progress to its full merged log and keeps the cursors of the listed and slot jobs."""
        keep = {jid: r for jid, r in self.progress.items() if jid in self.slots}
        out = []
        for j, sent in pairs:
            if not isinstance(j, dict):
                continue
            out.append(j)
            if sent is None:
                continue
            jid = str(j.get("id"))
            entries, cur = progress.merged(self.hub, j, self.progress.get(jid), sent)
            if cur is not None:
                j["progress"] = entries
                keep[jid] = {"cursor": cur, "entries": entries}
        self.progress = keep
        return out

    def _poll(self, now):
        self._check_usage(now)
        self._commands(now)
        self._retry(now)
        self._main_poll(now)
        self._connections(now)
        try:
            jobs = self._changed_jobs(now)
        except HubError as e:
            if e.quota:
                self.next_poll = now + e.quota_wait(now)
                self.log(quota_line(self.next_poll - now))
                return
            # Backoff: a hub failing with a 5xx must not be hit every 30 s.
            self.fails = getattr(self, "fails", 0) + 1
            self.next_poll = now + min(300, self.poll * 2 ** min(self.fails, 4))
            self.log("cannot list jobs: %s (next poll in %ds)" % (e, self.next_poll - now))
            return
        self.fails = 0
        if self.listed_at == now:
            self._pm_read_messages()
        for j in jobs or []:
            if isinstance(j, dict) and str(j.get("id")) in self.slots:
                self.jobs[str(j["id"])] = j
        self._login_ask()
        self.on_poll(jobs or [], now)
        self._merge_update(now)
        if self.paused:
            return
        if not self.login_hold:
            self._resume_paused(now)
            self._resume_signed_in(now)
        self._resume_waiting(now)
        claimed = None if self.login_hold else self._start_queued(now)
        if self.paused:
            return
        self._audit_poll(jobs or [], now)
        if self.login_hold:
            return
        acts = dict(plan(jobs, self.lane))
        if claimed:
            acts.pop(claimed["id"], None)
        self.unclaimed = {k: v for k, v in self.unclaimed.items() if acts.get(k) == "builder"}
        hold = self._hold_builders(now)
        for stage, role in (("qualifying", "qualifier"), ("approved", "builder")):
            if role not in acts.values():
                continue
            if role == "qualifier" and len(self._of("qualifier", "running")) >= QUALIFIERS:
                continue
            if role == "builder" and (hold or self.near):
                self._unclaimed(acts, "update pending (%s)" % self.hold_why if hold else "usage near the limit")
                continue
            agent, exclude = None, ()
            room = role == "builder" and self._build_room()
            if role == "builder" and (self._claim_full() or not room):
                busy = self._busy_repos()
                skip = busy.union(*(self._slot_repos(j, self.slots[j]) for j in self._of("builder", "queued")))
                if room and self.repo_claim_ok and busy and len(skip) <= 60:
                    if not any(acts.get(j.get("id")) == "builder" and not skip & set(self._repos(j))
                               for j in jobs if isinstance(j, dict)):
                        self._unclaimed(acts, "every listed approved job is on a repo with no room here")
                        continue
                    exclude = sorted(skip)
                elif not self.agent_claim_ok or not any(
                        acts.get(j.get("id")) == "builder" and agents.agent_name("builder", j) == LOCAL
                        for j in jobs if isinstance(j, dict)):
                    self._unclaimed(acts, "the held queue is full" if room else "all build slots are busy")
                    continue
                else:
                    agent = LOCAL
            job = self._claim(stage, role, now, agent, exclude)
            if self.paused:
                return
            if job is None and role == "builder":
                self._unclaimed(acts, "the hub's claim gave no job")

    def _claim(self, stage, role, now, agent=None, exclude=(), ahead_of=None):
        """Claim one job and start it, or hold it when it has no room. ahead_of: a held job's id; the claimed job is
        held too unless it is more urgent. Returns the job, None when the hub had none, False when the claim failed or
        stopped all claims (self.paused)."""
        try:
            job = self.hub.claim_stage(stage, exclude_projects=self._projects_capped(now), agent=agent,
                                       exclude_repos=exclude)
        except HubError as e:
            self.log("claim %s failed: %s" % (stage, e))
            return False
        if not job:
            return None
        jid = str(job.get("id"))
        yields = ahead_of is not None and priority(job) >= priority(self.jobs.get(ahead_of))
        if jid in self.slots:  # our lease lapsed and the hub handed the job out again: one agent per job
            self._drop(jid, "claimed again after the lease lapsed", now)
        if job.get("lane") not in (None, self.lane):
            self.paused = "the hub gave job %s of lane %s to this %s device" % (jid, job.get("lane"), self.lane)
            self.log("lane mismatch: %s; claims stopped, check the device registration" % self.paused)
            return False
        self.jobs[jid] = job
        local = role == "builder" and agents.agent_name("builder", job) == LOCAL
        if agent and not local:
            self.agent_claim_ok = False
            self.log("the hub ignores the claim agent filter (before v3.83): local-builders wait for a build slot")
        if set(exclude) & set(self._repos(job)):
            self.repo_claim_ok = False
            self.log("the hub ignores the claim exclude_repos filter (before v3.86): claims stop while the held "
                     "queue is full")
        if (role == "builder" and not local and not agents.builder_gap(job)
                and (agent or yields or not self._repo_room(jid, self._repos(job), self._branch(jid, job)))):
            self._queue(jid, job, now)
        else:
            self.start_stage(jid, role, job, now)
        return job

    def _unclaimed(self, acts, why):
        for jid, act in acts.items():
            if act == "builder" and self.unclaimed.get(jid) != why:
                self.unclaimed[jid] = why
                self.log("job %s: approved, not claimed: %s" % (jid, why))

    def _stale_helpmee(self, jid, j, f):
        """A helpmee older than the job's newest progress entry: ask the hub once to clear it (v3.85: the hub clears
        it only when a job state change came after it). True when it was cleared."""
        key = "stale-helpmee:%s" % f.get("id")
        if self.tries.get(key) or not any(str(p.get("at")) > str(f.get("set_at")) for p in j.get("progress") or []
                                          if isinstance(p, dict)):
            return False
        self.tries[key] = 1
        try:
            self.hub.clear_flag(jid, "helpmee")
        except HubError as e:
            self.log("job %s: HELPMEE %s not stale per the hub (%s); left for the owner" % (jid, f.get("id"), e))
            return False
        text = 'recovery: HELPMEE "%s" is stale (job moved on to %s); cleared' % (f.get("reason"), j.get("state"))
        self.log("job %s: %s" % (jid, text))
        try:
            self.hub.progress(jid, text)
        except HubError as e:
            self.log("job %s: recovery note not posted: %s" % (jid, e))
        return True

    def on_poll(self, jobs, now):
        self._restarts(now)
        self._scribe_projects(now)
        self._scribe_start(now)
        self._manager_start(now)
        self._check_poll(jobs, now)
        self.pm_seen = set()
        self._pm_jobs(jobs, now)
        self._pm_messages(now)
        self._efficiency(jobs, now)
        for j in jobs:  # a held job the webhook (or a queued complete) marked done
            jid = str(j.get("id")) if isinstance(j, dict) else None
            if jid in self.slots and j.get("state") == "done" and self.slots[jid].get("role") == "builder":
                self._merged(jid, j, now)
        listed = {str(j.get("id")) for j in jobs if isinstance(j, dict)}
        for jid in [k for k in self.qsteven if k not in listed]:
            del self.qsteven[jid]
        for j in jobs:
            if not isinstance(j, dict) or j.get("lane") not in (None, self.lane) or j.get("flow") != "v3":
                continue
            if update_notice(j):
                continue
            jid = str(j.get("id"))
            helpmee = _active(j, "helpmee")
            if self._login_own(helpmee):
                self._login_leftover(jid, j, helpmee)
                helpmee = None
            if helpmee and ((jid not in self.slots and j.get("lease_expires_at")) or self._stale_helpmee(jid, j, helpmee)):
                helpmee = None
            if j.get("state") == "done":
                continue
            if _active(j, "question") and jid in self.slots:  # Steven runs where the Builder's slot is
                self._steven(jid, j, now)
            # the PM, then Steven, answers the Qualifier's questions on the device whose Qualifier asked
            if jid in self.qsteven and not self.login_hold:
                if j.get("state") == "needs_answers" and (not agents.is_plan(j) or agents.pm_questions(j)):
                    self._qualifier_steven(jid, j, now)
                else:
                    del self.qsteven[jid]
            if helpmee:
                self._manager_first(jid, j, "helpmee", helpmee.get("id"), helpmee.get("reason"), now)
            for kind in ("stalled", "devops"):
                f = _active(j, kind)
                # an approved job is in no slot; a lease left from a lost claim must not hide its flag from every device
                if f and (jid in self.slots or not j.get("lease_expires_at") or j.get("state") == "approved"):
                    if update_job_device(j) not in (None, self.device):
                        break  # another device's update failure: only that device can repair it
                    self._devops(jid, j, f, now)
                    break
        self._pm_start(now)
        if self.gh is not None:
            try:
                self._fast_fix_pass(now)
            except Exception as e:
                self.log("fast fixes: the pass failed: %r" % e)
            for j in jobs:
                try:
                    self._plan_legacy_merge(j, now)
                    if self._merge_check(j, now) or self._qa_job(j, now) or self._partial_recover(j, now):
                        continue
                    self._ci_job(j, now)
                except Exception as e:  # a gh or hub hiccup must not stop the queue
                    self.log("job %s: CI check failed: %r" % (j.get("id") if isinstance(j, dict) else "?", e))
            try:
                self._done_open_prs(now)
            except Exception as e:
                self.log("unfinished PRs of done jobs: the pass failed: %r" % e)
        for j in jobs:
            try:
                if isinstance(j, dict):
                    self._flag_cleared(j, now)
            except Exception as e:  # a gh or hub hiccup must not stop the queue
                self.log("job %s: flag-cleared check failed: %r" % (j.get("id"), e))
        self._unpark(jobs, now)


def main(env=None, out=None, dry=False):
    """`opsctl listen`: the loop until SIGTERM or Ctrl-C. Agents keep running when it stops."""
    import signal
    from opsctl import ci, claude, config, instance, settings
    from opsctl.state import acquire_lock
    from opsctl.device import device_name
    from opsctl.hub import CliHub
    from opsctl.outbox import Outbox
    from opsctl.proc import ProcLauncher
    from opsctl.usage import Usage
    env = dict(os.environ if env is None else env)
    out = out or sys.stdout
    try:
        conf = settings.load(env)
    except settings.SettingsError as e:
        out.write("opsctl listen: %s\n" % e)
        return 1
    if conf["lane"] not in settings.LANES:
        out.write("opsctl listen: set the device's lane first (settings.json \"lane\": personal, work or hub)\n")
        return 1
    sd = config.state_dir(env)
    token = claude.take_token(env)  # from here on only claude children see it
    if dry:
        return dry_run(CliHub(cli=config.hub_cli(env), env=env), conf["lane"], out)
    lock = acquire_lock(sd)
    if lock is None:
        out.write("opsctl listen: another opsctl is using %s\n" % sd)
        return 1
    import subprocess
    from opsctl import revision
    revision.record(sd, config.HERE, os.getpid(), time.time(),  # setup and update compare it with HEAD
                    lambda argv, **kw: subprocess.run(argv, env=env, **kw))  # env: without the oauth token
    hub = CliHub(cli=config.hub_cli(env), env=env, outbox=Outbox(os.path.join(sd, "outbox")))
    from opsctl import attachments, workspace
    from opsctl.accounts import GitHub
    child = claude.with_oauth_token(env, token=token)
    prep = workspace.Preparer(work_root=workspace.work_root(env, conf), legacy_root=workspace.legacy_root(env), state_dir=sd,
                              env=env, github=GitHub(conf["github"], env),  # git and gh never see the oauth token
                              lane=conf["lane"],
                              attach=attachments.Fetcher(env, conf, hub=hub, log=lambda m: out.write("opsctl listen: %s\n" % m)))
    lim, scope = settings.limits(conf), conf["agent_limits"]
    warn = lambda m: (out.write("opsctl listen: %s\n" % m), out.flush())  # noqa: E731
    gh = ci.Gh(GitHub(conf["github"], env), env)
    L = Listener(hub, ProcLauncher(config.logs_dir(sd), limits=lim, scope=scope, log=warn), sd, conf["lane"], child, prep,
                 usage=Usage(sd, logs_dir=config.logs_dir(sd)), threshold=conf["usage_threshold_pct"],
                 device=device_name(env), systemctl=_systemctl, max_builds=conf["max_builds"],
                 max_builds_per_repo=conf["max_builds_per_repo"],
                 owner=conf["github"]["default"], ci_attempts=conf["ci_fix_attempts"], qa_kevin=conf["qa_kevin"],
                 gh=gh, poll_git=poll_git(gh.env_for, env), siblings=instance.sibling_state_dirs(env), connections=True,
                 taskmaster=True, standing_board_pm=conf["standing_board_pm"])
    import threading
    from opsctl import console
    say = lambda m: (out.write("opsctl listen: console: %s\n" % m), out.flush())  # noqa: E731
    console_stop = threading.Event()  # the lane console: its own thread, polls every 2 s (docs/design.md)
    console.start(console.build(env, conf["lane"], sd, child, near=lambda: L.near, log=say, limits=lim,
                                scope=scope, conf=conf), console_stop, log=say)
    stop = []
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: (stop.append(1), console_stop.set()))
    out.write("opsctl listen: lane %s, state %s\n" % (conf["lane"], sd))
    out.flush()
    while not stop:
        try:
            L.tick(time.time())
        except Exception as e:  # one bad tick must not stop the queue; the state file keeps the slots
            out.write("opsctl listen: tick failed: %r\n" % e)
            out.flush()
        time.sleep(1)
    return 0
