"""Build slots and the queue of held Builder jobs (max_builds, one Builder per repo)."""
from opsctl import claude


class SlotsMixin:
    """Methods of Listener (opsctl/listener.py); no __init__, no state of its own."""

    def _of(self, role, *states):
        return [j for j, s in self.slots.items() if s.get("role") == role and s.get("state") in states]

    def _build_room(self, jid=None):
        """A Builder may run (start, resume or restart) without going over max_builds."""
        return len([j for j in self._of("builder", "running") if j != jid]) < self.max_builds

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

    def _busy_repos(self):
        """Repos locked by a live Builder slot (running or waiting). A dead slot (say a finished Builder whose job
        is in review) locks nothing. A slot saved before slots kept their repos takes them from its job once the hub
        has shown it."""
        out = set()
        for jid, s in self.slots.items():
            if s.get("role") == "builder" and s.get("state") in ("running", "waiting"):
                out |= set(s.get("repos") or (self._repos(self.jobs[jid]) if jid in self.jobs else []))
        return out

    def _queue(self, jid, job, now):
        self.slots[jid] = {"job_id": jid, "role": "builder", "state": "queued", "queued_at": now, "pid": None,
                           "session_id": None, "cwd": None, "started_at": None, "dead_at": None, "log": None,
                           "repos": self._repos(job), "seen_q": []}
        self.log("job %s: held until a build slot and its repos (%s) are free" % (jid, ", ".join(self._repos(job))))

    def _start_queued(self, now):
        """Start held jobs, oldest first, whose repos are free, while a build slot is open and usage is ok."""
        for jid in sorted(self._of("builder", "queued"), key=lambda j: self.slots[j].get("queued_at") or 0):
            if self._near_now(now) or not self._build_room():
                return
            s = self.slots[jid]
            if set(s.get("repos") or []) & self._busy_repos():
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
