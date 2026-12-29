"""Slow and repeating jobs of boards with a project manager (PM): each is one PM event, `slow:<job>` or `repeat:<job>`,
once per job and cause. The rules are in opsctl/efficiency.py; the signal is saved for `opsctl pm propose`.

Hub reads (v3.114): the lane's done jobs once per UTC day, and one job's numbers when its own slot already ran far too
long, when it ended, or when it failed twice the same way. In the hub lane also the open proposals every PROPOSALS_EVERY:
each is one event, `proposal:<id>`, for the PM of its standing board. A hub without them (404, 422) turns this off until the
listener starts again.
"""
import math

from opsctl import efficiency
from opsctl.hub import HubError, seconds
from opsctl.listen.common import ENDED, MERGE_REFUSED, update_notice
from opsctl.listen.board_pm import PM_JOB_KEYS, _about
from opsctl.listen.common import _day

WATCH_KEYS = tuple(dict.fromkeys(PM_JOB_KEYS + ("title", "agent", "estimate")))
SIGNAL_DAYS = 30
PROPOSALS_EVERY = 1800
FAILURE_MAX = 500
EVIDENCE_JOBS, EVIDENCE_MAX = 3, 3300  # of a proposal its PM is shown: the newest jobs, characters in all


def saved(d):
    """The listener's saved state, or a new one: base {day, rows}, watch {job id: ...}, signals {event key: ...},
    proposals {id: board} open at proposals_at."""
    d = d if isinstance(d, dict) else {}
    return {"base": d.get("base"), "proposals_at": d.get("proposals_at") or 0,
            **{k: dict(d.get(k) or {}) for k in ("watch", "signals", "proposals")}}


class EfficiencyMixin:
    """Methods of Listener (opsctl/listener.py); its state: efficiency (saved), efficiency_next (memory)."""

    def _efficiency(self, jobs, now):
        self._watch_jobs(jobs, now)
        if now < self.efficiency_next:
            return
        try:
            for jid, w in list(self.efficiency["watch"].items()):
                self._check_watched(jid, w, now)
            if self.lane == "hub" and self.standing_board_pm and now - self.efficiency["proposals_at"] >= PROPOSALS_EVERY:
                self._open_proposals(now)
        except HubError as e:
            old = e.status in (404, 422)
            self.efficiency_next = math.inf if old else now + MERGE_REFUSED
            self.log("slow and repeating jobs: %s%s" % (e, "; off, the hub is older than v3.114" if old else ""))

    def _watch_jobs(self, jobs, now):
        """Keep each open job of a board with a PM, its failures, and that it ended."""
        watch, opened = self.efficiency["watch"], set()
        for j in jobs:
            if not isinstance(j, dict) or j.get("flow") != "v3" or j.get("state") in ENDED or update_notice(j) or not self._has_pm(j):
                continue
            jid = str(j["id"])
            opened.add(jid)
            w = watch.setdefault(jid, {"attempts": j.get("attempts") or 0, "note": j.get("note"), "lease": None, "failures": []})
            self._failed_again(w, j, now)
            w.update(job={k: j.get(k) for k in WATCH_KEYS}, attempts=j.get("attempts") or 0, note=j.get("note"),
                     lease=seconds(j.get("lease_expires_at")), ended=False)
        for jid, w in watch.items():
            if jid not in opened and not w["ended"]:
                last = self.jobs.get(jid) or {}
                if last.get("state") in ENDED:
                    self._failed_again(w, last, now)
                w["ended"] = True

    def _failed_again(self, w, job, now):
        """A lease that ran out leaves the note of the failure before it, so it is told by the time it last had."""
        if (job.get("attempts") or 0) <= w["attempts"]:
            return
        text = job.get("note")
        if text == w["note"] and w["lease"] is not None and w["lease"] <= now:
            text = efficiency.LEASE_RAN_OUT
        cause = efficiency.repeat_cause(text)
        if cause in w["failures"]:
            w["repeat"] = [cause, str(text)[:FAILURE_MAX]]
        elif cause:
            w["failures"].append(cause)

    def _check_watched(self, jid, w, now):
        job, slot = w["job"], self.slots.get(jid) or {}
        if job.get("project_id") and job["project_id"] not in self.project_modes:
            return  # right after a start: whether the board has a PM is not known yet
        minutes = 0
        if slot.get("role") == "builder" and slot.get("state") == "running" and slot.get("started_at"):
            minutes = (now - slot["started_at"]) / 60
        if w.get("repeat"):
            cause, text = w["repeat"]
            rows, numbers = self._similar_jobs(now), self._numbers(jid, minutes)
            found = efficiency.signal(cause, job, numbers, rows, "Failed twice with: %s\n" % text)
            self._signal("repeat", jid, job, found, "Job %s failed twice the same way." % jid, now)
            del w["repeat"]
        if not w.get("slow") and (w["ended"] or minutes):
            rows = self._similar_jobs(now)
            if efficiency.comparable(job, rows) if w["ended"] else efficiency.builds_too_long(job, minutes, rows):
                found = efficiency.slow(job, self._numbers(jid, minutes), rows)
                if found:
                    self._signal("slow", jid, job, found, "Job %s is far beyond similar jobs." % jid, now)
                w["slow"] = True
        if w["ended"]:
            del self.efficiency["watch"][jid]

    def _similar_jobs(self, now):
        base, day = self.efficiency["base"], _day(now)
        if not base or base["day"] != day:
            rows = [{k: r.get(k) for k in efficiency.ROW_KEYS} for r in self.hub.job_numbers()]
            base = self.efficiency["base"] = {"day": day, "rows": rows}
            self.efficiency["signals"] = {k: s for k, s in self.efficiency["signals"].items()
                                          if now - s["at"] < SIGNAL_DAYS * 86400}
        return base["rows"]

    def _numbers(self, jid, minutes):
        """The job's numbers on the hub; the hub has the build minutes of its ended runs, `minutes` are the running one's."""
        numbers = next(iter(self.hub.job_numbers(jid)), {})
        if numbers and minutes:
            numbers["builder_minutes"] = round((numbers["builder_minutes"] or 0) + minutes, 1)
        return numbers

    def _signal(self, kind, jid, job, found, line, now):
        key = "pm:%s:%s:%s" % (kind, jid, found["cause"])
        if key in self.efficiency["signals"] or not self._has_pm(job):
            return
        self.efficiency["signals"][key] = dict(found, job_id=jid, at=now)
        self._pm_event(key, "%s:%s" % (kind, jid), job, jid, line, _about(job, found["evidence"]), now)

    def _open_proposals(self, now):
        found = self.hub.efficiency_proposals()
        self.efficiency.update(proposals_at=now, proposals={p["id"]: p["board_id"] for p in found})
        for p in found:
            job, event = self.pm_jobs.get(p["board_id"]), "proposal:%s" % p["id"]
            if not job or not self._has_pm(job):
                self.log("%s waits: board %s has no project manager or no job here yet" % (event, p["board_id"]))
                continue
            shown = p["evidence"][-EVIDENCE_JOBS:]
            evidence = "\n\n".join("Job %s:\n%s" % (e["job_id"], e["text"][:EVIDENCE_MAX // len(shown)]) for e in shown)
            self._pm_event("pm:%s" % event, event, job, p["id"], "Proposal %s, from %d jobs; expected saving %g min and %g USD." % (
                p["id"], len(p["evidence"]), p["saving"]["minutes"], p["saving"]["usd"]),
                _about(p, "Cause: %s\n\n%s" % (p["cause"], evidence)), now)
