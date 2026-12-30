"""Fast fixes of AI-managed projects (hub v3.115; the commands: opsctl/fastfix.py). The listener merges the fast PR, the
undo PR and the permanent PR DevOps opened once CI is really green, and keeps the hub's record in step with GitHub.

The records come with the project reads of project_scribe.py: no hub poll of their own. Each minute the open fast or undo
PR is read once, a permanent PR every 10 minutes. After a fast PR merged, a devops flag (FLAG) asks for the permanent PR;
what stays wrong is a PM event of its project, `fast-fix:<id>:<what>:<day>` (faults(), board_pm.py).
"""
import json

from opsctl import agents, ci
from opsctl.hub import HubError, seconds
from opsctl.listen.common import CI_EVERY, _active, _day

FLAG = "Fast fix merged, its permanent PR is missing: "  # starts the devops flag that board_pm lets through to DevOps
PERMANENT_EVERY = 600  # seconds between reads of a permanent PR, and before a refused flag or merge is tried again
MOVED_AFTER = 300      # a head DevOps just pushed is on the record by then
UNCHECKED_AFTER = 1800
MISSING_AFTER = 2 * 3600
STUCK_AFTER = 2 * 3600  # a fast or undo PR still open: a check that never ends, or gh cannot read it
DAY = 24 * 3600
MERGE_REFUSALS = 2     # GitHub may refuse once while it recomputes the PR
KEYS = ("state", "fast_sha", "permanent_pr", "permanent_sha", "undo_pr", "undo_sha")


def ready(view, sha, required=()):
    """Whether a PR view (ci.VIEW_FIELDS) may be merged at sha: open, no draft, no check failing or pending and at least
    one that succeeded; without required checks ci.read calls no checks or only skipped ones green. required: as in ci.read."""
    st = ci.read(view, required)
    passed = any("SUCCESS" in (c.get("conclusion"), c.get("state")) for c in view["statusCheckRollup"])
    return st["open"] and not st["draft"] and st["head"] == sha and st["status"] == "green" and passed


def faults(e, now):
    """[(fault key, one line, what GitHub said or "")] of one record, for project_manager.faults. e: its entry in
    Listener.fast_fixes. What GitHub said is data: a check name is text from the repo."""
    f, day = e["f"], _day(now)
    out = [(what, "%s: %s" % (pr, line), said) for pr, (what, line, said) in e["fault"].items() if pr in _prs(f)]
    waits = f["fast_pr"] if f["state"] == "open" else f["undo_pr"] if f["state"] == "merged" else None
    if waits and not out and now - (seconds(f["updated_at"]) or now) >= STUCK_AFTER:
        out.append(("stuck", "%s is still open after two hours: a check does not end, or gh cannot read the PR" % waits, ""))
    if f["state"] == "dropped" and now - (seconds(f["ended_at"]) or 0) < DAY:
        day = _day(seconds(f["ended_at"]))
        out = [("closed", "its fast PR %s was closed unmerged" % f["fast_pr"], "")]
    if f["state"] == "merged" and not f["undo_pr"]:
        if not f["permanent_pr"] and (e.get("flag") == "refused" or now - (seconds(f["merged_at"]) or now) >= MISSING_AFTER):
            out.append(("no-permanent", "%s is merged and no permanent PR follows it" % f["fast_pr"], ""))
        if f["permanent_pr"] and now - (seconds(f["permanent_at"]) or now) >= DAY:
            out.append(("permanent-open", "its permanent PR %s is open for more than a day" % f["permanent_pr"], ""))
    return [("fast-fix:%s:%s:%s" % (f["id"], what, day), "Fast fix %s (job %s): %s." % (f["id"], f["job_id"], line), said)
            for what, line, said in out]


def _prs(f):
    """The PRs that still decide how the record ends."""
    return {"open": [f["fast_pr"]], "merged": [f["undo_pr"] or f["permanent_pr"]]}.get(f["state"], [])


