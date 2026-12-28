"""Starts the Taskmaster for this lane's finished jobs: one claim every CHECK_EVERY seconds, the facts code finds, then
one run outside the build slots. The hub picks the check and holds the limits (a day's runs, 6 hours, tries)."""
import os
import shutil

from opsctl import agents, checks, checksite
from opsctl.ci import without_tokens
from opsctl.hub import HubError, seconds
from opsctl.listen.common import MODE_WAIT_MAX, plan

CHECK_EVERY = 600  # 144 claims a day per device
CLAIMS = 3  # jobs looked at in one poll while the first ones are not live yet


class TaskmasterMixin:
    """Methods of Listener (opsctl/listener.py); no __init__, no state of its own."""

    def _check_poll(self, jobs, now):
        if self.check:
            self._check_end()
        if (not self.taskmaster or self.check or now < self.check_next or self.paused or self.near
                or self.login_hold or now < self.usage_until):
            return
        self.check_next = now + CHECK_EVERY
        busy = plan(jobs, self.lane) or any(s.get("state") in ("running", "queued") for s in self.slots.values())
        for _ in range(CLAIMS):
            try:
                check = self.hub.claim_check(idle=not busy)
            except HubError as e:
                self._check_refused(e, now)
                return
            if check is None:
                return
            self.check = {k: check[k] for k in ("id", "job_id", "token")}
            try:
                if self._check_start(check, now):
                    return
            except Exception as e:  # noqa: BLE001  # one job's check must not stop the queue
                self.log("job %s: its check did not start: %r" % (check["job_id"], e))
                self.check["hub_down"] = (isinstance(e, HubError) and (e.status in (None, 429) or e.status >= 500)
                                          and now - (seconds(check["queued_at"]) or 0) < checks.WAIT_MAX)
                self._check_end()
                return
            self.check = None

    def _check_refused(self, e, now):
        if e.quota:
            self.check_next = now + max(CHECK_EVERY, e.quota_wait(now))
        if e.status != 404:
            self.log("cannot claim a check for the Taskmaster: %s" % e)
        elif not self.check_old_hub:
            self.check_old_hub = True
            self.log("the hub has no Taskmaster checks yet (404 on /checks/claim): none are run")

    def _check_start(self, check, now):
        """False when code alone released or settled the check; raises when the run cannot start."""
        jid = check["job_id"]
        job = self.hub.job(jid)
        at, mode = self.project_modes.get(job.get("project_id"), (0, None))
        prs, project = checks.scope(self.hub, job, self._repos, mode if now - at < MODE_WAIT_MAX else None)
        f = checks.facts(prs, self.gh, without_tokens(self.env), self.state_dir, self.lane, repo=job.get("repo"))
        if not checks.gate(self.hub, check, f, now):
            return False
        self.check.update(versions=f["versions"], not_ready=f["waits"])
        if not self._launch_aux(jid, "taskmaster", dict(job, versions=f["versions"]), now, self._check_key(),
                                agents.prompt("taskmaster", job, extra=checks.text(f, project)), check=self.check):
            raise RuntimeError("the Taskmaster could not be launched")
        return True

    def _check_key(self):
        return "taskmaster:%s" % self.check["id"]

    def _check_end(self):
        """The run is over: its website copy and clones go, and a check it left without a result goes back."""
        jid = self.check["job_id"]
        if self._aux_running(jid, "taskmaster"):
            return
        try:
            checksite.stop(jid, without_tokens(self.env), self.state_dir)
        except checksite.SiteError as e:
            self.log("job %s: website copy not removed, the sweep retries: %s" % (jid, e))
        shutil.rmtree(os.path.join(self.state_dir, "taskmaster", jid), ignore_errors=True)
        limited = self.tries.get(self._check_key()) == 0  # _reap gave the try back: the limit or the login stopped the run
        stop = "the Claude login expired" if self.login_hold else "the run stopped on the Claude usage limit"
        down = self.check.get("hub_down")  # no run started, so no try is counted
        why = "the hub could not be read" if down else stop if limited else "the run ended without a result"
        try:
            self.hub.release_check(self.check["id"], self.check["token"], why, failed=not (down or limited))
        except HubError as e:
            if e.status not in (403, 404, 409):
                self.log("job %s: its check is not given back yet: %s" % (jid, e))
                return
        self.tries.pop(self._check_key(), None)
        self.check = None
