"""What waits for a board's project manager because only he raises something to the owner (docs/hub/pm.md, "Ways to the
owner"; opsctl/owner_path.py): each open marked question and each item kept on this device is one event of its board, saved in
pm_q. What RETURNS runs left open the system raises itself, once. Reads the job list the poll has already."""
import time

from opsctl import agents, limits, managed, owner_path
from opsctl.hub import HubError
from opsctl.listen.common import MERGE_REFUSED, _open_questions, update_notice

RETURNS = 2  # PM runs on one problem or item
ITEM = "pm:owner:"  # starts the pm_q and tries key of an item; its problem in pm_tries is the event
SHARED = 5  # items of one board in one run


def problem(ref):
    return "owner:" + ref


class OwnerItemsMixin:
    """Methods of Listener (opsctl/listener.py); no state of its own beside board_pm's."""

    def _pm_takes(self, jid, job, now=None):
        """What is for the owner goes to a PM. None while the project's mode, or whether the hub has the board routes, is
        not known: the caller keeps what it has and comes back."""
        if job.get("flow") != "v3" or owner_path.asks_owner_himself(job):
            return False
        pid = job.get("project_id")
        if not pid and job.get("board_id") and self.standing_board_pm and self.pm_routes is None:
            return None
        if pid and pid not in self.project_modes:
            try:
                managed.mode(self, job, time.time() if now is None else now)
            except HubError as e:
                self.log("job %s: the mode of project %s is not readable: %s" % (jid, pid, e))
                return None
        return self._has_pm(job)

    def _owner_items(self, jobs, now):
        listed = {str(j["id"]): j for j in jobs if isinstance(j, dict) and j.get("flow") == "v3" and not update_notice(j)}
        kept = owner_path.items(self.state_dir)
        for jid, j in listed.items():
            asked_here = jid in self.qsteven if j.get("state") == "needs_answers" \
                else jid in self.slots or not j.get("lease_expires_at")
            for q in _open_questions(j) if asked_here else ():
                m = owner_path.marked(q)
                if m and q["id"] not in kept:
                    self._owner_item(q["id"], {"job": jid, "question": q["id"], "kind": m[0], "text": m[1]}, j, now)
        for name, item in kept.items():
            self._owner_item(name, item, listed.get(item["job"]), now)

    def _owner_item(self, ref, item, job, now):
        key, e = ITEM + ref, self.pm_q.get(ITEM + ref)
        self.pm_seen.add(key)
        if e and job and agents.board_id(e["job"]) != agents.board_id(job):  # it moved with its job
            del self.pm_q[key]
        if key in self.pm_q or now < self.recover_next.get(key, 0) \
                or any(key in [a.get("key")] + a.get("also", []) for a in self.aux.values()):
            return
        job = self._fresh(item["job"]) if job is None else job
        if job is False:
            return
        if item.get("note"):
            self._send_note(ref, item, job, now)
            return
        if not item.get("question") and (job is None or item["kind"] != "owner-step" and job.get("state") in ("done", "cancelled")):
            self.log("job %s is over; dropped for the project manager: %s" % (item["job"], item["text"][:200]))
            owner_path.drop(self.state_dir, ref)
            return
        pm, ran = self._pm_takes(item["job"], job, now), self.pm_tries.get(problem(ref), 0)
        if pm is None:
            return
        if not pm or ran >= RETURNS:
            self._raise_item(ref, item, now, "left open after %d runs" % ran if pm else "no project manager runs on this board")
            return
        self.tries.pop(key, None)
        event = "%s:%s" % ("question" if item["kind"] == "question" else "owner", ref)
        self._pm_event(key, event, job, ref, "Job %s (%s) has something for the owner (%s). You settle it, or raise it." % (
            item["job"], agents._one(job.get("state"), 20), item["kind"]), "%s\n\n%s" % (job.get("title") or "", item["text"]))
        self.pm_q[key]["problem"] = problem(ref)

    def _send_note(self, ref, item, job, now):
        """The PM raised it while another HELPMEE was open on the job (owner_path.keep_note)."""
        if job is None or item.get("question") and not any(
                q["id"] == item["question"] and owner_path.marked(q) for q in _open_questions(job)):
            self.log("job %s: no longer open, so not raised to the owner: %s" % (item["job"], item["note"][:200]))
            owner_path.drop(self.state_dir, ref)
        elif any(f.get("kind") == "helpmee" and not f.get("cleared_at") for f in job.get("flags") or []):
            if job.get("state") in ("done", "cancelled"):  # not in the poll's list: read again later
                self.recover_next[ITEM + ref] = now + MERGE_REFUSED
        else:
            self._raise_item(ref, item, now, "in the project manager's words", item["note"])

    def _raise_item(self, ref, item, now, why, note=None):
        key = ITEM + ref
        try:
            done = owner_path.raise_to_owner(self.hub, item, note or "%s project manager: %s" % (limits.PREFIX, why))
        except HubError as e:
            self.log("job %s: not raised to the owner: %s" % (item["job"], e))
            done = False
        if not done:  # another HELPMEE is open on the job, or the hub is down
            self.recover_next[key] = now + MERGE_REFUSED
            return
        self.log("job %s: raised to the owner by the system, %s" % (item["job"], why))
        self.pm_tries.pop(problem(ref), None)
        if note or not item.get("question"):
            owner_path.drop(self.state_dir, ref)

    def _items_with(self, key, board):
        """The board's other waiting items, which go into the run of the item `key`."""
        if not key.startswith(ITEM):
            return []
        return [k for k, e in self.pm_q.items() if k != key and k.startswith(ITEM) and k in self.pm_seen
                and agents.board_id(e["job"]) == board][:SHARED - 1]
