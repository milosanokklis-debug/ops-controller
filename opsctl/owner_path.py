"""On a board with a project manager (PM) only the PM raises something to the owner (docs/hub/pm.md, "Ways to the owner").

What an agent or the listener has for the owner becomes an item for the PM: a `steven` question on the job whose first line
is the mark `FOR THE PM (<kind>)`, then the original text (ops-hub contract v3.122, src/owner-path.ts). What would have been
a HELPMEE flag, a button or a to-do, and what the hub takes no question for, stays on this device, one file each in
$OPSCTL_STATE_DIR/pm-items, until the PM settled or raised it; all but a to-do hold the job as a HELPMEE does (holds).
"""
import contextlib
import hashlib
import json
import os
import re
import time

from opsctl import settings, state
from opsctl.hub import MAX_TEXT, HubError
from opsctl.proof import Refused

MARK = re.compile(r"FOR THE PM \(([a-z-]+)\)\n")
MARK_MAX = 60  # what a gate compares word for word must fit in one question with it
EXACT = ("new-repo", "direction", "sign-in", "confirm")  # a gate compares their text word for word: nothing is added to it
OWNER_ONLY = EXACT + ("infra", "branch-repair", "ref-delete", "connection", "imagegen")
TEXT_FIRST = EXACT + ("connection",)  # a gate, or the hub, knows their HELPMEE by how it starts
REASON_MAX = 2000  # the hub's cap on a HELPMEE
RAISED = re.compile(r"(?:^|\n\n)PM(?: limit)?: ")  # in a HELPMEE the PM raised, or the system for him
WHY_MAX = 1000  # the hub's cap on the reason of a branch repair or deletion
PLANNING = ("draft", "qualifying", "needs_answers")
ITEMS = "pm-items"
HANDED = "the project manager has it now, and only the project manager asks the owner"
END_TURN = HANDED + ". End your turn; the answer comes back to this job\n"


def mark(kind, text):
    return "FOR THE PM (%s)\n%s" % (kind, text)


def marked(q):
    """(kind, original text) of a question that waits for the PM, else None."""
    m = MARK.match(str(q.get("text") or "")) if q.get("audience") == "steven" else None
    return m and (m.group(1), q["text"][m.end():])


def owner_text(q):
    """What the question asks the owner, himself or through the PM; "" for one that is BigBossSteven's."""
    item = marked(q)
    return item[1] if item else str(q.get("text") or "") if q.get("audience") == "owner" else ""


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


def _asked(job, text):
    """The PM or the owner has this very item already: a question still open, or a HELPMEE raise_to_owner wrote. Words that only
    occur in another item are no match: that item would be lost."""
    return any(q.get("answer") is None and (owner_text(q) + "\n\nPM").startswith(text + "\n\nPM") for q in job.get("questions") or []) \
        or any(f.get("kind") == "helpmee" and not f.get("cleared_at") and _raised(str(f.get("reason")), text)
               for f in job.get("flags") or [])


def _raised(reason, text):
    """reason is text with the PM's note after it, or before it (raise_to_owner); at the hub's cap the end of text is missing."""
    notes = list(RAISED.finditer(reason))
    found = [reason[:notes[-1].start()]] if notes else []
    if notes and not notes[0].start():
        found.append(reason.partition("\n\n")[2])
    return text in found or len(reason) >= REASON_MAX and any(t and text.startswith(t) for t in found)


def hand_over(hub, job, kind, text, env, args=None, waits=True):
    """True when the PM got the item, False when the caller asks the owner as before: no PM, or a hub before v3.122.
    waits: as a question the agent waits for. args: what the owner's button or to-do needs."""
    if not job or asks_owner_himself(job) or not has_pm(hub, job, env):
        return False
    if _asked(job, text):
        return True
    if waits:
        try:
            if hub.ask(job["id"], mark(kind, text), audience="steven") is not False:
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
    name = _name(job["id"], kind, text)
    if name not in items(state_dir):
        _write(state_dir, name, {"job": job["id"], "kind": kind, "text": text, "args": args or {}, "at": time.time()})


