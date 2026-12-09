"""The audit cycle (hub v3.42): a hub-lane listener claims an `audit` job and runs it target by target.

One audit job per device at a time, outside the slots: it counts toward neither max_builds nor the Qualifier limit.
State `audit` (saved): {job, dir, checkouts, targets, index, outcomes, tries, state, paused, pid, session_id, log,
started_at}; a restarted listener goes on at the saved target. Each target gets a new claude session (never
--resume) with the target's files, its usage stats and its memory from the hub. Its outcome is what `opsctl job
target-note` wrote to $OPSCTL_AUDIT_OUTCOME; none: the target runs once more in a new session, then counts
`failed`. Before it claims, an auditor whose own files changed since its last self-test gets `opsctl audit
selftest` first (state `selftest_tried`, saved: the files hash tried per auditor, so a failing one is not re-run).
A test job (hub v3.49, `test_target` set) runs only that target, also while its auditor is disabled; an
unknown target fails it with the valid targets. Before each target: the kill switch or a disabled auditor (not for a
test job) ends the job `done`; the usage hold (or a
session stopped on the limit) pauses the cycle (lease kept, usage flag) and the target runs fresh after it.
The hub has no write route for the auditor's current target (v3.42): progress says `target i/n: <target>`.
agent-improver: a target note that starts `improvement-record:` (its text kept in <outcome>.note) is saved in
`records`; after the last target ONE fix job writes them all to docs/agent-improvements/ (`stored`, saved); a
run that stops early stores none and says so.
"""
import json
import os
import shutil
import sys

from opsctl import agents, audit, selftest
from opsctl.claude import Command
from opsctl.hub import HubError, LeaseLost
from opsctl.listen.common import GONE, PidHandle

TRIES = 2  # sessions per target without an outcome before it counts failed
JOB_KEYS = ("id", "lane", "repo", "related_repos", "auditor", "agent", "tier", "mode", "state", "test_target")