def _entry(f, old=None):
    """f: the hub's record. next: PR -> when it may be read again; fault: PR -> [what, line, said]; told: the faults
    seen; moved, refusals, merge_next: PR -> since when, how often, not before. Set when needed: flag, flag_next, stopped."""
    return dict(old or {"next": {}, "fault": {}, "told": [], "moved": {}, "refusals": {}, "merge_next": {}}, f=f)


class FastFixMixin:
    """Methods of Listener (opsctl/listener.py); its state: fast_fixes (saved)."""

    def _fast_fixes_of(self, p):
        """Take over the records of a project that was just read; returns the entries of all it lists."""
        rows = (p.get("fast_fixes") or []) if p.get("mode") == "managed" else []
        entries = [_entry(f, self.fast_fixes.get(f["id"])) for f in rows]
        for fid in [k for k, e in self.fast_fixes.items() if e["f"]["project_id"] == p["id"]]:
            del self.fast_fixes[fid]
        self.fast_fixes.update({e["f"]["id"]: e for e in entries if e["f"]["state"] in ("open", "merged")})
        return entries

    def _fast_fixes_stopped(self, active):
        """The record of a project that is not active any more is only kept in step with GitHub, at the slow pace."""
        for e in self.fast_fixes.values():
            e["stopped"] = e["f"]["project_id"] not in active

    def _fast_fix_pass(self, now):
        for fid, e in list(self.fast_fixes.items()):
            try:
                self._fast_fix(e, now)
            except (HubError, ValueError) as err:
                self.log("fast fix %s: %s" % (fid, err))
            if e["f"]["state"] not in ("open", "merged"):
                del self.fast_fixes[fid]
            found = [key for key, *_ in faults(e, now)]
            if set(found) - set(e["told"]):
                self.project_rows.pop(e["f"]["project_id"], None)  # the next project poll reads it, and the PM hears it
            e["told"] = found

    def _fast_fix(self, e, now):
        f = e["f"]
        if f["state"] == "open":
            self._fast_pr(e, f["fast_pr"], f["fast_sha"], "merged", now)
            return
        if f["permanent_pr"]:
            self._fast_pr(e, f["permanent_pr"], None if f["undo_pr"] else f["permanent_sha"], "closed", now, PERMANENT_EVERY)
        if e["f"]["state"] == "merged" and f["undo_pr"]:
            self._fast_pr(e, f["undo_pr"], f["undo_sha"], "undone", now)
        elif not f["permanent_pr"] and not e.get("stopped"):
            self._fast_flag(e, now)

    def _fast_pr(self, e, pr, sha, then, now, every=CI_EVERY):
        """Read one PR when it is due: the record moves to `then` once it is merged. sha: the head this listener may merge,
        None for a PR that is only watched."""
        view = self._fast_view(e, pr, now, every)
        if view is None:
            return
        required = self._reads(now).required(agents.pr_repo(pr), view["baseRefName"])
        st = ci.read(view, required)
        if st["merged"]:
            self._fast_move(e, then)
        elif not st["open"] and then == "merged":
            self._fast_move(e, "dropped")
        else:
            fault = self._fast_fault(e, pr, sha, st, ready(view, sha, required), now)
            e["fault"].pop(pr, None)
            if fault:
                e["fault"][pr] = list(fault)

    def _fast_view(self, e, pr, now, every):
        if now < e["next"].get(pr, 0):
            return None
        e["next"][pr] = now + (PERMANENT_EVERY if e.get("stopped") else every)
        rc, text = self.gh(agents.pr_repo(pr), ci.view_argv(pr))
        if rc != 0:
            self.log("fast fix %s: cannot read %s (gh rc %s: %s)" % (e["f"]["id"], pr, rc, text))
            return None
        return json.loads(text)

    def _fast_fault(self, e, pr, sha, st, mergeable, now):
        """(what, line, what GitHub said) of what keeps an open PR from merging, None when nothing does or it was just merged."""
        if not st["open"]:
            return "closed", "it was closed unmerged", ""
        if sha is None:
            return None
        if st["head"] != sha:
            if now - e["moved"].setdefault(pr, now) < MOVED_AFTER:
                return None
            return "moved", "its head is %s, not the recorded %s" % (st["head"][:7], sha[:7]), ""
        e["moved"].pop(pr, None)
        if st["status"] == "conflict":
            return "conflict", "it conflicts", ""
        if st["status"] == "red":
            return "red", "red CI", agents._one("failing: " + ", ".join(str(c["name"]) for c in st["failing"]))
        if mergeable:
            return self._fast_merge(e, pr, sha, now)
        if (st["draft"] or st["status"] == "green") and now - (seconds(e["f"]["updated_at"]) or now) >= UNCHECKED_AFTER:
            return "no-check", "it is a draft" if st["draft"] else "no check succeeded on it", ""
        return None

    def _fast_merge(self, e, pr, sha, now):
        """Merge pr at sha when the hub's record still says so. The next read of the PR moves the record."""
        if now < e["merge_next"].get(pr, 0):
            return e["fault"].get(pr)
        f = e["f"]
        p = self.hub.get_project(f["project_id"])
        fresh = next((x for x in p.get("fast_fixes") or [] if x["id"] == f["id"]), None)
        if p.get("mode") != "managed" or p.get("state") != "active" or fresh is None:
            e["merge_next"][pr] = now + PERMANENT_EVERY
            return None
        if any(fresh[k] != f[k] for k in KEYS):
            e["f"] = fresh
            return None
        if pr == f["undo_pr"] and f["permanent_pr"]:  # a person may have merged it since its last read
            e["next"].pop(f["permanent_pr"], None)
            view = self._fast_view(e, f["permanent_pr"], now, PERMANENT_EVERY)
            if view is None:  # tried again here in ten minutes, so the read of its own waits longer
                e["merge_next"][pr], e["next"][f["permanent_pr"]] = now + PERMANENT_EVERY, now + 2 * PERMANENT_EVERY
                return None
            if ci.read(view)["merged"]:
                e["next"][f["permanent_pr"]] = 0
                return None
        rc, said = self.gh(agents.pr_repo(pr), ["pr", "merge", pr, "--squash", "--match-head-commit", sha])
        self.log("fast fix %s: merge of %s at %s: %s" % (f["id"], pr, sha[:7], "done" if rc == 0 else said))
        e["refusals"][pr] = 0 if rc == 0 else e["refusals"].get(pr, 0) + 1
        if e["refusals"][pr] < MERGE_REFUSALS:
            return None
        e["merge_next"][pr] = now + PERMANENT_EVERY
        return "refused", "GitHub refuses the merge", agents._one(said)

    def _fast_move(self, e, state):
        e["f"] = self.hub.set_fast_fix(e["f"]["id"], {"state": state})
        self.log("fast fix %s is %s" % (e["f"]["id"], state))

    def _fast_flag(self, e, now):
        """Ask DevOps for the permanent PR, once. The hub keeps an older devops flag instead: asked again when that is gone."""
        if e.get("flag") or now < e.get("flag_next", 0):
            return
        f = e["f"]
        reason = ("%s%s (%s). Run `opsctl job fast-fix permanent --id %s --dir <checkout> --title <t>`, or `opsctl job fast-fix "
                  "undo --id %s --reason <why>`." % (FLAG, f["fast_pr"], f["reason"], f["id"], f["id"]))
        e["flag_next"] = now + PERMANENT_EVERY
        try:
            shown = _active(self.hub.set_flag(f["job_id"], "devops", reason) or {}, "devops")
        except HubError as err:
            if err.status in (403, 404, 409, 422):  # such as a job that is done
                e["flag"] = "refused"
            self.log("fast fix %s: devops flag on job %s not set: %s" % (f["id"], f["job_id"], err))
            return
        if shown and str(shown.get("reason")).startswith(FLAG + f["fast_pr"]):
            e["flag"] = "set"
