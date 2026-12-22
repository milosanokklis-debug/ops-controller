"""A job with several PRs that nobody finishes: bring its Builder back, then Devops (design.md "A job with several PRs")."""
from opsctl import agents, qa
from opsctl.hub import HubError
from opsctl.listen.common import CI_EVERY, MERGE_REFUSED, PARTIAL_NOTE, PARTIAL_RESUMES, _active, _open_questions

STATUS = {"conflict": "merge conflict with %s", "red": "checks red", "pending": "checks running", "green": "checks green"}


def _pr_line(pr, st):
    if st["merged"]:
        return "- %s: merged" % pr
    if not st["open"]:
        return "- %s: closed without a merge" % pr
    what = STATUS[st["status"]]
    return "- %s: open, %s" % (pr, what % agents._one(st["base"], 100) if "%s" in what else what)


class RecoverMixin:
    """Methods of Listener (opsctl/listener.py); no __init__, no state of its own."""

    def _partial_recover(self, j, now):
        """A review job with two or more PRs, one of them not merged, whose Builder is gone: its dead slot is relaunched,
        PARTIAL_RESUMES times over the job's life, then Devops is flagged; without a slot here the hub puts the job
        back in the queue. True while it is handled here, so the CI watch leaves it alone."""
        if not self._in_review(j) or len(agents.job_prs(j, self._repos(j))) < 2:
            return False
        jid = str(j.get("id"))
        if not (self._parked(j) if jid in self.slots else self._nobody_on(j)) or _active(j, "usage") or _open_questions(j) \
                or (self._qa_on(j) and qa.pending(j)):
            return False
        prs = [(pr, self._read_pr(jid, pr, now)) for pr in self._job_prs(j)]
        if any(st is None or (st["auto_merge"] and st["open"]) for _, st in prs):
            return False
        left = [pr for pr, st in prs if not st["merged"]]
        key = "partial:%s" % jid
        n = self.tries.get(key, 0)
        if not left or n > PARTIAL_RESUMES:
            return False
        if self.recover_next.get(jid, 0) > now:
            return True
        if jid not in self.slots:
            return self._reopen(jid, left, "in review with no Builder slot on the device that holds it", now)
        if n < PARTIAL_RESUMES and self._resume_held(jid, now):
            return True
        self.tries[key], self.recover_next[jid] = n + 1, now + CI_EVERY
        if n == PARTIAL_RESUMES:
            self._flag_devops(jid, j, "not every PR of the job is merged and its Builder ended %d times: %s"
                              % (n + 1, ", ".join(left)))
            return True
        lines = "\n".join(_pr_line(pr, st) for pr, st in prs)
        self._relaunch(jid, self.slots[jid], j, now, fail_job=False,
                       note=PARTIAL_NOTE % (lines, agents._fact("branch", self._branch(jid, j))))
        self._ci_note(jid, "listener: the Builder was gone with a PR not merged; resumed (%d/%d):\n%s"
                      % (n + 1, PARTIAL_RESUMES, lines))
        return True

    def _reopen(self, jid, prs, reason, now):
        """Ask the hub to put the job back in the build queue. True when it did."""
        if self.reopen_off:
            return False
        self.recover_next[jid] = now + MERGE_REFUSED
        try:
            self.hub.reopen_job(jid, reason, prs)
        except HubError as e:
            self.reopen_off = e.status in (404, 422)
            self.log("job %s: not reopened%s: %s" % (jid, " (a hub before v3.97: not asked again)" if self.reopen_off else "", e))
            return False
        self.log("job %s: reopened, %s not merged: %s" % (jid, ", ".join(prs), reason))
        return True
