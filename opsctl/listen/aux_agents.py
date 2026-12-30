"""BigBossSteven and Devops runs for a job, HELPMEE escalation, and restart requests (CI and QA Kevin hand-backs
included)."""
import os
import re

from opsctl import agents, browser_gate, direction, managed, owner_path, rules
from opsctl.hub import HubError
from opsctl.jobcli import NOT_ACHIEVED, QA_TEXT_MAX
from opsctl.listen.common import (AUX_MAX, AUX_TRIES, CI_HANDBACK, ESCALATED, ESCALATED_PM, QA_HANDBACK, QA_PASS, _add_dirs,
                                  _open_questions, priority, update_job_device)
from opsctl.updater import _read_json
from opsctl.usage import _num


KILLED_EARLIER = ("## The earlier Devops run was killed\nIt was killed after %d min. Read its progress entries and the PR "
                  "first. If the fix is already pushed, do not redo it: restart the Builder if it is dead (`opsctl job "
                  "restart`), clear the flag and end." % (AUX_MAX // 60))


def _request_age(rq):
    """The request's `at`, its sort key within one priority: oldest first, and one without a number before all."""
    return rq["at"] if _num(rq.get("at")) else 0


class AuxMixin:
    """Methods of Listener (opsctl/listener.py); no __init__, no state of its own."""

    def _aux_running(self, jid, role):
        return "%s:%s" % (jid, role) in self.aux

    def _aux_held(self, board, now):
        """A run stopped on the Claude login or the usage limit: nothing starts before that is over. board (the PM's): it
        has one run at a time."""
        return bool(self.login_hold or now < self.usage_until
                    or board and any(a.get("board") == board for a in self.aux.values()))

    def _launch_aux(self, jid, role, job, now, key, text, check=None, in_managed=False, problem=None):
        """in_managed: the job is in an AI-managed project, where a role of the role table starts from its entry.
        problem: what a PM run is counted on (board_pm._pm_count)."""
        board = agents.board_id(job) if role == "pm" else None
        if self._aux_held(board, now):
            return None
        self.tries[key] = self.tries.get(key, 0) + 1  # a failed prepare or launch counts too, so it ends
        try:
            cwd, overlay = self.prepare(job, role)
        except Exception as e:
            self.launch_error = str(e)
            self.log("job %s: cannot prepare for %s: %s" % (jid, role, e))
            return None
        sid = self.new_sid()
        rule, hooks, board_env = managed.additions(self, role, job, now, key=key)
        cmd = agents.command(role, job, cwd=cwd, session_id=sid, text=text + rule, env=self.env,
                             add_dirs=_add_dirs(cwd, overlay), hooks=hooks, managed=in_managed)
        try:
            env = agents.env(self.env, role, jid, self.state_dir, gh_token=(overlay or {}).get("GH_TOKEN"), check=check)
            env.update({k: v for k, v in (overlay or {}).items() if k != "GH_TOKEN"}, **board_env)
            h = self.launcher.launch(cmd, env)
        except Exception as e:
            self.launch_error = str(e)
            self.log("job %s: launch of %s failed: %s" % (jid, role, e))
            return None
        k = "%s:%s" % (jid, role)
        self.aux[k] = {"job_id": jid, "role": role, "pid": getattr(h, "pid", None), "session_id": sid, "key": key,
                       "started_at": now, "cwd": cwd, "log": getattr(h, "out_path", None),
                       "agent": agents.agent_name(role, job), **({"board": board, "problem": problem} if board else {})}
        self.aux_handles[k] = h
        if role == "pm":  # `opsctl pm` in the run reads its record (state.pm_run), maybe before the hub call below ends
            try:
                self._save(now)
            except OSError as e:  # the run is live and still has to be counted; the save at the end of the tick is next
                self.log("job %s: the record of its pm is not saved yet: %s" % (jid, e))
        self._run_row(role, jid, self.aux[k]["log"], now, agent=self.aux[k]["agent"])
        self.log("job %s: %s started (%s, try %d)" % (jid, role, key, self.tries[key]))
        return h

    def _escalate(self, jid, job, q, why, now):
        """HELPMEE with no model: the owner, or the board's PM, gets the question; the steven question is answered as escalated."""
        asked, pm = "esc:%s" % q["id"], self._pm_takes(jid, job, now)
        if pm is None:
            return
        text = "HELPMEE (%s): %s" % (why, q.get("text"))
        try:
            if not self.tries.get(asked):  # ask the owner once, even when the answer below has to be retried
                if (self.hub.ask(jid, owner_path.mark("helpmee", text), audience="steven") if pm
                        else self.hub.ask(jid, text, audience="owner")) is False:
                    raise HubError("ask refused")
                self.tries[asked] = 1
            self.hub.answer(q["id"], (ESCALATED_PM if pm else ESCALATED) % why)
            self.log("job %s: question %s escalated as HELPMEE (%s)" % (jid, q["id"], why))
        except HubError as e:
            self.log("job %s: HELPMEE for %s not raised: %s" % (jid, q.get("id"), e))

    def _steven(self, jid, job, now):
        if job.get("state") not in ("building", "review") or self._aux_running(jid, "steven"):
            return
        open_q = [q for q in job.get("questions") or [] if q.get("audience") == "steven" and q.get("answer") is None
                  and not owner_path.marked(q)]
        if not open_q:
            return
        q = open_q[0]
        ends_job = str(q.get("text")).startswith(NOT_ACHIEVED)  # only BigBossSteven approves that
        why = None if ends_job else rules.needs_owner(q.get("text"))
        if why is None and not ends_job and self._manager_first(jid, job, "question", q["id"], q.get("text"), now):
            return
        key = "steven:%s" % q["id"]
        if why is None and self.tries.get(key, 0) >= AUX_TRIES:
            why = "BigBossSteven could not answer it in %d tries" % AUX_TRIES
        if why:
            self._escalate(jid, job, q, why, now)
            return
        self._launch_aux(jid, "steven", job, now, key, agents.prompt("steven", job, question=q))

    def _qualifier_steven(self, jid, job, now):
        """Steven on the Qualifier's open owner questions: one run per job, each question tried at most once, no
        HELPMEE and no ask (the owner's question stays open). Art-direction questions and rules.py matches are left for
        the owner unlaunched. On a PLAN job only the PM gets his two questions; what he leaves is the owner's."""
        if self._aux_running(jid, "steven"):
            return
        mine = set(self.qsteven[jid].get("questions") or [])
        plan = agents.is_plan(job)
        todo = [q for q in (agents.pm_questions(job) if plan else job.get("questions") or [])
                if q.get("id") in mine and q.get("audience") == "owner" and q.get("answer") is None
                and not self.tries.get("qsteven:%s" % q["id"])]
        if not todo:
            return
        ask, skipped = [], []
        for q in todo:
            why = "art direction" if direction.reserved(q.get("text")) else rules.needs_owner(q.get("text"))
            (skipped if why else ask).append((q, why))
        if [q for q, _ in ask if self._manager_first(jid, job, "question", q["id"], q.get("text"), now)]:
            return
        for q, _ in skipped + ([] if plan else ask[1:]):
            self.tries["qsteven:%s" % q["id"]] = 1  # ask[0] is counted by _launch_aux
        if not ask:
            self.log("job %s: Qualifier question(s) %s left for the owner (%s)"
                     % (jid, ", ".join(q["id"] for q, _ in skipped), "; ".join(w for _, w in skipped)))
            return
        if plan:
            return  # not counted in tries: a PM who may not run yet, or the next board's, still gets it
        self._launch_aux(jid, "steven", job, now, "qsteven:%s" % ask[0][0]["id"],
                         agents.prompt("steven", job, questions=[q for q, _ in ask], skipped=skipped))

    def _devops(self, jid, job, f, now):
        if self._aux_running(jid, "devops"):
            return
        asked = browser_gate.waiting(job)
        if asked and asked["open"]:
            return
        ref = f.get("id") or "%s-%s" % (f.get("kind"), f.get("set_at"))
        key = "devops:%s" % ref
        killed = KILLED_EARLIER if self.tries.get(key + ":killed") else None
        browser_key = "devops-browser:%s" % asked["id"] if asked else None
        if (asked and asked["ended"] >= (browser_gate.seconds(f.get("set_at")) or 0)
                and not self.tries.get(browser_key)):
            if self._start_devops(jid, job, f, now, browser_key, killed, self._browser_answer(asked)):
                self.aux["%s:devops" % jid]["flag_key"] = key  # its kill is noted for the flag, not the question
            return
        if self._manager_first(jid, job, f.get("kind"), ref, f.get("reason"), now):
            return
        tries = 1 if update_job_device(job) is not None else AUX_TRIES
        if self.tries.get(key, 0) >= tries:
            if not self.tries.get(key + ":helpmee"):
                if self._ask_owner(jid, job, "devops could not clear %s in %d tries: %s"
                                   % (f.get("kind"), tries, " ".join(str(f.get("reason") or "").split())[:300])):
                    self.tries[key + ":helpmee"] = 1
            return
        self._start_devops(jid, job, f, now, key, killed)

    def _start_devops(self, jid, job, f, now, key, *sections):
        try:
            in_managed = managed.mode(self, job, now) == "managed"
        except HubError as e:
            self.log("job %s: project %s not read, so its mode is unknown and Devops is not started: %s" % (jid, job["project_id"], e))
            return None
        extra = "\n\n".join(x for x in (self._slot_facts(jid), self._ci_facts(jid), *sections) if x)
        if in_managed:  # that run has no agent file
            extra = extra.replace("see your system prompt", "see `opsctl docs devops`")
        return self._launch_aux(jid, "devops", job, now, key, in_managed=in_managed,
                                text=agents.prompt("devops", job, flag=f, extra=extra, env=self.env if in_managed else None, managed=in_managed))

    def _browser_answer(self, asked):
        said = (agents._answers([asked["question"]], self.lane, self.env) if asked["question"] else
                "The owner cleared the sign-in request. That means he signed in; it is never a confirmation.")
        return "## The lane browser: the owner's answer to your last question\n" + said

    def _slot_facts(self, jid):
        s = self.slots.get(jid)
        if not s:
            return "## This device\nNo agent of this job runs here."
        return ("## This device\nslot: role %s, state %s, pid %s, session %s, log %s%s"
                % (s.get("role"), s.get("state"), s.get("pid"), s.get("session_id"), s.get("log"),
                   ", why: %s" % s["why"] if s.get("why") else ""))

    def _restarts(self, now):
        d = os.path.join(self.state_dir, "requests")
        try:
            names = [n for n in os.listdir(d) if n.endswith(".json") and not n.startswith(".")]
        except OSError:
            return
        for n in sorted(names, key=lambda n: (priority(self.jobs.get(n[:-len(".json")])),
                                              _request_age(_read_json(os.path.join(d, n))), n)):
            p = os.path.join(d, n)
            rq = _read_json(p)
            jid = str(rq.get("job_id") or "")
            s = self.slots.get(jid)
            if s is None or n != "%s.json" % jid:
                named = bool(jid) and n == "%s.json" % jid
                job = self._fresh(jid) if named else None  # one GET /jobs/:id per request file, never per poll: at most one per watchdog flag (<= 48 a day per job)
                if isinstance(job, dict) and job.get("state") == "approved":
                    why = "the job is approved and waits for a claim"
                else:
                    why = "job not claimed on this device yet (if approved, it waits for a claim)" if named \
                        else "no job of this device"
                self.log("restart request %s: %s; dropped" % (n, why))
                os.remove(p)
                continue
            if s.get("state") == "queued":
                self.log("restart request %s: the job is held and nothing runs yet; dropped" % n)
                os.remove(p)
                continue
            if rq.get("kind") == "park":
                continue  # stages._take_parks reads it once no agent runs in the slot
            if self._resume_held(jid, now):
                continue  # kept until the Claude login works, usage is ok again and a build slot is open
            qa_ref = "%s:%s" % (jid, agents._one(rq.get("sha"), 64))
            if rq.get("kind") == "qa-handback" and (self._manager_held("manager:qa-fail:" + qa_ref, now)
                                                    or self._pm_held("pm:qa-fail:" + qa_ref, now)):
                continue  # held for the project-manager: no hub read per poll
            job = self._fresh(jid)
            if not job or _open_questions(job):
                continue  # kept: a waiting agent is resumed by its answers, not restarted without them
            if rq.get("kind") == "qa-handback" and self._manager_first(jid, job, "qa-fail", qa_ref, rq.get("note"), now):
                continue
            h = self.handles.pop(jid, None)
            if h is not None:
                alive = h.poll() is None
                if alive:
                    h.kill()
                # _relaunch replaces the slot, so this run's final row goes now (v3.18)
                self._run_row(s.get("role"), jid, s.get("log"), s.get("started_at"), now, alive, s.get("agent"),
                              s.get("resumed", False))
            os.remove(p)
            text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x08\x0b-\x1f\x7f]", "", str(rq.get("note") or ""))
            if rq.get("kind") == "ci-handback":  # check output keeps its lines
                branch = agents._fact("branch", job.get("branch") or "ops/%s" % jid)
                self._ci_note(jid, "CI: the Builder is resumed to fix the failing check on %s" % branch)
                self._relaunch(jid, s, job, now, note=CI_HANDBACK % (branch, agents.data_block(
                    "ci-handback", text[:4000])))
                continue
            if rq.get("kind") == "qa-handback":
                self._relaunch(jid, s, job, now, note=QA_HANDBACK % (
                    agents._fact("pr_url", str(rq.get("pr"))), agents._one(rq.get("sha"), 64),
                    agents.data_block("qa-findings", text[:QA_TEXT_MAX])))
                continue
            if rq.get("kind") == "qa-pass":
                prs = [u for u in rq.get("prs") or [] if agents.PR_URL.fullmatch(str(u))]
                self._relaunch(jid, s, job, now, note=QA_PASS % (", ".join(prs), " ".join("--pr " + u for u in prs)))
                continue
            note = " ".join(str(rq.get("note") or "").split())[:500]
            by, kind = ("The project manager", "pm-note") if rq.get("by") == "pm" else ("Devops", "devops-note")
            self._relaunch(jid, s, job, now, note="%s restarted you. Its note:\n%s" % (by, agents.data_block(kind, note)))
