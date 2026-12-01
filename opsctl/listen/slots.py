"""Build slots and the queue of held Builder jobs (max_builds, max_builds_per_repo, one Builder per branch)."""
from opsctl import claude


class SlotsMixin:
    """Methods of Listener (opsctl/listener.py); no __init__, no state of its own."""

    def _of(self, role, *states):
        return [j for j, s in self.slots.items() if s.get("role") == role and s.get("state") in states]

    def _build_room(self, jid=None):
        """A Builder may run (start, resume or restart) without going over max_builds, nor, for a slot's restart or
        resume, over max_builds_per_repo on any of its repos."""
        if len([j for j in self._of("builder", "running") if j != jid]) >= self.max_builds:
            return False
        s = self.slots.get(jid) if jid is not None else None
        if s is None:
            return True
        count, _ = self._repo_load(skip=jid)
        return all(count.get(r, 0) < self.max_builds_per_repo for r in self._slot_repos(jid, s))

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

    def _repo_load(self, skip=None):
        """({repo: running or waiting Builders}, {(repo, branch)} of running, waiting or dead Builder slots). A dead
        slot (say a finished Builder whose job is in review) takes no room on its repo but keeps its branch: its
        worktree is checked out on it and a restart resumes there."""
        count, branches = {}, set()
        for jid, s in self.slots.items():
            st = s.get("state")
            if jid == skip or s.get("role") != "builder" or st not in ("running", "waiting", "dead"):
                continue
            # the hub's job wins (a Builder may move its branch with `opsctl job progress --branch`)
            branch = self._branch(jid, self.jobs[jid]) if jid in self.jobs else s.get("branch") or "ops/%s" % jid
            for r in self._slot_repos(jid, s):
                branches.add((r, branch))
                if st != "dead":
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

    def _start_queued(self, now):
        """Start held jobs, oldest first, whose repos are free, while a build slot is open and usage is ok."""
        for jid in sorted(self._of("builder", "queued"), key=lambda j: self.slots[j].get("queued_at") or 0):
            if self._near_now(now) or not self._build_room():
                return
            s = self.slots[jid]
            if not self._repo_room(jid, s.get("repos") or [], s.get("branch") or self._branch(jid, self.jobs.get(jid))):
                continue
            job = self._fresh(jid)
            if job is False:
                continue  # the hub did not answer: try again next poll
            if not job or job.get("state") != "building":
                self._drop(jid, "held job is %s now" % ((job or {}).get("state") or "gone"), now)
                continue
            del self.slots[jid]
            self.start_stage(jid, "builder", job, now)

    def _pending(self):
        from opsctl.updater import pending_file
        return pending_file(self.state_dir)
