"""The local state file (state.json) and the status view. Nothing here talks to the hub."""
import json
import os
import tempfile

from opsctl.outbox import Outbox

FILE = "state.json"


def load(state_dir):
    try:
        with open(os.path.join(state_dir, FILE)) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(state_dir, data):
    os.makedirs(state_dir, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=state_dir, prefix=".state-")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(tmp, os.path.join(state_dir, FILE))


def update(state_dir, **fields):
    d = load(state_dir)
    d.update(fields)
    save(state_dir, d)
    return d


def status_text(state_dir, lane=None):
    d = load(state_dir)
    run = d.get("run") if isinstance(d.get("run"), dict) else None
    lines = ["lane: %s" % (lane or "not set")]
    if d.get("claims_paused"):
        lines.append("claims paused: %s" % d["claims_paused"])
    if run and isinstance(run.get("job"), dict):
        j = run["job"]
        lines.append("job: %s \"%s\" %s%s" % (j.get("id"), j.get("title") or "", j.get("repo") or "",
                                             " path=%s" % j["path"] if j.get("path") else ""))
        lines.append("phase: %s" % (run.get("phase") or "?"))
        if run.get("session_id"):
            lines.append("controller session: %s" % run["session_id"])
        parts = run.get("part_state") or {}
        if parts:
            lines.append("parts: " + ", ".join("%s=%s" % (k, (v or [None])[0]) for k, v in sorted(parts.items())))
        if run.get("asked"):
            lines.append("waiting on the owner: " + " | ".join(run["asked"]))
    else:
        lines.append("idle: no job running")
    hb = d.get("last_heartbeat_at")
    lines.append("last heartbeat: %s%s" % (hb or "never", "" if not hb else (" (ok)" if d.get("last_heartbeat_ok")
                                                                            else " (not delivered)")))
    lines.append("outbox: %d pending" % Outbox(os.path.join(state_dir, "outbox")).count())
    return "\n".join(lines)