class AuditMixin:
    """Methods of Listener (opsctl/listener.py); its state: audit (saved) and audit_handle."""

    def _audit_hold(self, now):
        return self.near or now < self.usage_until

    def _audit_poll(self, jobs, now):
        if self.lane != "hub":
            return
        if self.audit is None:
            due = {j.get("auditor") for j in jobs if isinstance(j, dict) and j.get("auditor")
                   and j.get("state") == "approved"}
            if due and not self._audit_hold(now) and not self._hold_builders(now) and not self._selftest_first(due):
                self._audit_claim(now)
            return
        self._audit_step(now)

    def _selftest_first(self, due):
        """True while a self-test runs, or when one was just started for an auditor in due whose own files changed
        since its last self-test on the hub (each files hash is tried once). Reads GET /admin/auditors on each poll
        that would claim: at most 2880 a day while an audit job waits."""
        h = self.selftest_handle
        if h is not None:
            rc = h.poll()
            if rc is None:
                return True
            self.selftest_handle = None
            self.log("self-test ended with exit %s (log %s)" % (rc, getattr(h, "out_path", None)))
        try:
            reg = self.hub.auditors()
        except HubError as e:  # the claimed cycle reads them again and fails the job on a refusal
            self.log("cannot read the auditors' self-tests: %s" % e)
            return False
        for key in sorted(k for k in due if k in selftest.OWN_FILES):
            files = selftest.files_hash(key)
            if files in (selftest.stored_hash(reg, key), self.selftest_tried.get(key)):
                continue
            self.selftest_tried[key] = files
            argv = [sys.executable, "-m", "opsctl", "audit", "selftest", "--auditor", key, "--if-changed"]
            try:
                self.selftest_handle = self.launcher.launch(Command(argv=argv, cwd=selftest.ROOT, stdin=""),
                                                            dict(self.env))
            except Exception as e:  # not run: the cycle goes on without it, as for a failed one
                self.log("self-test of %s not started: %s" % (key, e))
                continue
            self.log("self-test of %s: its files changed since its last self-test" % key)
            return True
        return False

    def _audit_claim(self, now):
        try:
            job = self.hub.claim_stage("audit")
        except HubError as e:
            self.log("claim audit failed: %s" % e)
            return
        if not job:
            return
        jid = str(job.get("id"))
        job = {k: job.get(k) for k in JOB_KEYS}
        self.jobs[jid] = job
        d = os.path.join(self.state_dir, "audit", jid)
        try:
            d, overlay = self.prepare(job, "auditor")
            checkouts = {r.split("/", 1)[1]: p for r, p in json.loads(overlay["OPSCTL_WORKTREES"]).items()}
            targets = audit.targets(job.get("auditor"), checkouts)
            test = job.get("test_target")
            if test:
                if test not in targets:
                    raise ValueError("test target %s is not one of: %s" % (test, ", ".join(targets)))
                targets = [test]
        except Exception as e:  # workspace, clone or an unknown auditor: the job fails
            self.log("job %s: cannot start the audit cycle: %s" % (jid, e))
            self._note_failure(jid, "audit cycle: %s" % e)
            shutil.rmtree(d, ignore_errors=True)
            self.jobs.pop(jid, None)
            return
        self.audit = {"job": job, "dir": d, "checkouts": checkouts, "targets": targets, "index": 0, "outcomes": {},
                      "tries": 0, "state": "ready", "paused": False}
        self._audit_note("audit cycle started on %s: %d targets" % (self.device, len(targets)))
        self._audit_step(now)

    def _audit_note(self, text):
        try:
            self.hub.progress(self.audit["job"]["id"], text)
        except HubError as e:
            self.log("job %s: progress not posted: %s" % (self.audit["job"]["id"], e))

    def _audit_step(self, now):
        a = self.audit
        if a["state"] == "running":
            h = self.audit_handle
            rc = h.poll() if h is not None else -1
            if rc is not None:
                self._audit_ended(rc, now)
            return  # the next target starts on the next poll, after its fresh usage reading
        if a["index"] >= len(a["targets"]):
            self._audit_finish("audit cycle done")
            return
        if self._hold_builders(now):  # the update waits for building jobs: stop here, the next cycle starts over
            self._audit_finish("audit cycle stopped: an update is pending")
            return
        if self._audit_hold(now):
            if not a["paused"]:
                a["paused"] = True
                self._audit_flag(lambda jid: self.hub.set_flag(jid, "usage", "Claude usage hold; the audit cycle "
                                                                "goes on after it"))
                self._audit_note("audit paused for the usage hold before target %d/%d" % (a["index"] + 1,
                                                                                         len(a["targets"])))
            return
        try:
            reg = self.hub.auditors()
        except HubError as e:
            self._audit_read_failed("the auditors", e)
            return
        me = next((x for x in reg.get("auditors") or [] if x.get("key") == a["job"].get("auditor")), {})
        if reg.get("kill_switch") or not (me.get("enabled") or a["job"].get("test_target")):
            self._audit_finish("audit cycle stopped: %s" % ("the kill switch is on" if reg.get("kill_switch")
                                                            else "%s is disabled" % a["job"].get("auditor")))
            return
        if a["paused"]:
            a["paused"] = False
            self._audit_flag(lambda jid: self.hub.clear_flag(jid, "usage"))
            self._audit_note("audit resumed after the usage hold")
        self._audit_launch(now)

    def _audit_read_failed(self, what, e):
        """A hub that refuses the read fails the job; any other error is tried again next poll."""
        jid = self.audit["job"]["id"]
        self.log("job %s: cannot read %s: %s" % (jid, what, e))
        if e.status in (401, 403, 404):
            self._note_failure(jid, "audit cycle: cannot read %s: %s" % (what, e))
            shutil.rmtree(self.audit["dir"], ignore_errors=True)
            self.audit = None

    def _audit_flag(self, call):
        try:
            call(self.audit["job"]["id"])
        except HubError as e:
            self.log("job %s: usage flag not changed: %s" % (self.audit["job"]["id"], e))

    def _audit_launch(self, now):
        a, job = self.audit, self.audit["job"]
        jid, auditor, target = job["id"], job.get("auditor"), a["targets"][a["index"]]
        files, cut = audit.target_files(auditor, target, a["checkouts"])
        try:
            rows = (self.hub.admin_usage("agent" if auditor in audit.BY_AGENT else "repo") or {}).get("rows") or []
            memory = self.hub.findings(target, auditor)
        except HubError as e:
            self._audit_read_failed("the stats or memory of %s" % target, e)
            return
        position = "target %d/%d" % (a["index"] + 1, len(a["targets"]))
        text = audit.session_prompt(job, target, files, audit.stats_rows(auditor, files, rows), memory, cut=cut,
                                    position=position)
        outcome = os.path.join(a["dir"], "outcome")
        for p in (outcome, outcome + ".note"):
            if os.path.exists(p):
                os.remove(p)
        sid = self.new_sid()
        env = agents.env(self.env, "auditor", jid, self.state_dir, job=job)
        env.update(OPSCTL_AUDIT_TARGET=target, OPSCTL_AUDIT_OUTCOME=outcome)
        try:
            cmd = agents.command("auditor", job, cwd=a["dir"], session_id=sid, text=text, env=self.env,
                                 state_dir=self.state_dir)
            h = self.launcher.launch(cmd, env)
        except Exception as e:  # claude missing or a bad command: counts as a try without an outcome
            self.log("job %s: launch of the auditor on %s failed: %s" % (jid, target, e))
            self._audit_ended(None, now)
            return
        self.audit_handle = h
        a.update(state="running", pid=getattr(h, "pid", None), session_id=sid, log=getattr(h, "out_path", None),
                 started_at=now, agent=agents.agent_name("auditor", job))
        self._run_row("auditor", jid, a["log"], now, agent=a["agent"])
        self._audit_note("%s: %s" % (position, target))
        self.log("job %s: auditor on %s (session %s)" % (jid, target, sid))

    def _audit_ended(self, rc, now):
        """Record the target's outcome and move on; a session stopped on the usage limit runs again after it."""
        a = self.audit
        self.audit_handle = None
        a["state"] = "ready"
        if rc is not None:
            self._run_row("auditor", a["job"]["id"], a.get("log"), a.get("started_at"), now, rc < 0, a.get("agent"))
            if self._limit_hit(a.get("log"), now):
                return  # usage_until is set: the hold pauses the cycle and the target runs fresh after it
        target = a["targets"][a["index"]]
        got = audit.read_outcome(os.path.join(a["dir"], "outcome"))
        record = audit.read_record(os.path.join(a["dir"], "outcome")) if got else None
        if record and a["job"].get("auditor") == "agent-improver":
            a.setdefault("records", {})[target] = record
        a["tries"] += 1
        if got is None and a["tries"] < TRIES:
            return
        a["outcomes"][target] = got or "failed"
        a["index"] += 1
        a["tries"] = 0

    def _audit_finish(self, why):
        a = self.audit
        lines = ["%s: %s" % (t, a["outcomes"].get(t, "not run")) for t in a["targets"]]
        try:
            if a.get("records") and not a.get("stored") and a["index"] >= len(a["targets"]):
                a["stored"] = self._audit_store()
            if a.get("stored"):
                lines.append(a["stored"])
            elif a.get("records"):
                lines.append("records: %d drafted, not stored (the run stopped early)" % len(a["records"]))
            self.hub.complete(a["job"]["id"], "done", note="%s.\n%s" % (why, "\n".join(lines)))
        except HubError as e:
            self.log("job %s: audit complete not sent: %s" % (a["job"]["id"], e))
            return  # tried again next poll
        self.log("job %s: %s" % (a["job"]["id"], why))
        shutil.rmtree(a["dir"], ignore_errors=True)
        self.audit = None

    def _audit_store(self):
        """agent-improver, after its last target: ONE approved fix job writes the run's records
        (docs/agent-improvements/) in one PR; returns the line for the job's note, also when the hub refused it
        (4xx). The finding's fingerprint names the audit job, so a retry after a failed call never starts a second
        job."""
        job, records = self.audit["job"], self.audit["records"]
        try:
            status, f = self.hub.post_finding({
                "auditor": job["auditor"], "target": audit.RECORDS_DIR, "kind": "record",
                "fingerprint": "agent-improver:records:%s" % job["id"],
                "summary": "improvement records of %d agents from audit job %s" % (len(records), job["id"])})
            if status != 409:
                self.hub.spawn_fix(f["id"], {
                    "repo": job["repo"], "title": "agent-improver records: %d agents" % len(records),
                    "prompt": "Write the agent-improver records of audit job %s" % job["id"],
                    "brief": "Write %d records under %s" % (len(records), audit.RECORDS_DIR),
                    "handoff": audit.storage_handoff(job, records),
                    "agent": "ops-builder", "tier": "sonnet", "mode": "light"})
        except HubError as e:
            if not (e.status and 400 <= e.status < 500):
                raise
            self.log("job %s: storage job refused: %s" % (job["id"], e))
            return "records: not stored, the hub refused the storage job: %s" % e
        return "records: storage job started for %d agents" % len(records)

    def _audit_renew(self, now):
        if self.audit is None:
            return
        jid = self.audit["job"]["id"]
        try:
            self.hub.renew(jid)
        except LeaseLost:
            self._audit_drop("lease lost")
        except HubError as e:
            if e.status in GONE:
                self._audit_drop("job gone (%s)" % e.status)
            else:
                self.log("renew of audit job %s failed: %s" % (jid, e))

    def _audit_drop(self, why):
        h = self.audit_handle
        if h is not None and h.poll() is None:
            h.kill()
        self.log("job %s: %s; audit cycle dropped" % (self.audit["job"]["id"], why))
        shutil.rmtree(self.audit["dir"], ignore_errors=True)
        self.audit, self.audit_handle = None, None

    def _audit_adopt(self, saved):
        """The saved cycle after a restart: a running session is adopted by pid (a gone one ends at the next poll)."""
        if not isinstance(saved, dict) or not isinstance(saved.get("job"), dict):
            return
        self.audit = saved
        self.jobs[str(saved["job"]["id"])] = saved["job"]
        if saved.get("state") == "running":
            self.audit_handle = PidHandle(saved.get("pid"), saved.get("session_id"), self.pid_alive, saved.get("log"))
