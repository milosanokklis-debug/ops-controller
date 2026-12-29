"""On a board with a project manager (PM) only the PM raises something to the owner (docs/hub/pm.md, "Ways to the owner").

What an agent or the listener has for the owner becomes an item for the PM: a `steven` question on the job whose first line
is the mark `FOR THE PM (<kind>)`, then the original text (ops-hub contract v3.121, src/owner-path.ts). What the hub takes
no question for stays on this device, one file each in $OPSCTL_STATE_DIR/pm-items, until the PM had it.
"""
import hashlib
import json
import os
import re
import time

from opsctl import settings, state
from opsctl.hub import MAX_TEXT, HubError
from opsctl.proof import Refused

MARK = re.compile(r"FOR THE PM \(([a-z-]+)\)(?: (\{[^\n]*\}))?\n")
MARK_MAX = 60  # a mark without args: what a gate compares word for word must fit in one question with it
OWNER_ONLY = ("new-repo", "direction", "sign-in", "confirm", "branch-repair", "ref-delete", "connection")
PLANNING = ("draft", "qualifying", "needs_answers")
ITEMS = "pm-items"
HANDED = "the project manager has it now, and only the project manager asks the owner"
END_TURN = HANDED + ". End your turn; the answer comes back to this job\n"


def mark(kind, text, args=None):
    return "FOR THE PM (%s)%s\n%s" % (kind, " " + json.dumps(args, sort_keys=True) if args else "", text)


def marked(q):
    """(kind, args, original text) of a question that waits for the PM, else None."""
    m = MARK.match(str(q.get("text") or "")) if q.get("audience") == "steven" else None
    return m and (m.group(1), json.loads(m.group(2) or "{}"), q["text"][m.end():])


def owner_text(q):
    """What the question asks the owner, himself or through the PM; "" for one that is BigBossSteven's."""
    item = marked(q)
    return item[2] if item else str(q.get("text") or "") if q.get("audience") == "owner" else ""


def board_has_pm(job, project_mode, standing):
    """The one rule. standing: this lane's standing boards have a PM (setting standing_board_pm, hub v3.109)."""
    if job.get("project_id"):
        return project_mode == "managed"
    return bool(standing and job.get("board_id"))


def asks_owner_himself(job):
    """Before Start project the planner talks to the owner, and a PLAN job is planned with him."""
    return job.get("project_role") == "plan" or (job.get("drive") == "plan" and job.get("state") in PLANNING)


def has_pm(hub, job, env):
    """board_has_pm for an agent's command. HubError when the project cannot be read: nothing is sent, the agent retries."""
    if job.get("flow") != "v3":
        return False
    mode, standing = None, False
    if job.get("project_id"):
        try:
            mode = hub.project_mode(job["project_id"])
        except HubError as e:
            if e.status != 404:  # a hub without boards has no managed projects
                raise
    elif job.get("board_id"):
        try:
            standing = settings.load(env)["standing_board_pm"]
        except settings.SettingsError as e:
            raise Refused(str(e))
        standing = standing and (state.load(env.get("OPSCTL_STATE_DIR") or "").get("listener") or {}).get("pm_routes")
    return board_has_pm(job, mode, standing)


def hand_over(hub, job, kind, text, env, args=None, waits=True):
    """True when the PM got the item, False when the caller asks the owner as before: no PM, or a hub before v3.121.
    waits: the job waits for the answer; else the item stays on this device and the job goes on."""
    if not job or asks_owner_himself(job) or not has_pm(hub, job, env):
        return False
    if waits:
        if any(q.get("answer") is None and (marked(q) or ("",))[0] == kind and owner_text(q) == text for q in job.get("questions") or []):
            return True
        try:
            if hub.ask(job["id"], mark(kind, text, args), audience="steven") is not False:
                return True
        except HubError as e:
            if e.status not in (409, 422):
                raise
        if job.get("state") == "qualifying":
            return False
    keep(env["OPSCTL_STATE_DIR"], job, kind, text, args)
    return True


def keep(state_dir, job, kind, text, args=None):
    """Write the item once; the listener makes it an event of the job's board."""
    d = os.path.join(state_dir, ITEMS)
    os.makedirs(d, mode=0o700, exist_ok=True)
    name = hashlib.sha256(json.dumps([job["id"], kind, text]).encode()).hexdigest()[:16]
    path = os.path.join(d, name + ".json")
    if os.path.exists(path):
        return
    with open(path + ".tmp", "w") as f:
        json.dump({"job": job["id"], "kind": kind, "text": text, "args": args or {}, "at": time.time()}, f)
    os.replace(path + ".tmp", path)


def items(state_dir):
    """{name: item} of what this device keeps for the PM, oldest first."""
    d, found = os.path.join(state_dir, ITEMS), {}
    for name in os.listdir(d) if os.path.isdir(d) else ():
        if name.endswith(".json"):
            with open(os.path.join(d, name)) as f:
                found[name[:-len(".json")]] = json.load(f)
    return dict(sorted(found.items(), key=lambda i: i[1]["at"]))