def keep_note(state_dir, item, note, name=None):
    """The PM raised the item, but another HELPMEE is open: the listener sends it with this note once that one is cleared.
    name: the kept item's, or the id of its question; a HELPMEE of the PM's own has none yet."""
    _write(state_dir, name or _name(item["job"], item["kind"], note), {"at": time.time(), **item, "note": note})


def _name(jid, kind, text):
    return hashlib.sha256(json.dumps([jid, kind, text]).encode()).hexdigest()[:16]


def _write(state_dir, name, item):
    d = os.path.join(state_dir, ITEMS)
    os.makedirs(d, mode=0o700, exist_ok=True)
    path = os.path.join(d, name + ".json")
    with open(path + ".tmp", "w") as f:
        json.dump(item, f)
    os.replace(path + ".tmp", path)


def items(state_dir):
    """{name: item} of what this device keeps for the PM, oldest first."""
    d, found = os.path.join(state_dir, ITEMS), {}
    for name in os.listdir(d) if os.path.isdir(d) else ():
        if name.endswith(".json"):
            with contextlib.suppress(FileNotFoundError), open(os.path.join(d, name)) as f:  # the PM's command dropped it
                found[name[:-len(".json")]] = json.load(f)
    return dict(sorted(found.items(), key=lambda i: i[1]["at"]))


def drop(state_dir, name):
    """The kept item is settled, or the owner has it."""
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(state_dir, ITEMS, name + ".json"))


def holds(state_dir):
    """The jobs a kept item holds, as a HELPMEE would."""
    return {i["job"] for i in items(state_dir).values() if i["kind"] != "owner-step"}


def helpmee(hub, jid, reason):
    """Set a HELPMEE. False when the hub keeps an older one that is still open instead."""
    job = hub.set_flag(jid, "helpmee", reason) or {}
    return any(f.get("kind") == "helpmee" and not f.get("cleared_at") and str(f.get("reason"))[:1000] == reason[:1000]
               for f in job.get("flags") or [])


def raise_to_owner(hub, item, note):
    """The owner gets an item in the form its kind has: the question itself, the button, the to-do or a HELPMEE; on a done job,
    where the hub takes no HELPMEE, a to-do. False while another HELPMEE is open on the job. item: {job, kind, text, args} and
    `question`, its id, when it is one."""
    jid, kind, text, args = item["job"], item["kind"], item["text"], item.get("args") or {}
    note = re.sub(r"\n\s*\n", "\n", note)  # the first blank line ends the note: _raised
    lead = note if note.startswith("PM limit:") else "PM: " + note
    led = lambda t: "%s\n\n%s" % (lead, t) if t else lead
    if item.get("question"):
        try:
            hub.raise_question(item["question"], note)
        except HubError as e:
            if e.status == 409:
                return False
            if e.status != 404:
                raise
            if hub.ask(jid, text if kind in EXACT else led(text), audience="owner") is False:  # a hub before v3.122
                raise HubError("ask refused")
            hub.answer(item["question"], "Escalated to the owner as HELPMEE. Wait for the owner's answer.")
        return True
    try:
        if kind == "owner-step":
            hub.add_owner_todo(jid, dict(args, steps=led(args["steps"])))
            return True
        if kind in ("branch-repair", "ref-delete"):
            hub.ask_branch_repair(jid, dict(args, why=led(args["why"])[:WHY_MAX]))
            return True
    except HubError as e:
        if e.status not in (404, 409, 422):
            raise  # refused: he still hears of it, without the button
    try:
        return helpmee(hub, jid, "%s\n\n%s" % (text[:REASON_MAX - len(lead) - 2], lead) if kind in TEXT_FIRST else led(text))
    except HubError as e:
        if e.status != 409:
            raise
    hub.add_owner_todo(jid, {"fingerprint": "pm-" + _name(jid, kind, text or note), "title": (text or note).strip().splitlines()[0][:200],
                             "steps": led(text), "blocks": "Nothing in the hub: the job is done, this is left over."})
    return True
