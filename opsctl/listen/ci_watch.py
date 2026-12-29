"""CI of a review job's PRs (update the branch, the devops flag, HELPMEE) and merged PRs (complete done, the merge update pass)."""
import json
import os
import re

from opsctl import agents
from opsctl.hub import HubError, LeaseLost, seconds
from opsctl.listen.common import AFTER_MERGE_EVERY, AUTO_RESUMES, CI_BACKOFF_MAX, CI_EVERY, CI_HOLD, CI_SETTLE, CMD_BACKOFF, HELPMEE_RECHECK_EVERY, HELPMEE_RECHECK_SECS, HOLD_MAX, INFRA_EVERY, MERGE_HOLD_MAX, MERGE_REFUSED, MERGE_SETTLE, UNREAD_MAX, _active, _open_questions, _utc

DROPS_REFUSED = "every PR of the job was dropped, but the hub refuses to end it: "


class CiWatchMixin:
    """Methods of Listener (opsctl/listener.py); no __init__, no state of its own."""

    def _job_prs(self, job, now):
        """The job's PR urls on its repos, without the dropped ones gh shows closed and not merged."""
        jid, dropped = str(job.get("id")), agents.dropped_prs(job)

        def gone(pr):
            st = self._read_pr(jid, pr, now)
            return st is not None and not st["open"] and not st["merged"]
        return [u for u in agents.job_prs(job, self._repos(job)) if not (u in dropped and gone(u))]

    def _all_dropped(self, job, now):
        """The PRs of a multi-PR job when every one is dropped and gh shows it closed; else []."""
        prs = agents.job_prs(job, self._repos(job))
        return prs if len(prs) > 1 and not self._job_prs(job, now) else []

    def _reads(self, now):
        """The listener's gh as `opsctl job` uses it (argv only), each call with the account of the repo it names."""
        from opsctl import ci
        return ci.Reads(lambda argv: self.gh(ci.argv_repo(argv), argv), self.gh_rules, now)

    def _read_pr(self, jid, pr, now):
        """ci.read() of one PR, or None when gh failed; read at most once per CI_EVERY (merge check and CI watch
        share the read)."""
        hit = self.pr_seen.get(pr)
        if hit and now - hit[0] < CI_EVERY:
            return hit[1]
        try:
            st = self._reads(now).pr(pr)
        except ValueError as e:
            st = None
            self.log("job %s: cannot read %s: %s" % (jid, pr, e))
        self.pr_seen[pr] = (now, st)
        return st

    def _listed_prs(self, jid, job):
        """{url: (state, merged_at, head sha)} of the job branch's PRs on each job repo (`gh pr list --head`), without the
        dropped ones that are closed. None when gh failed or answered nonsense."""
        from opsctl import ci
        branch, repos, dropped = job.get("branch") or "ops/%s" % jid, self._repos(job), agents.dropped_prs(job)
        out = {}
        for repo in repos:
            rc, text = self.gh(repo, ci.list_argv(repo, branch))
            try:
                out.update(ci.read_list(text if rc == 0 else "", branch, repos))
            except ValueError:
                self.log("job %s: cannot list the PRs of %s (gh rc %s: %s)" % (jid, repo, rc, text if rc else "unreadable"))
                return None
        return {u: v for u, v in out.items() if not (u in dropped and v[0] == "CLOSED")}

    def _branch_prs(self, jid, job, now):
        """[(url, merged, merged_at, head sha)] of the job's own PRs: the recorded ones, and the ones `gh pr list` shows on
        its branch when none is recorded (a Builder that exited before it reported) or the job has several repos. A
        recorded PR of a multi-PR job on another branch counts as not merged. None when gh failed."""
        if self.gh is None:
            return None
        branch, repos, prs = job.get("branch") or "ops/%s" % jid, self._repos(job), self._job_prs(job, now)
        out = []
        for pr in prs:
            st = self._read_pr(jid, pr, now)
            if st is None:
                return None
            own = not st["cross"] and st["branch"] == branch
            if own or len(prs) > 1 or len(repos) > 1:
                out.append((pr, own and bool(st["merged"]), st["merged_at"], st["head"]))
        if prs and len(repos) == 1:
            return out
        listed = self._listed_prs(jid, job)
        if listed is None:
            return None
        return out + [(u, state == "MERGED", at, head) for u, (state, at, head) in listed.items()
                      if u not in prs and not (prs and state == "CLOSED")]

    def _complete_done(self, jid, job, prs, note, pr_url=None):
        """Complete the job done with its merged PRs (a multi-PR job names them all to the hub). True when it landed,
        None when it waits in the outbox, False when the hub refused it, "error" on a hub error (logged)."""
        many = len(prs) > 1 or len(agents.job_prs(job, self._repos(job))) > 1
        try:
            return self.hub.complete(jid, "done", pr_url=pr_url, note=note, merged_prs=prs if many else None)
        except LeaseLost:
            return False
        except HubError as e:
            if e.status in (403, 404, 409):
                return False
            self.log("job %s: complete done failed: %s" % (jid, e))
            return "error"

    def _helpmee_recheck(self, jid, s, job, now):
        """A Builder waiting HELPMEE_RECHECK_SECS on owner questions only: its PR green resumes it, red or conflicting
        sets devops (one devops flag per waiting period; green still resumes after it). Draft PRs get neither, and any
        open draft holds the resume. Nothing while Devops is on the job; one PR read per HELPMEE_RECHECK_EVERY, no hub reads."""
        since, open_q = s.get("waiting_since"), _open_questions(job)
        if s.get("role") != "builder" or since is None or now - since < HELPMEE_RECHECK_SECS \
                or job.get("state") != "building" or not open_q or any(q.get("audience") != "owner" for q in open_q) \
                or now - (s.get("rechecked_at") or 0) < HELPMEE_RECHECK_EVERY or _active(job, "devops") \
                or self._aux_running(jid, "devops") \
                or os.path.exists(os.path.join(self.state_dir, "requests", "%s.json" % jid)):
            return
        s["rechecked_at"] = now
        prs = [p for p in self._branch_prs(jid, job, now) or [] if not p[1]]
        if not prs:
            return
        if not job.get("pr_url") and not self._job_prs(job, now):
            self._ci_note(jid, "listener: PR found", pr_url=prs[0][0])
        views = [(pr, self._read_pr(jid, pr, now)) for pr, _, _, _ in prs]
        opened = [(pr, v) for pr, v in views if v and v["open"]]
        sts = [(pr, v["status"]) for pr, v in opened if not v["draft"]]
        bad = [(pr, st) for pr, st in sts if st in ("red", "conflict")]
        if bad:
            if s.get("recheck_done") != since:
                s["recheck_done"] = since
                self._flag_devops(jid, job, "builder waited %d h on an owner question; PR %s CI %s: devops"
                                  % ((now - since) // 3600, bad[0][0], bad[0][1]))
        elif sts and len(sts) == len(opened) and all(v for _, v in views) and all(st == "green" for _, st in sts) \
                and not self._resume_held(jid, now):
            urls = " ".join(pr for pr, _ in sts)
            self._relaunch(jid, s, job, now, note="listener: PR %s checks are green; merge it normally (no --admin) "
                                                  "and finish; the owner question stays open" % urls)
            if (self.slots.get(jid) or {}).get("state") == "waiting":
                return
            self._ci_note(jid, "listener: PR %s checks are green; Builder resumed to merge it" % urls)

    def _builder_exit_done(self, jid, job, now):
        """A Builder exited rc 0 with the job still building and every PR on its branch merged: complete the job done
        with the first PR's url. True when it ended the job (or queued that); False keeps the dead-slot path."""
        seen = self._branch_prs(jid, job, now)
        if not seen or not all(m for _, m, _, _ in seen):
            return False
        if self._gate_holds(jid, job, now, [(u, h) for u, _, _, h in seen]):
            return False
        if self._after_merge_open(jid, job, now) != []:
            return False
        urls = ", ".join(u for u, _, _, _ in seen)
        note = "merged: %s (Builder exited rc 0; seen by the listener)" % urls
        r = self._complete_done(jid, job, [u for u, _, _, _ in seen], note, pr_url=seen[0][0])
        if r == "error":
            return False
        if r is None:
            self.merge_wait.add(jid)
            self.slots.pop(jid, None)
            self.log("job %s: Builder exited rc 0 with its PRs merged; complete queued in the outbox" % jid)
            return True
        fresh = job
        if r is not True:
            fresh = self._fresh(jid)
            if not (isinstance(fresh, dict) and fresh.get("state") == "done"):
                return False
        self.log("job %s: Builder exited rc 0 with its PRs merged; job done" % jid)
        self._merged(jid, dict(fresh, pr_url=fresh.get("pr_url") or seen[0][0]), now,
                     merged_at=max(a or "" for _, _, a, _ in seen) or None, note=note)
        return True

    def _queue_ended_merge(self, jid, job, now):
        """A Builder ended with every PR on its branch merged and after-merge items open: the update pass is queued before
        anyone decides on a resume, so that _merge_held sees it. The PRs are read again: the merge may be seconds old.
        One the Builder never reported is recorded on the job. PRs that gh cannot show are read again by _resume_waiting
        (`merge_unread`: since when, and the last read)."""
        s = self.slots[jid]
        if not job.get("after_merge") or self.gh is None:
            return
        for pr in self._job_prs(job, now):
            self.pr_seen.pop(pr, None)
        seen = self._branch_prs(jid, job, now)
        if seen is None:
            s["merge_unread"] = [(s.get("merge_unread") or [now])[0], now]
            return
        s.pop("merge_unread", None)
        if seen and all(m for _, m, _, _ in seen) and self._after_merge_open(jid, job, now) != [] \
                and not self._gate_holds(jid, job, now, [(u, h) for u, _, _, h in seen]):
            if not self._job_prs(job, now):
                urls = [u for u, _, _, _ in seen]
                found = {"pr_urls": urls} if len(urls) > 1 else {"pr_url": urls[0]}
                self._ci_note(jid, "listener: merged PR found", **found)
                job.update(found)
            self._queue_merge(jid, job, now, max(a or "" for _, _, a, _ in seen) or None)

    def _merge_unread(self, jid, now):
        """When gh last failed to show the PRs of the job's ended Builder; None once it did, or after MERGE_HOLD_MAX."""
        since, last = (self.slots.get(jid) or {}).get("merge_unread") or (None, None)
        return last if since is not None and now - since < MERGE_HOLD_MAX else None

    def _merge_held(self, jid, job, now):
        """The merge of a job with after-merge items still waits for the update pass that deploys it, so its Builder is not
        resumed yet: at most MERGE_HOLD_MAX after it was queued, or HOLD_MAX while the update unit runs. The PRs it was
        queued for were all merged then; a job that has other PRs since, not dropped, is not held.
        Until gh has shown the PRs of a Builder that ended, the merge may be there: held for MERGE_HOLD_MAX at most."""
        from opsctl.updater import merge_queue
        if self.systemctl is None or not job.get("after_merge"):
            return False
        if self._merge_unread(jid, now) is not None:
            return True
        queued_for = [*(self.tries.get("merged:%s" % jid) or []), *agents.dropped_prs(job)]
        if any(pr not in queued_for for pr in agents.job_prs(job, self._repos(job))):
            return False
        entry = next((e for e in merge_queue(self.state_dir) if str(e["job_id"]) == jid), None)
        if entry is None:
            return False
        waited = now - (entry.get("queued_at") or 0)
        return waited < MERGE_HOLD_MAX or (waited < HOLD_MAX and self._update_active())

    def _gate_holds(self, jid, job, now, heads):
        """A critical job whose merged PRs [(url, head)] lack review and verdict PASS at their head, or a QA Kevin job
        (qa.why) whose merged PRs lack his PASS there, is not completed; the owner gets one HELPMEE. When the
        only reason is a file list gh failed to read (read again at the next check), only after UNREAD_MAX. True when the
        gate holds."""
        from opsctl import gate, qa, risk
        critical, qa_on = gate.mode(job) == "critical", self._qa_why(job, now, dict(heads))
        why = [w for pr, head in heads for w in (gate.check(job, pr, head, None) if critical else None,
                                                 qa.check(job, pr, head, None) if qa_on else None) if w]
        if not why:
            return False
        key = "gate:%s" % jid
        if not self.tries.get(key):
            if qa_on == risk.UNREAD and now - self.tries.setdefault("unread:%s" % jid, now) < UNREAD_MAX:
                self.log("job %s: merged, waits: %s" % (jid, qa_on))
                return True
            missing = " and ".join(n for n, on in (("a passing critical gate", critical), ("QA Kevin's PASS", qa_on))
                                   if on)
            why += ["he is required: %s" % qa_on] if qa_on and qa_on != qa.BY_LANE else []
            reason = "job merged without %s, not marked done: %s" % (missing, "; ".join(why))
            if self._ask_owner(jid, job, reason[:2000]):
                self.tries[key] = 1
            self.log("job %s: %s" % (jid, reason))
        return True

    def _plan_legacy_merge(self, j, now):
        """A PLAN job left in review by the old merge gate (draft PRs, its Builder ended): once every PR is CI-green
        (and the gate passes, for a critical job) each is marked ready and merged pinned to its head; _merge_check
        then completes it done. An infra or proof hold retries hourly, or sooner when the job's infra review or last
        activity changes (each proof bumps it): at most 24 reads a day of the hub's Grafana sum (one row per work-lane
        job with an estimate) or of the job's proofs (at most 300 rows) per held job, plus one per job change."""
        from opsctl import gate, jobcli
        if not (self._parked(j) and agents.is_plan(j)):
            return
        jid = str(j.get("id"))
        rev = json.dumps([j.get("infra_review"), j.get("last_activity_at")], sort_keys=True)
        if self.plan_next.get(jid, 0) > now and self.infra_rev.get(jid, rev) == rev:
            return
        self.plan_next[jid] = now + CI_EVERY
        self.infra_rev.pop(jid, None)
        prs = self._job_prs(j, now)
        if not prs or (j.get("after_merge") and all((self._read_pr(jid, pr, now) or {}).get("merged") for pr in prs)):
            return
        held = jobcli._merge_prs(j, jid, prs, self._reads(now), self.env, self.hub, gated=gate.mode(j) == "critical",
                                 qa_why=lambda heads: self._qa_why(j, now, heads))
        if held:
            if any(h.startswith(("infra: ", "proof: ")) for h in held):
                self.plan_next[jid], self.infra_rev[jid] = now + INFRA_EVERY, rev
            self.log("job %s: PLAN legacy merge waiting: %s" % (jid, "; ".join(held)))
            return
        for pr in prs:
            self.pr_seen.pop(pr, None)
        self.merge_next.pop(jid, None)
        self._ci_note(jid, "merged by the listener (PLAN job left in review by the old merge gate): %s"
                      % ", ".join(prs))

    def _in_review(self, j):
        return isinstance(j, dict) and j.get("flow") == "v3" and j.get("lane") in (None, self.lane) \
            and j.get("state") == "review"

    def _merge_check(self, j, now):
        """A review job of this lane whose PRs gh shows all merged, or all dropped with nobody on the job, is completed
        done. True when it was. With no device holding it, its PRs are settled instead, merged ones on any branch, and
        the hub ends it with the last one."""
        if not self._in_review(j):
            return False
        jid = str(j.get("id"))
        if jid in self.merge_wait or self.merge_next.get(jid, 0) > now:
            return False
        self.merge_next[jid] = now + CI_EVERY
        prs = self._job_prs(j, now)
        held = jid in self.slots or bool(j.get("lease_expires_at"))
        dropped = self._all_dropped(j, now)
        if not prs and not dropped:
            return False
        if dropped and held and (_open_questions(j) or (not self._parked(j) if jid in self.slots
                                                        else self._someone_on_it(jid, j))):
            return False
        branch = j.get("branch") or "ops/%s" % jid
        seen = []
        for pr in prs:
            st = self._read_pr(jid, pr, now)
            if st is None or (held and (st["cross"] or st["branch"] != branch)):
                return False  # gh failed, or a fork or another branch: not ours to act on
            seen.append((pr, st))
        if not all(st["merged"] for _, st in seen):
            for pr, st in seen:
                if not st["open"] and not st["merged"] and jid in self.slots and pr not in self.closed_noted:
                    self.closed_noted = (self.closed_noted + [pr])[-200:]
                    self._ci_note(jid, "%s was closed without a merge; the job stays in review (reopen or merge "
                                       "it, %sor fail the job on the website)"
                                  % (pr, "drop it with `opsctl job pr-drop`, " if len(prs) > 1 else ""))
            return False
        if self._gate_holds(jid, j, now, [(pr, st["head"]) for pr, st in seen]):
            return False
        merged = [(pr, st["merged_at"]) for pr, st in seen]
        if dropped or len(self._repos(j)) > 1:
            extra = self._unreported(jid, j, prs, now)
            if extra is None or self._gate_holds(jid, j, now, [(pr, st["head"]) for pr, st in seen]
                                                     + [(pr, head) for pr, _, head in extra]):
                return False
            merged += [(pr, at) for pr, at, _ in extra]
        if merged and jid in self.slots and self._after_merge_open(jid, j, now) != []:
            self._queue_merge(jid, j, now, max(at or "" for _, at in merged) or None)
            self._settle_merged(jid, [pr for pr, _ in merged], now)
            self._after_merge_resume(jid, j, now)
            return False
        note = "merged: %s (seen by the listener)" % ", ".join(pr for pr, _ in merged) if merged \
            else agents.all_dropped_note(dropped, j)
        r = self._complete_done(jid, j, [pr for pr, _ in merged], note)
        if r == "error":
            return False
        if r is None:
            self.merge_wait.add(jid)  # queued in the outbox: the job list shows done once it lands
            self.log("job %s: PRs %s; complete queued in the outbox" % (jid, "merged" if merged else "dropped"))
            return True
        if r is not True:
            j = self._done_refused(jid, j, [pr for pr, _ in merged], dropped, note, now)
            if not j:
                return False
        if dropped and merged:
            j = dict(j, pr_url=merged[0][0])
        self._merged(jid, j, now, merged_at=max(at or "" for _, at in merged) or None, note=note)
        return True

    def _settle_merged(self, jid, prs, now):
        """Tell the hub, once per PR, that they are merged: without a webhook they read as open there, and the owner's
        close-unmet is refused. Only a PR whose settle failed is sent again; the wait doubles from CI_EVERY to
        MERGE_REFUSED, so a hub that keeps failing costs at most 29 calls a day per PR (a listener restart
        starts the wait again)."""
        key = "settled:%s" % jid
        told = self.tries.get(key) or []
        due, wait = self.settle_wait.get(jid, (0, CI_EVERY / 2))
        left = [pr for pr in prs if pr not in told]
        if not left or due > now:
            return
        sent = [pr for pr in left if self._settle(jid, pr, "merged")]
        if sent:
            self.tries[key] = told + sent
        if sent == left:
            self.settle_wait.pop(jid, None)
        else:
            wait = min(wait * 2, MERGE_REFUSED)
            self.settle_wait[jid] = (now + wait, wait)

    def _after_merge_open(self, jid, job, now):
        """The keys of the job's after-merge items without a passing proof; None while they are not known. The proofs (at
        most 300 rows) are read only when the job changed (each proof bumps its last activity) or the last read failed.
        The wait after a read doubles from CI_EVERY to AFTER_MERGE_EVERY, so a job that changes all day, or a hub that
        never answers, costs at most 148 reads a day per job; a Builder exit starts it again (4 more reads at most)."""
        from opsctl import proof
        if not job.get("after_merge"):
            return []
        rev = [job["after_merge"], job.get("last_activity_at")]
        seen, known = self.after_merge.get(jid, (None, None))
        if seen == rev:
            return known
        due, wait = self.after_merge_wait.get(jid, (0, CI_EVERY / 2))
        if due > now:
            return None
        wait = min(wait * 2, AFTER_MERGE_EVERY)
        try:
            open_ = proof.after_merge_open(job, self.hub.proofs(jid))
        except HubError as e:
            self.log("job %s: proofs not read: %s" % (jid, e))
            self.after_merge_wait[jid] = (now + wait, wait)
            return None
        self.after_merge[jid], self.after_merge_wait[jid] = (rev, open_), (now + wait, wait)
        return open_

    def _after_merge_due(self, jid, job, now):
        """The open after-merge items of a job whose PRs are all merged, None while they are not known; else []."""
        seen = self._branch_prs(jid, job, now) if job.get("after_merge") else None
        return self._after_merge_open(jid, job, now) if seen and all(m for _, m, _, _ in seen) else []

    def _after_merge_resume(self, jid, j, now):
        """The parked Builder of a merged job with open after-merge items is resumed as after an unfinished exit, once the
        update pass ran (_merge_held); past the cap one `stalled` flag is set, and once that is cleared the owner gets one
        HELPMEE. A cleared HELPMEE or devops flag resumes it on its own path (stages._flag_cleared)."""
        s = self.slots[jid]
        if not self._parked(j) or _open_questions(j) or s.get("flagged"):
            return
        if (s.get("auto_resumes") or 0) > AUTO_RESUMES:
            open_ = self._after_merge_open(jid, j, now)
            if open_ and not self._flag_up(j, ("stalled", "helpmee", "usage")) \
                    and not self._merge_held(jid, j, now):
                self._ask_owner(jid, j, "merged, but its Builder ended %d times without proving the after-merge items %s. Clear "
                                     "this flag to start it again" % (s["auto_resumes"], ", ".join(open_)))
            return
        if not self._auto_resume(jid, s, j, 0, now) and _active(self._fresh(jid) or {}, "stalled"):
            s["auto_resumes"] = AUTO_RESUMES + 1

    def _done_refused(self, jid, j, merged, dropped, note, now):
        """The hub refused done. The job when the webhook ended it first; else None, with its PRs settled when no device
        holds it, or Devops (a PR merged) or the owner (every PR dropped) asked when this device does."""
        job = self._fresh(jid)
        if jid not in self.slots:
            self.merge_next[jid] = now + MERGE_REFUSED  # another device's job: quiet
            held = bool(j.get("lease_expires_at"))
            for pr in merged if not held or len(agents.job_prs(j, self._repos(j))) > 1 else []:
                self._settle(jid, pr, "merged")
            for pr in dropped if not held else []:
                self._settle(jid, pr, "dropped", agents.dropped_prs(j)[pr])
        elif isinstance(job, dict) and job.get("state") == "done":
            return job
        elif job and self._parked(job) and not (merged and self._after_merge_open(jid, job, now) != []):
            if merged:
                self._flag_devops(jid, job, "the hub refuses done although %s: it holds another PR of the job as not "
                                            "settled, or this device lost the job. Merge that PR, or drop it with "
                                            "`opsctl job pr-drop`" % note)
            else:
                self._ask_about_drops(jid, job, dropped, now)
        return None

    def _ask_about_drops(self, jid, job, dropped, now):
        """The hub refused done with every PR dropped: a HELPMEE, at most one per MERGE_REFUSED."""
        asked = max((seconds(f.get("set_at")) or 0 for f in job.get("flags") or []
                     if str(f.get("reason")).startswith(DROPS_REFUSED)), default=0)
        if asked + MERGE_REFUSED <= now:
            self._ask_owner(jid, job, DROPS_REFUSED + "%s. Drop each one again with `opsctl job pr-drop --pr <url> --reason "
                                 "<why>` and clear this flag, or fail the job on the website" % ", ".join(dropped))

    def _unreported(self, jid, job, prs, now):
        """[(url, merged_at, head)] of the merged PRs on the job's branch nobody reported. None, so not done yet, when
        one is still open (recorded on the job, once) or gh failed."""
        listed = self._listed_prs(jid, job)
        if listed is None:
            return None
        new = {u: v for u, v in listed.items() if u not in prs}
        still_open = [u for u, (state, _, _) in new.items() if state == "OPEN"]
        if still_open and not all(u in self.closed_noted for u in still_open):
            if self._ci_note(jid, "listener: %s is open on the job's branch and was not reported; the job is done once it "
                                  "is merged too" % ", ".join(still_open),
                             pr_urls=agents.job_prs(job, self._repos(job)) + still_open):
                self.closed_noted = (self.closed_noted + still_open)[-200:]
            elif jid not in self.slots:
                self.merge_next[jid] = now + MERGE_REFUSED
        return None if still_open else [(u, at, head) for u, (state, at, head) in new.items() if state == "MERGED"]

    def _merged(self, jid, job, now, merged_at=None, note=None):
        """A job this device held is done with its PRs merged: note it, queue the merge update, drop the slot
        (a Builder still running ends on its own) and its CI records."""
        if note:
            self._ci_note(jid, note)  # a hub before v3.14 refuses progress on a done job: logged only
        self._queue_merge(jid, job, now, merged_at)
        if not self._all_dropped(job or {}, now):
            self._scribe_merged(jid, job or {}, now)
        self.merge_wait.discard(jid)
        h = self.handles.get(jid)
        if jid in self.slots and not (h is not None and h.poll() is None):
            self._drop(jid, "PR merged, job done" if self._job_prs(job or {}, now) else "job done", now)
        for pr in [p for p, r in self.ci.items() if r.get("job_id") == jid]:
            self.ci.pop(pr, None)

    def _queue_merge(self, jid, job, now, merged_at=None):
        """Queue the job's update pass, once. With after-merge items the pass may restart the listener before the job is
        done, so the PRs it was queued for are saved; a retried job with other PRs gets its own pass."""
        from opsctl.updater import merge_queue
        key = "merged:%s" % jid
        prs, queued = sorted(self._job_prs(job or {}, now)), self.tries.get(key)
        if not prs or (queued == prs if queued else jid in self.merge_seen):
            return
        self.merge_seen.add(jid)
        if job.get("after_merge"):
            self.tries[key] = prs
        merge_queue(self.state_dir, add={"job_id": jid, "repos": self._repos(job), "merged_at": merged_at or _utc(now),
                                         "queued_at": now})
        self.log("job %s: merged; an update pass for %s is queued" % (jid, ", ".join(self._repos(job))))

    def _merge_update(self, now):
        """Start one update pass for every queued merge once the newest has waited MERGE_SETTLE and no other pass or
        command is on; running agents do not hold it (the pass's own gate waits only for a spawn here). Merges queued
        while a pass runs form the next batch. A pass that ended without clearing its oldest entry is started again
        hourly."""
        from opsctl.updater import marker_file, merge_queue
        if self.systemctl is None:
            return
        q = merge_queue(self.state_dir)
        if not q:
            return
        jid = str(q[0]["job_id"])
        if now - self.merge_tried.get(jid, -CMD_BACKOFF) < CMD_BACKOFF:
            return
        if now - max(e.get("queued_at") or 0 for e in q) < MERGE_SETTLE:
            return
        if os.path.exists(self._pending()) or self._update_active():
            return
        from opsctl.settings import write_atomic
        ids = [str(e["job_id"]) for e in q]
        repos = [] if not all(e.get("repos") for e in q) else list(dict.fromkeys(r for e in q for r in e["repos"]))
        write_atomic(marker_file(self.state_dir), json.dumps({
            "job_id": jid, "job_ids": ids, "repos": repos, "merged_at": max(str(e.get("merged_at")) for e in q)}) + "\n")
        for i in ids:
            self.merge_tried[i] = now
        self._save(now)  # the pass reads the slots from the state file
        self._start_update("job%s %s merged" % ("s" if ids[1:] else "", ", ".join(ids)))

    def _parked(self, j):
        """A review job of this lane whose Builder slot here is dead, with nobody else on it: the listener may act on
        its PRs."""
        s = self.slots.get(str(j.get("id"))) if self._in_review(j) else None
        if not s or s.get("role") != "builder" or s.get("state") != "dead":
            return False  # a running Builder watches its own CI; a waiting one has a question open
        return not self._someone_on_it(str(j.get("id")), j)

    def _someone_on_it(self, jid, j):
        """An aux run of the job is live, a CI_HOLD flag is up, or a resume is queued."""
        return (any(a.get("job_id") == jid for a in self.aux.values()) or self._flag_up(j, CI_HOLD)
                or os.path.exists(os.path.join(self.state_dir, "requests", "%s.json" % jid)))

    def _ci_owns(self, jid, job, now):
        """A PR of the job is unreadable, red or conflicting, or pending while the CI watch works on it."""
        for pr in self._job_prs(job, now):
            st = self._read_pr(jid, pr, now)
            if st is None or (st["open"] and (st["status"] in ("red", "conflict")
                              or (st["status"] == "pending" and (self.ci.get(pr) or {}).get("busy")))):
                return True
        return False

    def _ci_job(self, j, now):
        if not self._parked(j):
            return
        jid = str(j.get("id"))
        for pr in self._job_prs(j, now):
            if self._ci_pr(jid, j, pr, now):
                return  # one action per job per poll

    def _ci_note(self, jid, text, **fields):
        """True when the hub took it."""
        try:
            self.hub.progress(jid, text, **fields)
        except HubError as e:
            self.log("job %s: CI note not posted: %s" % (jid, e))
            return False
        return True

    def _ci_pr(self, jid, job, pr, now):
        """Read one PR's CI and act on it. True when it acted."""
        from opsctl import ci
        if self.ci_next.get(pr, 0) > now:
            return False
        self.ci_next[pr] = now + CI_EVERY
        repo = agents.pr_repo(pr)
        st = self._read_pr(jid, pr, now)
        if st is None:
            return False
        branch = job.get("branch") or "ops/%s" % jid
        if not st["open"]:
            self.ci.pop(pr, None)  # merged or closed: nothing left to watch
            return False
        if st["cross"] or st["branch"] != branch or not st["head"]:
            return False  # merged, closed, from a fork or not the job's branch: not ours to touch
        rec = self.ci.setdefault(pr, {"job_id": jid, "attempts": 0})
        if self._start_ci(jid, pr, st, rec, now):
            return True
        if st["status"] == "pending":
            return False
        names = ", ".join(agents._one(f["name"], 100) for f in st["failing"])[:300]  # one line each (hub notes)
        if st["status"] == "green":
            if rec.get("busy"):
                self._ci_note(jid, "CI: %s is green again (after %d tries)" % (pr, rec["attempts"]))
            rec.update(attempts=0, busy=False)
            return False
        fp = "%s|%s|%s" % (st["head"], st["status"], names)
        what = ("has a merge conflict with %s" % agents._one(st["base"], 100) if st["status"] == "conflict"
                else "fails %s" % names)
        level = min(rec["attempts"] // self.ci_attempts, CI_BACKOFF_MAX)
        if (level or rec.get("fp") == fp) and now - (rec.get("acted_at") or 0) < CI_SETTLE * 2 ** level:
            return False
        last = rec.get("acted_at")
        rec.update(attempts=rec["attempts"] + 1, acted_at=now, fp=fp, busy=True)
        level = min(rec["attempts"] // self.ci_attempts, CI_BACKOFF_MAX)
        n = "try %d%s" % (rec["attempts"], "; back-off: next try in %d min" % (CI_SETTLE * 2 ** level // 60)
                           if level else "")
        if st["status"] == "red" and rec.get("updated_head") != st["head"]:
            rc, out = self.gh(repo, ci.behind_argv(repo, st["base"], st["head"]))
            behind = int(out.strip()) if rc == 0 and out.strip().isdigit() else 0
            if behind > 0:
                rc, said = self.gh(repo, ci.update_argv(repo, pr.rsplit("/", 1)[1], st["head"]))
                if rc == 0:
                    rec["updated_head"] = st["head"]
                    self._ci_note(jid, "CI: %s fails %s and was %d commit(s) behind %s: the listener updated the "
                                       "branch (a merge on GitHub, no force); re-checking (%s)"
                                  % (pr, names, behind, agents._one(st["base"], 100), n))
                    return True
                self.log("job %s: update-branch of %s failed (gh rc %s: %s); Devops next" % (jid, pr, rc, said))
        rec["task"] = {"repo": repo, "pr": pr, "branch": branch, "base": st["base"], "status": st["status"],
                       "failing": st["failing"][:20]}
        reason = "CI: %s (repo %s, branch %s) %s" % (pr, repo, branch, what)
        try:
            self.hub.set_flag(jid, "devops", reason)
        except Exception as e:  # any failure: not tried, so try again next poll
            rec.update(attempts=rec["attempts"] - 1, acted_at=last, fp=None)
            self.log("job %s: devops flag not set: %s" % (jid, e))
            return False
        self._ci_note(jid, "CI: %s %s; Devops is asked to fix it on %s or hand it back to the Builder "
                           "(%s)" % (pr, what, branch, n))
        return True

    def _start_ci(self, jid, pr, st, rec, now):
        """A parked job's draft without a run at its head, in a repo whose CI waits for a ready PR, is marked ready, once
        per head: nobody else would start its CI. Never with auto-merge armed. True when it was."""
        if not st["draft"] or st["ran"] or st["auto_merge"] or st["status"] not in ("pending", "green") \
                or rec.get("readied") == st["head"]:
            return False
        repo = agents.pr_repo(pr)
        if not self._reads(now).waits_for_ready(repo, st["base"]):
            return False
        rc, said = self.gh(repo, ["pr", "ready", pr])
        if rc != 0:
            self.log("job %s: cannot mark %s ready (gh rc %s: %s)" % (jid, pr, rc, said))
            return False
        rec["readied"] = st["head"]
        self.pr_seen.pop(pr, None)
        self._ci_note(jid, "CI: %s was a draft without a run at its head: marked ready, CI starts" % pr)
        return True

    def _ci_flag(self, jid, reason):
        """(PR, whether its ci_attempts tries are used up) of a devops flag this CI watch set, else (None, False)."""
        m = re.match(r"CI: (\S+) ", reason)
        rec = self.ci.get(m.group(1)) if m else None
        if not rec or rec.get("job_id") != jid:
            return None, False
        return m.group(1), rec["attempts"] > self.ci_attempts

    def _ci_facts(self, jid):
        """The CI task the listener gave Devops for this job, or "" (listener text; check names are data)."""
        for pr, rec in self.ci.items():
            t = rec.get("task")
            if rec.get("job_id") == jid and rec.get("busy") and isinstance(t, dict):
                checks = "\n".join("%s %s" % (f.get("name"), f.get("url")) for f in t.get("failing") or [])
                return ("## CI to fix (from the listener)\nRepo: %s\nPR: %s\nBranch: %s\nBase: %s\nStatus: %s\n"
                        "Fix it on the PR branch with `opsctl job ci-push`, or, when the failure is in the job's own "
                        "code, hand it back with `opsctl job handback` (see your system prompt).\nFailing checks:\n%s"
                        % (t.get("repo"), pr, agents._fact("branch", t.get("branch")), agents._one(t.get("base"), 100),
                           t.get("status"), agents.data_block("failing-checks", checks or "(none: a merge conflict)")))
        return ""
