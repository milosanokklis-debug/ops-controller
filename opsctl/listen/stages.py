"""Starting, reaping, parking and relaunching a job's Qualifier or Builder."""
import os
import re

from opsctl import agents, managed, qa, runs, usage, workspace
from opsctl.hub import HubError
from opsctl.listen.common import (AFTER_MERGE_NOTE, AUTO_NOTE, AUTO_RESUMES, AUX_MAX, CI_EVERY, CI_HOLD, CLEARED_FLAGS,
                                  CLEARED_NOTE, ENDED, PARK_EVERY, PARKABLE, UNPARKED_NOTE, _add_dirs, _open_questions)
from opsctl.listen.qualifier_chat import owner_section
from opsctl.updater import _read_json

RETRY_RESUME = 300  # a resume after the usage limit that failed to launch is tried again this much later
FRESH = ("This is a fresh session: your earlier session is not resumed; the answers, progress log and any stored "
         "handoff below are what you have.")
FROM_TABLE = ", role table"


def _answered(job):
    return [q for q in job.get("questions") or [] if q.get("answer") is not None]


class StagesMixin:
    """Methods of Listener (opsctl/listener.py); no __init__, no state of its own."""

    def _fresh_qualifier(self, jid, job, now, note=None, model=None, fail_job=True, source=None):
        """A later Qualifier stage: a new session seeded from the job (its prompt holds the answers, progress and
        stored handoff); resuming would replay the whole earlier history."""
        extra = "## Why you are running again (from the listener)\n%s" % "\n".join(x for x in (note, FRESH) if x)
        if agents.is_plan(job):
            extra = "\n\n".join(x for x in (extra, self._chat_seed(jid, job)) if x)
        text = agents.prompt("qualifier", job, extra=extra, env=self.env, **source or {})
        return self.launch(jid, "qualifier", job, now, text=text, model=model, fail_job=fail_job, source=source)

    def _relaunch(self, jid, s, job, now, answered=(), note=None, fail_job=True):
        """Resume the slot's session when it exists here, else start a fresh one from the progress log and branch.
        The Qualifier always starts fresh. A session started from the role table goes on from it, whatever the project's
        mode or the table says now; only a Qualifier's job that moved to another board starts as that board's.
        fail_job: a failed launch completes the job failed (see launch)."""
        role, sid = s["role"], s.get("session_id")
        source = {k: True for k in ("managed", "table") if s.get(k)}
        if role == "qualifier" and s.get("project", job.get("project_id")) != job.get("project_id"):
            try:
                source = {"managed": True} if self._in_managed(role, job, now) else {}
            except HubError as e:
                self.log("job %s: moved to project %s, which cannot be read: not started yet: %s" % (jid, job["project_id"], e))
                return
        extra = ("## Why you are running again (from the listener)\n%s" % note) if note else None
        seen = list(s.get("seen_q") or []) + [q.get("id") for q in answered]
        if role == "qualifier":
            h = self._fresh_qualifier(jid, job, now, note=note, model=s.get("model"), fail_job=fail_job,
                                      source=source)
        elif sid and self.session_exists(s.get("cwd"), sid):
            text = agents.resume_prompt(role, job, answered=answered, extra=extra, qa=self._qa_said(job, now), env=self.env,
                                        **source)
            h = self.launch(jid, role, job, now, resume=sid, text=text, fail_job=fail_job, source=source)
        else:
            more = agents.resume_prompt(role, job, answered=_answered(job), extra=extra,
                                        qa=self._qa_said(job, now), env=self.env, **source)
            h = self.launch(jid, role, job, now, text=agents.prompt(role, job, extra=more, env=self.env,
                                                                    qa=self._qa_said(job, now), **source),
                            fail_job=fail_job, source=source)
        if h is not None:
            self.slots[jid]["seen_q"] = sorted(set(seen) | set(self.slots[jid].get("seen_q") or []))

    def _run_row(self, role, jid, log, started, ended=None, killed=False, agent=None, resumed=False):
        """Tell the hub about a run (v3.18, counts only), and return that row. Never raises; no log path, no row. agent: the one the run's
        record keeps from its start; without it the job's, or the role's default when the job is not known."""
        body = None
        try:
            if not agent and role in agents.ROLES:
                agent = agents.agent_name(role, self.jobs.get(jid))
            body = runs.run_report(role, jid, log, started, ended, None, killed, agent=agent, resumed=resumed)
            if body is not None and self.hub.post_run(body) is False:
                self.log("job %s: run row for the %s refused by the hub (an old hub has no /runs)" % (jid, role))
        except Exception as e:  # noqa: BLE001  # a report must never stop the poll
            self.log("job %s: run row not sent: %r" % (jid, e))
        return body

    def _reap(self, now):
        for k, h in list(self.aux_handles.items()):
            a = self.aux.get(k) or {}
            killed = False
            if h.poll() is None and now - (a.get("started_at") or now) > AUX_MAX:
                self.log("job %s: %s ran over %d min; killed" % (a.get("job_id"), a.get("role"), AUX_MAX // 60))
                h.kill()
                killed = True
                if a.get("role") == "devops":
                    self.tries[a.get("flag_key", a["key"]) + ":killed"] = 1
            if h.poll() is not None:
                del self.aux_handles[k]
                a = self.aux.pop(k, {})
                row = self._run_row(a.get("role"), a.get("job_id"), a.get("log"), a.get("started_at"), now, killed, a.get("agent"))
                self.log("job %s: %s ended" % (a.get("job_id"), a.get("role")))
                stopped = not killed and (self._limit_hit(a.get("log"), now)
                                          or self._login_hit(a.get("job_id"), a.get("role"), a.get("log"), now))
                if stopped:
                    self._try_back(a)
                if a.get("role") == "pm":
                    self._pm_ended(a, row, killed, stopped, now)
        for jid, h in list(self.handles.items()):
            rc = h.poll()
            if rc is None:
                continue
            del self.handles[jid]
            s = self.slots.get(jid)
            if s is None:
                continue
            self._run_row(s.get("role"), jid, s.get("log"), s.get("started_at"), now, rc < 0, s.get("agent"),
                          s.get("resumed", False))
            if s.get("managed") and s.get("role") == "builder":
                self._memory_note(jid, h.memory_note())
            self._ended(jid, s, rc, now)

    def _memory_note(self, jid, note):
        if not note:
            return
        self.log("job %s: Builder %s" % (jid, note))
        try:
            self.hub.progress(jid, "Builder " + note)
        except HubError as e:
            self.log("job %s: memory note not posted: %s" % (jid, e))

    def _try_back(self, a):
        """The usage limit or the Claude login stopped the aux run: its try comes back, the trigger runs it again."""
        if a.get("key") in self.tries:
            self.tries[a["key"]] -= 1
        if a.get("role") == "pm":
            self._pm_count(a, -1)
            self.pm_q.get(a.get("key"), {}).pop("ran", None)

    def _fresh(self, jid):
        """The job (GET /jobs/:id), None when the hub does not know it, False when unknown (a hub error or a reply
        that is not a job): a hiccup never drops a slot. Not the full list: job b51dc48b was dropped as "gone" when
        that list came back cut."""
        try:
            j = self.hub.job(jid)
        except HubError as e:
            self.log("cannot read job %s: %s" % (jid, e))
            return False
        if j is None:
            return None
        if not isinstance(j, dict) or str(j.get("id")) != jid:
            self.log("cannot read job %s: the hub sent %s" % (jid, type(j).__name__))
            return False
        self.jobs[jid] = j
        return j

    def _qualifier_asked(self, jid, s, job, now):
        """This device's Qualifier asked the owner (job needs_answers): the PM or Steven may answer first, from here
        (_qualifier_steven; on a PLAN job only the PM, and only his two questions)."""
        if s.get("role") == "qualifier" and isinstance(job, dict) and job.get("state") == "needs_answers":
            self.qsteven[jid] = {"questions": [q.get("id") for q in _open_questions(job)
                                               if q.get("audience") == "owner"], "at": now}

    def _ended(self, jid, s, rc, now):
        self.after_merge_wait.pop(jid, None)
        login = self._login_hit(jid, s["role"], s.get("log"), now)
        job = self._fresh(jid)
        known = job is not False
        if job is False:
            job = dict(self.jobs.get(jid) or {}, state="building")
        st = (job or {}).get("state")
        if st == "done" and s.get("role") == "builder":
            self._queue_merge(jid, job, now)  # the Builder merged and ran `opsctl job done` itself
        self._qualifier_asked(jid, s, job, now)
        if job is None or st in ENDED + ("needs_answers", "awaiting_approval", "approved", "draft"):
            self.slots.pop(jid, None)
            self.log("job %s: %s ended, job %s" % (jid, s["role"], st or "gone"))
            return
        if _open_questions(job):
            s.update(state="waiting", waiting_since=now)
            self.log("job %s: %s waits for an answer" % (jid, s["role"]))
            return
        if s.get("role") == "builder":
            self._queue_ended_merge(jid, job, now)
        if s.get("role") == "builder" and rc == 0 and st == "building" and self._builder_exit_done(jid, job, now):
            return
        resume_at = self._limit_hit(s.get("log"), now)
        if self._take_park(jid, s, st, now):
            return
        if resume_at:
            self._pause(jid, s, resume_at, now)
            return
        if login:
            s.update(state="login", login_at=now, resume_at=0, why="stopped on the expired Claude login")
            self.log("job %s: %s waits for a Claude sign-in" % (jid, s["role"]))
            return
        if known and self._auto_resume(jid, s, job, rc, now):
            return
        todo = st == "review" and s.get("role") == "builder" and qa.pending(job)
        why = ("its QA Kevin request for %s@%s pending" % (todo[0][0], todo[0][1][:12])) if todo else "the job still %s" % st
        s.update(state="dead", dead_at=now, why="exited (rc %s) with %s" % (rc, why))
        if s.get("role") == "builder":
            self._mark_flagged(s, job)
        self.log("job %s: %s %s; slot dead, %s" % (jid, s["role"], s["why"],
                                                   "waiting for QA Kevin" if todo else "waiting for the watchdog and Devops"))

    def _take_parks(self, now):
        for jid, s in self.slots.items():
            if s.get("state") in PARKABLE:
                self._take_park(jid, s, (self.jobs.get(jid) or {}).get("state", "building"), now)

    def _take_park(self, jid, s, job_state, now):
        """Park the slot when `opsctl job park` left a request for it (_unpark ends it). No agent runs in the slot.
        The request is dropped when the job is no longer building. True when the slot is parked now."""
        path = os.path.join(self.state_dir, "requests", "%s.json" % jid)
        rq = _read_json(path)
        if s.get("role") != "builder" or rq.get("kind") != "park":
            return False
        os.remove(path)
        if job_state != "building":
            self.log("job %s: park request dropped, the job is %s" % (jid, job_state))
            return False
        if s.get("state") == "usage":
            self._clear_usage(jid, s)
        for k in ("flagged", "flag_cleared", "unparked", "merge_held", "merge_unread"):
            s.pop(k, None)
        s.update(state="parked", parked_on=str(rq.get("until_job")), dead_at=None,
                 why="parked until job %s ends: %s" % (rq.get("until_job"), rq.get("note")))
        self.park_next.pop(jid, None)
        self.log("job %s: Builder %s" % (jid, s["why"]))
        return True

    def _clear_usage(self, jid, s):
        """Clear the usage flag of a slot being parked: left up, it would hold the Builder back later. A failure that
        may pass is tried again at each poll (_unpark); a hub without that flag refuses it for good."""
        s.pop("usage_flag", None)
        try:
            self.hub.clear_flag(jid, "usage")
        except HubError as e:
            self.log("job %s: usage flag not cleared: %s" % (jid, e))
            if e.status in (None, 429) or e.status >= 500:
                s["usage_flag"] = True

    def _unpark(self, jobs, now):
        """A parked slot whose other job has ended turns to `resume` (lease.after_renew launches it), unless someone
        else is on its own job. The poll list answers for free; a job it does not show is read once per PARK_EVERY."""
        listed = {str(j.get("id")): j for j in jobs if isinstance(j, dict)}
        for jid, s in self.slots.items():
            if s.get("state") == "parked" and s.get("usage_flag"):
                self._clear_usage(jid, s)
                continue
            if s.get("state") != "parked" or self._someone_on_it(jid, listed.get(jid) or self.jobs.get(jid) or {}):
                continue
            on = s["parked_on"]
            other = listed.get(on)
            if other is None:
                if self.park_next.get(jid, 0) > now:
                    continue
                self.park_next[jid] = now + PARK_EVERY
                other = self._fresh(on)
                if other is False:
                    continue
            ended = other.get("state") if other else "gone"
            if other and ended not in ENDED:
                continue
            s.update(state="resume", auto_resumes=0, unparked=[on, ended], why="job %s is %s" % (on, ended))
            self.log("job %s: Builder resumed once a build slot is free: %s" % (jid, s["why"]))

    def _auto_resume(self, jid, s, job, rc, now):
        """A Builder that exited rc 0 with its work unfinished is resumed in its session, at most AUTO_RESUMES times
        in a row; without build room, or while its merge waits for the update pass (not counted), its slot waits in
        `resume` (lease.after_renew resumes it). True for each."""
        if s.get("role") != "builder" or rc != 0:
            return False
        todo = self._unfinished(jid, job, now)
        if todo is None and self._merge_held(jid, job, now):
            s.update(state="resume", merge_held=True, why="its merge waits for the update pass")
            self.log("job %s: Builder not resumed yet: %s" % (jid, s["why"]))
            return True
        if not todo:
            return False
        n = s.get("auto_resumes") or 0
        if n >= AUTO_RESUMES:
            self._stalled(jid, job, n + 1, self._after_merge_due(jid, job, now))
            return False
        if self._resume_held(jid, now):
            s.update(state="resume", auto_resumes=n + 1, why="exited rc 0 with the job still %s" % job.get("state"))
            self.log("job %s: Builder %s; resumed once a build slot is free" % (jid, s["why"]))
            return True
        return self._resume_unfinished(jid, s, job, now, n + 1)

    def _stalled(self, jid, job, times, due):
        last = [p.get("text") for p in job.get("progress") or [] if isinstance(p, dict) and p.get("text")]
        what = ("exited %d times with after-merge items not proven: %s" % (times, ", ".join(due)) if due
                else "exited rc 0 %d times with the job still %s" % (times, job.get("state")))
        reason = ("Builder %s (auto-resume cap reached): last progress: %s" % (what, last[-1] if last else "none"))[:2000]
        self.log("job %s: %s" % (jid, reason))
        for call in (lambda: self.hub.set_flag(jid, "stalled", reason), lambda: self.hub.progress(jid, reason)):
            try:
                call()
            except HubError as e:
                self.log("job %s: stalled flag not posted: %s" % (jid, e))

    def _unfinished(self, jid, job, now):
        """The job's next move is its Builder's, and no flag says someone else is on it: building, or review with a
        PR neither merged nor dropped (gh read it), no QA Kevin request pending and no auto-merge armed (the listener
        sees that merge itself), or with every PR merged and an after-merge item not proven. None: not known yet, or the
        merge still waits for its update pass."""
        if self._flag_up(job, CI_HOLD + ("usage",)):
            return False
        if job.get("state") == "building":
            return None if self._merge_held(jid, job, now) else True
        if job.get("state") != "review" or (qa.pending(job) and self._qa_why(job, now)):
            return False
        seen = self._branch_prs(jid, job, now)
        if seen and all(m for _, m, _, _ in seen):
            open_ = self._after_merge_open(jid, job, now)
            return None if open_ is None or (open_ and self._merge_held(jid, job, now)) else bool(open_)
        if seen is None:
            return None if self._merge_held(jid, job, now) else False
        if not seen and self._all_dropped(job, now):
            return False
        return not any((self._read_pr(jid, pr, now) or {}).get("auto_merge") for pr in self._job_prs(job, now))

    def _mark_flagged(self, s, job):
        """Mark a dead Builder slot whose job has a devops or helpmee flag up; True while it has one."""
        if not self._flag_up(job, CLEARED_FLAGS):
            return False
        s["flagged"] = True
        return True

    def _flag_cleared(self, j, now):
        """A marked dead Builder slot whose flag is gone, with nobody else on the job, turns to `resume`
        (lease.after_renew launches it). At most one GET /jobs/:id per CI_EVERY for each such slot."""
        jid = str(j.get("id"))
        s = self.slots.get(jid)
        if not s or s.get("role") != "builder" or s.get("state") != "dead" or self._mark_flagged(s, j):
            return
        if not s.get("flagged") or self.resume_next.get(jid, 0) > now or _open_questions(j) or self._someone_on_it(jid, j):
            return
        self.resume_next[jid] = now + CI_EVERY
        job = self._fresh(jid)
        if not isinstance(job, dict) or self._cleared_held(jid, job, now):
            return
        del s["flagged"]
        s.update(state="resume", auto_resumes=0, flag_cleared=True, why="its devops or helpmee flag was cleared")
        self.log("job %s: Builder resumed once a build slot is free: %s" % (jid, s["why"]))

    def _cleared_held(self, jid, job, now):
        """A cleared-flag resume must wait: a question, someone else on the job, no work left for the Builder, or in
        review a PR that is the CI watch's. Work not known yet waits in `resume` (lease.after_renew)."""
        return bool(_open_questions(job) or self._someone_on_it(jid, job) or self._unfinished(jid, job, now) is False
                    or (job.get("state") == "review" and self._ci_owns(jid, job, now)))

    def _resume_unfinished(self, jid, s, job, now, n, answered=()):
        """Relaunch the slot's session with AUTO_NOTE, UNPARKED_NOTE after a park, CLEARED_NOTE after a cleared flag,
        and AFTER_MERGE_NOTE when after-merge items are due; n: this resume's number, kept on the new slot."""
        cleared, unparked = s.get("flag_cleared"), s.get("unparked")
        due = ", ".join(self._after_merge_due(jid, job, now) or [])
        notes = [UNPARKED_NOTE % tuple(unparked)] if unparked else []
        notes += [CLEARED_NOTE] * bool(cleared) + [AFTER_MERGE_NOTE % due] * bool(due)
        note = "\n".join(notes) or AUTO_NOTE
        self._relaunch(jid, s, job, now, answered=answered, note=note, fail_job=False)
        new = self.slots.get(jid)
        if new is s or (new or {}).get("state") != "running":
            return False
        new["auto_resumes"] = n
        try:
            self.hub.progress(jid, "builder unparked by the listener: job %s is %s" % tuple(unparked) if unparked
                              else "builder resumed by the listener: its devops or helpmee flag was cleared" if cleared
                              else "builder auto-resumed by the listener (%d/%d): %s"
                              % (n, AUTO_RESUMES, "merged, after-merge items not proven: %s" % due if due
                                 else "exited rc 0 with the job still %s" % job.get("state")))
        except HubError as e:
            self.log("job %s: auto-resume note not posted: %s" % (jid, e))
        return True

    def _limit_hit(self, log, now):
        """When the run whose log is at log stopped on the Claude usage limit: records the hit here and on the hub
        (the hub emails the owner once per lane per period) and returns when the run may continue; else None.
        Until then (usage_until) no Steven, Devops or QA Kevin starts."""
        hit, reset = usage.limit_hit(log, now) if log else (False, None)
        if not hit:
            return None
        resume_at = usage.resume_at(reset, now)
        if self.usage is not None:
            try:
                self.usage.record_hit(resume_at - usage.RESUME_AFTER, now)
            except Exception as e:  # noqa: BLE001  # an unwritable usage file must not lose the pause
                self.log("usage hit not recorded: %r" % e)
        self.usage_until = max(self.usage_until, resume_at)
        try:
            if not self.hub.set_usage("near_limit", max(1, min(1440, -(-(resume_at - now) // 60))), hit=True):
                self.log("usage hit refused by the hub")
        except HubError as e:
            self.log("usage hit not sent: %s" % e)
        return resume_at

    def _pause(self, jid, s, resume_at, now):
        """The slot waits for the limit to reset: lease renewed, never completed failed, resumed by _resume_paused."""
        about = usage.utc(resume_at)
        s.update(state="usage", resume_at=resume_at, why="stopped on the Claude usage limit")
        self.log("job %s: %s paused for the usage limit until %s" % (jid, s["role"], about))
        for call in (lambda: self.hub.set_flag(jid, "usage", "Claude usage limit; resumes about %s" % about),
                     lambda: self.hub.progress(jid, "%s paused for the Claude usage limit; continues about %s"
                                               % (s["role"], about))):
            try:
                call()
            except HubError as e:  # an older hub has no usage flag: the pause still works here
                self.log("job %s: usage pause not posted: %s" % (jid, e))

    def _resume_paused(self, now):
        """Slots paused for the usage limit whose resume time passed continue their session, by priority, then oldest
        first, ahead of queued and new work and whatever the usage threshold says. A Builder still needs build room."""
        due = [j for j, s in self.slots.items() if s.get("state") == "usage" and now >= (s.get("resume_at") or 0)]
        for jid in self._by_priority(due, "resume_at"):
            s = self.slots[jid]
            if s.get("role") == "builder" and not self._build_room(jid):
                continue
            if not self._go_on(jid, s, now, "the usage limit", "The Claude usage limit reset; continue exactly where you stopped."):
                continue
            for call in (lambda: self.hub.clear_flag(jid, "usage"),
                         lambda: self.hub.progress(jid, "%s resumed after the usage limit" % s["role"])):
                try:
                    call()
                except HubError as e:
                    self.log("job %s: usage resume not posted: %s" % (jid, e))

    def _go_on(self, jid, s, now, after, note):
        """Relaunch a slot that stopped on the usage limit or the Claude login (after). False when it does not run: the
        hub did not answer (next poll), or the launch failed (tried again RETRY_RESUME later)."""
        job = self._fresh(jid)
        if job is None:
            self._drop(jid, "paused job is gone", now)
        if not job:
            return False
        self._relaunch(jid, s, job, now, note=note, fail_job=False)
        if (self.slots.get(jid) or {}).get("state") == "running":
            return True
        s["resume_at"] = now + RETRY_RESUME
        self.log("job %s: resume after %s failed; next try %s" % (jid, after, usage.utc(s["resume_at"])))
        return False

    def _refuse_builder(self, jid, job, gap):
        """A job at the builder stage without a valid agent and tier, or a main repo, is not started: Devops gets it."""
        self._flag_devops(jid, job, "Builder not started: the job has %s. Re-qualify it."
                          % gap)

    def _flag_devops(self, jid, job, reason):
        """One devops flag and note per job and reason; the job is not failed. False when the hub did not take the flag."""
        if any(f.get("kind") == "devops" and f.get("cleared_at") is None and f.get("reason") == reason
               for f in job.get("flags") or []) or (jid, reason) in self.refused:
            return True  # already said; the lease lapsing hands the job out again
        self.refused.add((jid, reason))
        self.log("job %s: %s" % (jid, reason))
        landed = []
        for call in (lambda: self.hub.set_flag(jid, "devops", reason),  # first: the flag stops a repeat of the note
                     lambda: self.hub.progress(jid, reason)):
            try:
                call()
                landed.append(True)
            except HubError as e:
                landed.append(False)
                self.log("job %s: could not post the refusal: %s" % (jid, e))
        return landed[0]

    def launch(self, jid, role, job, now, resume=None, text=None, model=None, fail_job=True, source=None):
        """model: the one the resumed session started with; None = agents.model_for (the Qualifier's pre-check).
        fail_job False: a failure only logs (a usage pause tries again later) instead of completing the job failed.
        source: {"managed": True} or {"table": True} for a session that runs from the role table (agents.table_entry),
        kept in its slot. Nothing starts during a login hold."""
        if self.login_hold:
            return None
        source = source or {}
        try:
            cwd, overlay = self.prepare(job, role)
        except workspace.CloneMismatch as e:
            self.log("job %s: cannot prepare the workspace: %s" % (jid, e))
            self._flag_devops(jid, job, "workspace: %s" % e)
            return None
        except Exception as e:  # workspace or account trouble: leave a note, let the lease lapse
            self.log("job %s: cannot prepare the workspace: %s" % (jid, e))
            if fail_job:
                self._note_failure(jid, "workspace: %s" % e)
            return None
        sid = resume or self.new_sid()
        if text is None:
            text = agents.prompt(role, job, env=self.env, qa=self._qa_said(job, now), **source)
        plan_q = role == "qualifier" and agents.is_plan(job)
        unread = self._chat_unread(jid, job) if plan_q else []
        if unread:
            text = "%s\n%s\n" % (text.rstrip("\n"), owner_section(unread))
        model = "opus" if plan_q else model or agents.model_for(role, job, **source)
        rule, hooks, board = managed.additions(self, role, job, now, source.get("managed", False), resumed=bool(resume))
        try:
            cmd = agents.command(role, job, cwd=cwd, session_id=None if resume else sid, resume=resume, text=text + rule,
                                 env=self.env, add_dirs=_add_dirs(cwd, overlay), model=model,
                                 state_dir=self.state_dir, qa=self._qa_said(job, now), hooks=hooks, **source)
        except ValueError as e:  # a bad session id or tier from the hub
            self.log("job %s: cannot build the %s command: %s" % (jid, role, e))
            if fail_job:
                self._note_failure(jid, "bad %s command: %s" % (role, e))
            return None
        try:
            env = agents.env(self.env, role, jid, self.state_dir, gh_token=(overlay or {}).get("GH_TOKEN"), job=job)
            env.update({k: v for k, v in (overlay or {}).items() if k != "GH_TOKEN"}, **board)
            h = self.launcher.launch(cmd, env)
        except Exception as e:  # claude missing, bad cwd: say so on the job; the hub retries it
            self.log("job %s: launch of the %s failed: %s" % (jid, role, e))
            if fail_job:
                self._note_failure(jid, "launch of the %s failed: %s" % (role, e))
            return None
        self.handles[jid] = h
        if unread:
            self._chat_read(jid, unread)
        chat = plan_q and self._chat_watch(jid, job, h, (overlay or {}).get("GH_TOKEN"))
        self.slots[jid] = {"job_id": jid, "role": role, "pid": getattr(h, "pid", None), "session_id": sid,
                           "cwd": cwd, "model": model, "state": "running", "started_at": now, "dead_at": None,
                           "resumed": bool(resume), "repos": self._repos(job),
                           "branch": self._branch(jid, job), "agent": agents.agent_name(role, job),
                           "log": getattr(h, "out_path", None), "seen_q": [q.get("id") for q in _answered(job)]}
        if chat:
            self.slots[jid]["chat"] = True
        if role == "qualifier":
            self.slots[jid]["project"] = job.get("project_id")
        self.slots[jid].update(source)
        self._run_row(role, jid, self.slots[jid]["log"], now, agent=self.slots[jid]["agent"])
        try:
            repo = (overlay or {}).get("OPSCTL_REPO")
            self.hub.progress(jid, "%s %s on %s (session %s%s%s)%s" % (role, "resumed" if resume else "started",
                                                                     self.device, sid,
                                                                     ", model %s" % model if role == "qualifier" else "",
                                                                     FROM_TABLE if source.get("table") else "",
                                                                     ", repo %s" % repo if repo else ""),
                              session_ref=sid, branch=(overlay or {}).get("OPSCTL_BRANCH"))
        except HubError as e:
            self.log("job %s: progress not posted: %s" % (jid, e))
        self.log("job %s: %s %s (session %s)" % (jid, role, "resumed" if resume else "started", sid))
        return h

    def _note_failure(self, jid, why):
        try:
            self.hub.complete(jid, "failed", note="%s on %s" % (why, self.device))
        except HubError:
            pass

    def _in_managed(self, role, job, now):
        """True when the job runs its role from the role table because its project is AI-managed; HubError when not known."""
        return bool(agents.table_entry(role, job, managed=True)) and managed.mode(self, job, now) == "managed"

    def start_stage(self, jid, role, job, now):
        """Start the job's stage agent. A role of the role table needs the project's mode: while that cannot be read
        nothing starts and the job is held for the next poll (never held: a Qualifier or a local-builder, whose lease
        lapses, so the hub offers it again)."""
        gap = agents.builder_gap(job) if role == "builder" else None
        if gap:  # only at the stage start: a job already building may be relaunched whatever it was qualified with
            self._refuse_builder(jid, job, gap)
            return None
        try:
            in_managed = self._in_managed(role, job, now)
        except HubError as e:
            self.log("job %s: project %s not read, so its mode is unknown and the %s is not started: %s"
                     % (jid, job["project_id"], role, e))
            if role == "builder" and agents.agent_name(role, job) != "local-builder":
                self._queue(jid, job, now)
            return None
        sid = job.get("session_ref")
        line = sid and self.slots.get(jid) is None and self._resumable(job, role, sid)
        from_table = FROM_TABLE + ")" in line if line else agents.opens(agents.agent_name(role, job), "classic")
        if from_table and (line or not in_managed):
            source = {"table": True}
        else:
            source = {"managed": True} if in_managed else {}
        if line and role == "qualifier":
            m = re.search(r", model (%s)\)" % "|".join(agents.TIERS), line)
            return self._fresh_qualifier(jid, job, now, model=m and m.group(1), source=source)
        if line:
            text = agents.resume_prompt(role, job, answered=_answered(job),
                                        extra=agents.prompt(role, job, env=self.env, qa=self._qa_said(job, now),
                                                            **source),
                                        qa=self._qa_said(job, now), env=self.env, **source)
            return self.launch(jid, role, job, now, resume=sid, text=text, source=source)
        return self.launch(jid, role, job, now, source=source)

    def _resumable(self, job, role, sid):
        """The progress line that says this device's <role> made the session (falsy when none)."""
        for p in reversed(job.get("progress") or []):
            t = p.get("text") or ""
            if sid in t:
                # launch() writes "<role> started|resumed on <device> (session <sid>...)"; match the device exactly,
                # so bob@pc1 never takes alice@pc1's (or "lice@pc1"'s) session
                return (t.startswith(role + " ") and (" on %s (" % self.device) in t
                        and self.session_exists(None, sid) and t)
        return False
