"""QA Kevin runs: a parked job's QA request (opsctl/qa.py) gets one Kevin run at a time, then HELPMEE."""
import os

from opsctl import agents, config, qa
from opsctl.hub import HubError
from opsctl.listen.common import AUX_TRIES

RESULTS_MISSING = "(the results file %s is missing on this device)"


class QaWatchMixin:
    """Methods of Listener (opsctl/listener.py); no __init__, no state of its own."""

    def _qa_job(self, j, now):
        """Start QA Kevin on the first PR whose latest request has no verdict yet, while the PR head is still that
        sha and the job is parked (its Builder ended, nobody else on it). True when it acted."""
        if not self._parked(j) or not self._qa_on(j):
            return False
        todo = qa.pending(j)
        if not todo:
            return False
        jid = str(j.get("id"))
        pr, sha = todo[0]
        key = "qa:%s:%s:%d" % (pr, sha, qa.request_count(j, pr))
        if self.tries.get(key, 0) >= AUX_TRIES:
            if not self.tries.get(key + ":helpmee"):
                try:
                    self.hub.set_flag(jid, "helpmee", "QA Kevin recorded no verdict on %s at %s in %d tries"
                                      % (pr, sha[:12], AUX_TRIES))
                    self.tries[key + ":helpmee"] = 1
                except HubError as e:
                    self.log("job %s: helpmee not set: %s" % (jid, e))
            return False
        st = self._read_pr(jid, pr, now)
        if st is None or st["head"] != sha:
            return False  # gh failed, or the Builder pushed after its request: no review of an old head
        d = os.path.join(self.state_dir, "qa", jid)
        results = os.path.join(d, "%s.md" % sha)
        try:
            with open(results, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            text = RESULTS_MISSING % results
        review = {"pr": pr, "sha": sha, "base": st["base"], "results": text,
                  "context_dir": config.context_dir(self.env),
                  "context": [(p, _read(p)) for p in config.context_files(self.env)],
                  "findings_file": os.path.join(d, "findings-%s.md" % sha)}
        self._launch_aux(jid, "qa-kevin", j, now, key, agents.prompt("qa-kevin", j, review=review))
        return True


def _read(p):
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError as e:
        return "(cannot read: %s)" % e
