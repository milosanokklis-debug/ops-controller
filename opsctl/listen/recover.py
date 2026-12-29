"""A job with several PRs that nobody finishes: bring its Builder back, then Devops; and the safety net for jobs that are
done with a PR still open (design.md "A job with several PRs")."""
import time

from opsctl import agents, owner_path, qa
from opsctl.hub import HubError, seconds
from opsctl.listen.common import (CI_EVERY, CI_SETTLE, MERGE_REFUSED, NET_EVERY, NET_PRS, NET_SECS, PARTIAL_NOTE,
                                  PARTIAL_RESUMES, REOPEN_DAYS, REOPEN_REFUSED, _active, _open_questions)
from opsctl.outbox import KEEP_4XX

STATUS = {"conflict": "merge conflict with %s", "red": "checks red", "pending": "checks running", "green": "checks green"}
BUILDER_GONE = "not every PR of the job is merged and its Builder ended"


def _devops_round(j):
    """(tries, settle from) of a held job. tries: the cleared devops and stalled flags since its first Devops flag, or since
    its newest helpmee; the CI watch's do not count. settle from: the newest clear, without the tries past the last
    one allowed, so a watchdog that flags the job every 30 minutes cannot put the helpmee off for good."""
    flags = [dict(f, at=seconds(f.get("set_at")) or 0, why=str(f.get("reason") or "")) for f in j.get("flags") or []]
    first = min((f["at"] for f in flags if f["why"].startswith(BUILDER_GONE)), default=0)
    start = max([first] + [f["at"] for f in flags if f["kind"] == "helpmee"])
    cleared = [f for f in flags if f["cleared_at"] is not None]
    tries = [f for f in cleared if f["kind"] in ("devops", "stalled") and f["at"] >= start
             and not f["why"].startswith("CI: ")]
    extra = tries[PARTIAL_RESUMES + 1:]
    return len(tries), max((seconds(f["cleared_at"]) or 0 for f in cleared if f not in extra), default=0)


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
        PARTIAL_RESUMES times over the job's life, then Devops is flagged and _held_to_owner takes over; without a slot
        here the hub puts the job back in the queue. A job no device holds goes to _unheld. True while it is handled here,
        so the CI watch leaves it alone."""
        if not self._in_review(j):
            return False
        jid = str(j.get("id"))
        if jid not in self.slots and not j.get("lease_expires_at"):
            self._unheld(jid, j, now)
            return True
        if len(agents.job_prs(j, self._repos(j))) < 2:
            return False
        if (not self._parked(j) if jid in self.slots else self._someone_on_it(jid, j)) or _active(j, "usage") \
                or _open_questions(j) or (qa.pending(j) and self._qa_why(j, now)):
            return False
        prs = [(pr, self._read_pr(jid, pr, now)) for pr in self._job_prs(j, now)]
        if any(st is None or (st["auto_merge"] and st["open"]) for _, st in prs):
            return False
        left = [pr for pr, st in prs if not st["merged"]]
        key = "partial:%s" % jid
        n = self.tries.get(key, 0)
        if not left:
            return False
        if n > PARTIAL_RESUMES:
            if jid in self.slots and not any(self._ci_watched(jid, j, pr, st) for pr, st in prs):
                self._held_to_owner(jid, j, ", ".join(left), now)
            return False
        if self.recover_next.get(jid, 0) > now:
            return True
        if jid not in self.slots:
            return self._reopen(jid, left, "in review with no Builder slot on the device that holds it", now)
        if n < PARTIAL_RESUMES and self._resume_held(jid, now):
            return True
        self.recover_next[jid] = now + CI_EVERY
        if n == PARTIAL_RESUMES:
            reason = "%s %d times: %s" % (BUILDER_GONE, n + 1, ", ".join(left))
            if self._flag_devops(jid, j, reason):
                self.tries[key] = n + 1
            else:
                self.refused.discard((jid, reason))
            return True
        self.tries[key] = n + 1
        lines = "\n".join(_pr_line(pr, st) for pr, st in prs)
        self._relaunch(jid, self.slots[jid], j, now, fail_job=False,
                       note=PARTIAL_NOTE % (lines, agents._fact("branch", self._branch(jid, j))))
        self._ci_note(jid, "listener: the Builder was gone with a PR not merged; resumed (%d/%d):\n%s"
                      % (n + 1, PARTIAL_RESUMES, lines))
        return True

    def _unheld(self, jid, j, now):
        """A review job no device holds: the hub reopened it for Devops, so it has no lease. While the hub keeps it in
        review it is flagged again CI_SETTLE after Devops cleared its flag, PARTIAL_RESUMES times, then the owner gets a
        HELPMEE. Nothing else about its PRs holds it: this device may not see the one that is left, QA Kevin runs on a
        held job only, and an auto-merge can be stuck. With after-merge items and no PR seen unmerged, it is flagged
        only after CI_SETTLE of PRs gh cannot read, or of done tried again each CI_EVERY with every item proven."""
        cleared = max((seconds(f.get("cleared_at")) or 0 for f in j.get("flags") or []), default=0)
        if self._someone_on_it(jid, j) or _active(j, "usage") or _open_questions(j):
            self.unended.pop(jid, None)
            return
        if max(self.recover_next.get(jid, 0), cleared + CI_SETTLE) > now:
            return
        self.recover_next[jid] = now + CI_EVERY
        prs = self._job_prs(j, now)
        merged = [(self._read_pr(jid, pr, now) or {}).get("merged") for pr in prs]
        unread, due = None in merged and False not in merged, []
        if j.get("after_merge") and prs and False not in merged:
            due = [] if unread else self._after_merge_open(jid, j, now)
            if due is None:
                return
            if not due:
                if now - self.unended.setdefault(jid, now) < CI_SETTLE:
                    self.merge_next.pop(jid, None)
                    self.merge_wait.discard(jid)
                    return
            self.unended.pop(jid, None)
        if due:
            what, problem, fix = "an after-merge item", "not proven", "Prove each one with `opsctl job proof run`"
            left = ", ".join(due)
        else:
            what, problem, fix = "a PR", "still not settled", "Merge it, or drop it with `opsctl job pr-drop`"
            if unread and j.get("after_merge"):
                problem, fix = "not readable with gh", "Check `gh` on this device, then the PR"
            left = ", ".join([pr for pr, m in zip(prs, merged) if not m] or ["one not in its list (%s)" % ", ".join(prs)])
        key = "unheld:%s" % jid
        n = self.tries.get(key, 0)
        if n >= PARTIAL_RESUMES:
            if self._ask_owner(jid, j, "no device holds the job, and Devops ended its tries with %s: %s"
                               % ("%s %s" % (what, problem), left)):
                self.tries.pop(key)
            return
        reason = "%s is %s and no Builder can be resumed, since no device holds the job (%d/%d): %s. %s" \
                 % (what, problem, n + 1, PARTIAL_RESUMES, left, fix)
        self.refused.discard((jid, reason))
        if self._flag_devops(jid, j, reason):
            self.tries[key] = n + 1

    def _ci_watched(self, jid, j, pr, st):
        """The CI watch acts on this PR: open on the job's branch, and red, conflicting, or pending after its try."""
        return (st["open"] and not st["cross"] and st["branch"] == self._branch(jid, j)
                and (st["status"] in ("red", "conflict")
                     or (st["status"] == "pending" and bool((self.ci.get(pr) or {}).get("busy")))))

    def _held_to_owner(self, jid, j, left, now):
        """The Builder of a held job used its relaunches and Devops its first flag: CI_SETTLE after each clear Devops is
        flagged again until it had PARTIAL_RESUMES + 1 tries, then the owner gets a HELPMEE. A cleared HELPMEE starts
        the count again."""
        n, settle_from = _devops_round(j)
        if max(self.recover_next.get(jid, 0), settle_from + CI_SETTLE) > now:
            return
        self.recover_next[jid] = now + CI_EVERY
        if n > PARTIAL_RESUMES:
            self._ask_owner(jid, j, "the Builder is gone, and Devops ended its tries with a PR still not merged or dropped: %s"
                            % left)
            return
        reason = "a PR is still not merged and the Builder is gone (Devops try %d/%d): %s. Merge each one, or drop it with " \
                 "`opsctl job pr-drop`" % (n + 1, PARTIAL_RESUMES + 1, left)
        self.refused.discard((jid, reason))
        self._flag_devops(jid, j, reason)

    def _ask_owner(self, jid, job, reason):
        """Set a HELPMEE, or keep it for the board's PM (owner_path.keep; the same text once). True when that is done. False
        while it is not known whether the board has a PM, and while the listener's own sign-in HELPMEE is up on the job: the
        hub keeps one per job and drops this reason. Its reply tells when that one was set after job was read."""
        pm = self._pm_takes(jid, job)
        if pm:
            owner_path.keep(self.state_dir, job, "helpmee", reason)
        if pm is not False:
            return bool(pm)
        if self._login_own(_active(job, "helpmee")):
            return False
        try:
            job = self.hub.set_flag(jid, "helpmee", reason)
        except HubError as e:
            self.log("job %s: helpmee not set: %s" % (jid, e))
            return False
        return not self._login_own(_active(job or {}, "helpmee"))

    def _reopen(self, jid, prs, reason, now):
        """Ask the hub to put the job back in the build queue. True when it did."""
        if self.reopen_off:
            return False
        try:
            self.hub.reopen_job(jid, reason, prs)
        except HubError as e:
            self.recover_next[jid] = now + (REOPEN_REFUSED if e.status == 409 else MERGE_REFUSED)
            self.reopen_off = e.status in (404, 422)
            self.log("job %s: not reopened%s: %s" % (jid, " (a hub before v3.98: not asked again)" if self.reopen_off else "", e))
            return False
        self.log("job %s: reopened, %s not merged: %s" % (jid, ", ".join(prs), reason))
        return True

    def _done_open_prs(self, now):
        """The safety net, every NET_EVERY: a PR of a done job that is merged or closed on GitHub is settled on the hub;
        with one still open the job goes back to the build queue, one job a pass."""
        if self.net_off or now < self.net_next:
            return
        self.net_next = now + NET_EVERY
        try:
            rows = self.hub.unfinished_prs()
        except HubError as e:
            self.net_off = e.status in (404, 422)
            self.log("unfinished PRs of done jobs not read%s: %s" % (
                " (a hub before v3.98: not asked again)" if self.net_off else "", e))
            return
        left, began = {}, time.monotonic()
        for r in rows[:NET_PRS]:
            jid, pr = str(r["job_id"]), str(r["url"])
            if time.monotonic() - began > NET_SECS:
                self.log("unfinished PRs of done jobs: gh is slow, the rest waits for the next pass")
                break
            st = self._read_pr(jid, pr, now) if agents.PR_URL.fullmatch(pr) else None
            if st is None:
                continue
            if st["merged"]:
                self._settle(jid, pr, "merged")
            elif not st["open"]:
                self._settle(jid, pr, "dropped", "closed on GitHub after the job was done")
            elif now - seconds(r["job_done_at"]) > REOPEN_DAYS * 86400:
                self._settle(jid, pr, "dropped", "still open, but the job was done more than %d days ago: not reopened"
                             % REOPEN_DAYS)
            else:
                left.setdefault(jid, []).append(pr)
        for jid, prs in left.items():
            if self.recover_next.get(jid, 0) <= now and self._reopen(jid, prs, "done with a PR still open", now):
                return

    def _settle(self, jid, pr, state, reason=None):
        """False when another try can help: the hub was not reached, failed, or refused for now (outbox.KEEP_4XX)."""
        try:
            self.hub.settle_pr(jid, pr, state, reason)
        except HubError as e:
            self.log("job %s: %s not settled as %s: %s" % (jid, pr, state, e))
            return 400 <= (e.status or 0) < 500 and e.status not in KEEP_4XX
        self.log("job %s: %s settled as %s%s" % (jid, pr, state, ": %s" % reason if reason else ""))
        return True
