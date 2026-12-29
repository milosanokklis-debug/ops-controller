"""Build slots and the queue of held Builder jobs (max_builds, max_builds_per_repo, one Builder per branch)."""
import os

from opsctl import agents, claude, state
from opsctl.listen.common import CI_EVERY, _open_questions, plan, queue_key

LOCAL = "local-builder"


class SlotsMixin:
    """Methods of Listener (opsctl/listener.py); no __init__, no state of its own."""

    def _of(self, role, *states):
        """Slots of a role in these states, local-builders left out: they take no build slot."""
        return [j for j, s in self.slots.items()
                if s.get("role") == role and s.get("state") in states and s.get("agent") != LOCAL]

    def _claim_full(self):
        """The held queue is full: no new Builder claim fits. Running Builders are _build_room's to count."""
        return len(self._of("builder", "queued")) >= self.max_builds

    def _build_room(self, jid=None):
        """A Builder may run (start, resume or restart): this instance has no running Builder (the floor, when
        max_builds >= 1), or its own and the siblings' stay under max_builds; and, for a slot's restart or resume,
        its repos have room and its branch is free. A local-builder (no repo, no worktree) always may."""
        if jid is not None and self.slots.get(jid, {}).get("agent") == LOCAL:
            return True
        own = len([j for j in self._of("builder", "running") if j != jid])
        if (own or self.max_builds < 1) and own + self._sibling_builders() >= self.max_builds:
            return False
        s = self.slots.get(jid) if jid is not None else None
        return s is None or self._repo_room(jid, self._slot_repos(jid, s), self._slot_branch(jid, s))

    def _resume_held(self, jid, now):
        """A slot's restart or resume waits: the Claude login does not work or, for a Builder, usage is near the limit or
        there is no build slot for it."""
        if self.login_hold:
            return True
        return self.slots[jid].get("role") == "builder" and (self._near_now(now) or not self._build_room(jid))

    def _resume_blocked(self, now):
        """Ids of the slots whose queued request file _restarts keeps for now (_resume_held): the watchdog
        does not flag their dead slot."""
        d = os.path.join(self.state_dir, "requests")
        return sorted(j for j in self.slots
                      if os.path.exists(os.path.join(d, "%s.json" % j)) and self._resume_held(j, now))

    def _unslotted(self):
        """(id, job) of the listed approved Builder jobs that have no slot here."""
        jobs = {str(j.get("id")): j for j in self.listed if isinstance(j, dict)}
        return [(str(jid), jobs[str(jid)]) for jid, act in plan(self.listed, self.lane)
                if act == "builder" and str(jid) not in self.slots]

    def _build_blocked(self, full):
        """Ids of the listed approved jobs no Builder claim or start fits now (full: build_full; the update hold, usage
        near the limit, or the job's repos without room or its branch in use): the watchdog does not flag them."""
        out = []
        for jid, job in self._unslotted():
            local = agents.agent_name("builder", job) == LOCAL
            if (self.update_hold or self.near or (full and not (local and self.agent_claim_ok))
                    or (not local and not self._repo_room(jid, self._repos(job), self._branch(jid, job)))):
                out.append(jid)
        return out

    def _sibling_builders(self):
        """Running Builders of this user's other opsctl instances, from their state files (best effort: two
        listeners can race for the last slot). A missing or unreadable file counts 0."""
        n = 0
        for d in self.siblings:
            listener = state.load(d).get("listener")
            slots = listener.get("slots") if isinstance(listener, dict) else None
            for s in (slots or {}).values() if isinstance(slots, dict) else ():
                if (isinstance(s, dict) and s.get("role") == "builder" and s.get("state") == "running"
                        and s.get("agent") != LOCAL
                        and isinstance(s.get("pid"), int) and self.pid_alive(s["pid"], s.get("session_id"))):
                    n += 1
        return n

    def _repos(self, job):
        """The repos a job locks: its repo and related_repos, normalised; raw names when they do not parse."""
        try:
            return claude.job_repos(job, owner=self.owner)
        except claude.RepoError:  # lock what can be read: each name normalised on its own, else as written
            rel = (job or {}).get("related_repos")
            out = []
            for r in [(job or {}).get("repo")] + (rel if isinstance(rel, list) else []):
                try:
                    r = claude.parse_repo(r if isinstance(r, str) else "", owner=self.owner)
                except claude.RepoError:
                    r = str(r or "").strip().lower()
                if r and r not in out:
                    out.append(r)
            return out

    @staticmethod
    def _branch(jid, job):
        """The job's branch: job.branch, else ops/<job id> (the Preparer's rule)."""
        return (job or {}).get("branch") or "ops/%s" % jid

    def _slot_repos(self, jid, s):
        """A slot's repos; a slot saved before slots kept their repos takes them from its job once the hub showed it."""
        return s.get("repos") or (self._repos(self.jobs[jid]) if jid in self.jobs else [])

    def _slot_branch(self, jid, s):
        """The hub's job wins (a Builder may move its branch with `opsctl job progress --branch`), then the slot's."""
        return self._branch(jid, self.jobs[jid] if jid in self.jobs else {"branch": s.get("branch")})

    def _repo_load(self, skip=None):
        """({repo: running or waiting Builders}, {(repo, branch)} of running, waiting, dead, usage, login, resume or
        parked Builder slots). A dead slot (say a finished Builder whose job is in review), one stopped on the usage
        limit or the Claude login, waiting to be auto-resumed or parked until another job ends takes no room on its repo
        but keeps its branch: its worktree is checked out on it and a restart resumes there. A local-builder slot takes
        neither."""
        count, branches = {}, set()
        for jid, s in self.slots.items():
            st = s.get("state")
            if (jid == skip or s.get("role") != "builder" or s.get("agent") == LOCAL
                    or st not in ("running", "waiting", "dead", "usage", "login", "resume", "parked")):
                continue
            branch = self._slot_branch(jid, s)
            for r in self._slot_repos(jid, s):
                branches.add((r, branch))
                if st in ("running", "waiting"):
                    count[r] = count.get(r, 0) + 1
        return count, branches

    def _busy_repos(self):
        """Repos at max_builds_per_repo running or waiting Builders."""
        return {r for r, n in self._repo_load()[0].items() if n >= self.max_builds_per_repo}

    def _repo_room(self, jid, repos, branch):
        """A Builder of job jid may start on these repos: each has room under max_builds_per_repo and no other slot
        holds the job's branch on it (two jobs on one branch never run at once)."""
        count, branches = self._repo_load(skip=jid)
        return all(count.get(r, 0) < self.max_builds_per_repo and (r, branch) not in branches for r in repos)

    def _queue(self, jid, job, now):
        self.slots[jid] = {"job_id": jid, "role": "builder", "state": "queued", "queued_at": now, "pid": None,
                           "session_id": None, "cwd": None, "started_at": None, "dead_at": None, "log": None,
                           "repos": self._repos(job), "branch": self._branch(jid, job), "seen_q": []}
        self.log("job %s: held until a build slot, room on its repos (%s) and its branch %s are free"
                 % (jid, ", ".join(self._repos(job)), self._branch(jid, job)))

    def _place(self, jid, now):
        """queue_key of a job here; a held one is `building` on the hub, so only this device can raise it."""
        s = self.slots.get(jid) or {}
        return queue_key(self.jobs.get(jid), now - s["queued_at"] if s.get("state") == "queued" else 0)

    def _in_line(self, jids, since, now):
        """Slots in the order they go: their place in the queue, then the oldest by their slot's `since` time."""
        return sorted(jids, key=lambda j: (self._place(j, now), self.slots[j].get(since) or 0))

    def _outranked(self, held, now):
        """A listed approved job goes before this held one, could start now, and may be claimed for it."""
        if len(self._of("builder", "queued")) > self.max_builds:
            return False
        place = self._place(held, now)
        return (any(queue_key(job) < place and agents.agent_name("builder", job) != LOCAL
                    and self._repo_room(jid, self._repos(job), self._branch(jid, job))
                    and not (job.get("project_role") in ("plan", "section") and self._projects_capped(now))
                    for jid, job in self._unslotted())
                and not self._hold_builders(now))

    def _start_queued(self, now):
        """Start held jobs in queue order whose repos are free, while a build slot is open and usage
        is ok. An approved job that goes before them is claimed first, with at most one claim per poll. Returns that job."""
        claimed, asked, tried = None, False, set()
        while not self._near_now(now):
            held = [j for j in self._of("builder", "queued") if j not in tried and self._build_room(j)]
            if not held:
                break
            jid = self._in_line(held, "queued_at", now)[0]
            busy = self._busy_repos()
            if not asked and len(busy) <= 60 and (self.repo_claim_ok or not busy) and self._outranked(jid, now):
                asked = True
                claimed = self._claim("approved", "builder", now, exclude=sorted(busy), ahead_of=jid)
                if claimed and agents.agent_name("builder", claimed) == LOCAL:
                    break
                continue
            tried.add(jid)
            job = self._fresh(jid)
            if job is False:
                continue  # the hub did not answer: try again next poll
            if not job or job.get("state") != "building":
                self._drop(jid, "held job is %s now" % ((job or {}).get("state") or "gone"), now)
                continue
            since = self.slots.pop(jid)["queued_at"]
            self.start_stage(jid, "builder", job, now)
            if self.slots.get(jid, {}).get("state") == "queued":
                self.slots[jid]["queued_at"] = since
        return claimed

    def _resume_waiting(self, now):
        """Builders waiting in `resume` take a free build slot before held and new jobs, not on the next heartbeat."""
        for jid in self._in_line(self._of("builder", "resume"), "started_at", now):
            known = self.jobs.get(jid) or {}
            unread = self._merge_unread(jid, now)
            if unread is not None and now - unread >= CI_EVERY:
                self._queue_ended_merge(jid, known, now)
            if self._resume_held(jid, now) or _open_questions(known) \
                    or self._merge_held(jid, known, now):
                continue
            job = self._fresh(jid)
            if isinstance(job, dict):
                self.after_renew(jid, job, now)

    def _pending(self):
        from opsctl.updater import pending_file
        return pending_file(self.state_dir)
