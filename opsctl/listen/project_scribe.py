"""project-scribe runs (hub v3.27 projects): one per trigger, keyed in the saved tries so none runs twice.

Triggers: a merged `section` or `change` job this device held (_merged), and, on a slower project poll, a `failed`
section of an active project and an owner's edit of an active project's sections. A trigger stays in scribe_q
(saved) until its run ends: it waits out the usage limit or another scribe of the same job, and a run the limit
stopped runs again after the reset.
shortcut: every device of the lane runs the project poll (b, c); one device per lane today, a hub claim when not.
"""
import hashlib
import json

from opsctl import agents
from opsctl.hub import HubError, quota_line
from opsctl.listen import fast_fix

PROJECT_EVERY = 120  # seconds between project polls
FULL_EVERY = 1800  # seconds: an unchanged project is still fetched this often (a trigger whose start failed)
JOB_KEYS = ("id", "lane", "repo", "related_repos", "project_id", "project_role", "section_key", "state")
SECTION_KEYS = ("key", "title", "summary", "repo", "related_repos", "depends_on")


def row_signature(summary):
    """hub v3.34: what a GET /projects row says changed; None from an older hub (no change_seq), so always fetch.
    The section counts catch a section whose job failed, which logs no change."""
    if "change_seq" not in summary:
        return None
    return [summary.get(k) for k in ("updated_at", "doc_version", "change_seq", "sections")]


def sections_hash(sections):
    """The owner-editable part of a plan: a hub state change (a section's job) does not change it."""
    plan = [{k: s.get(k) for k in SECTION_KEYS} for s in sections or []]
    return hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()[:16]


class ScribeMixin:
    """Methods of Listener (opsctl/listener.py); its state: scribe_q, project_seen, project_next, project_rows."""

    def _scribe(self, key, job, trigger, now):
        if key in self.tries or key in self.scribe_q:
            return
        self.scribe_q[key] = {"job": {k: job.get(k) for k in JOB_KEYS}, "trigger": trigger}
        self._scribe_start(now)

    def _scribe_start(self, now):
        for key, e in list(self.scribe_q.items()):
            jid = str(e["job"]["id"])
            if self._aux_running(jid, "scribe"):
                continue
            if self.tries.get(key):  # it ran, or failed to prepare or launch (logged, not retried); a usage-limit stop gave the try back
                del self.scribe_q[key]
                continue
            self._launch_aux(jid, "scribe", e["job"], now, key, agents.prompt("scribe", e["job"], extra=e["trigger"]))

    def _scribe_merged(self, jid, job, now):
        if job.get("project_id") and job.get("project_role") in ("section", "change"):
            prs = [u for u in [job.get("pr_url")] + list(job.get("pr_urls") or []) if agents.PR_URL.fullmatch(str(u))]
            what = "section %s" % agents._one(job.get("section_key"), 40) if job.get("section_key") else "change job"
            self._scribe("scribe:merged:%s" % jid, job, "Job %s (%s) merged. Its PRs: %s. Update the doc with what it "
                         "changed and post a `job` change." % (jid, what, ", ".join(sorted(set(prs))) or "none"), now)

    def _scribe_projects(self, now):
        if now < self.project_next:
            return
        self.project_next = now + PROJECT_EVERY
        try:
            active = self.hub.list_projects(state="active")
        except HubError as e:  # a hub before v3.27 has no projects: nothing to watch
            if e.quota:
                self.project_next = now + e.quota_wait(now)
                self.log(quota_line(self.project_next - now))
            else:
                self.log("projects not read: %s" % e)
            return
        self._fast_fixes_stopped({s["id"] for s in active})
        for summary in active:
            if "mode" in summary:  # not in the rows of an older hub
                self.project_modes[summary["id"]] = (now, summary["mode"])
            sig, last = row_signature(summary), self.project_rows.get(summary["id"])
            if sig is not None and last and last[0] == sig and now - last[1] < FULL_EVERY:
                continue
            try:
                p = self.hub.get_project(summary["id"])
            except HubError as e:
                self.log("project %s not read: %s" % (summary.get("id"), e))
                continue
            self.project_rows[summary["id"]] = (sig, now)
            self.project_modes[p["id"]] = (now, p.get("mode"))
            self._scribe_failed(p, now)
            self._scribe_edited(p, now)
            p["fast_fix_faults"] = [x for e in self._fast_fixes_of(p) for x in fast_fix.faults(e, now)]
            self._manager_check(p, now)

    def _scribe_failed(self, p, now):
        for s in p.get("sections") or []:
            j = s.get("job") or {}
            if s.get("state") != "failed" or not j.get("id"):
                continue
            job = {"id": j["id"], "lane": p.get("lane"), "repo": s.get("repo"), "related_repos": s.get("related_repos"),
                   "project_id": p["id"], "project_role": "section", "section_key": s.get("key"), "state": j.get("state")}
            self._scribe("scribe:failed:%s" % j["id"], job, "The project's section %s failed (job %s, %s). Note in the doc that it "
                         "failed and what it blocks, and post a `scope` change." % (
                             agents._one(s.get("key"), 40), j["id"], agents._one(j.get("state"), 20)), now)

    def _scribe_edited(self, p, now):
        h = sections_hash(p.get("sections"))
        seen = self.project_seen.get(p["id"])
        self.project_seen[p["id"]] = h
        plan = next((j for j in p.get("jobs") or [] if j.get("project_role") == "plan"), None)
        if seen is None or seen == h or not plan:
            return
        job = {"id": plan["id"], "lane": p.get("lane"), "repo": (p.get("repos") or [None])[0], "project_id": p["id"],
               "project_role": "plan", "state": plan.get("state")}
        self._scribe("scribe:sections:%s:%s" % (p["id"], h), job, "The owner edited the project's sections. Update the "
                     "doc's plan to match them and post a `scope` change.", now)
