"""The local state file (state.json) and the status view. Nothing here talks to the hub."""
import contextlib
import fcntl
import json
import os
import tempfile

from opsctl import proc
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
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=1, sort_keys=True)
        os.replace(tmp, os.path.join(state_dir, FILE))
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise


@contextlib.contextmanager
def locked(path):
    """Hold an exclusive lock on this lock file (made with its folder when missing), across processes."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def update(state_dir, **fields):
    with locked(os.path.join(state_dir, "state.lock")):
        d = load(state_dir)
        d.update(fields)
        save(state_dir, d)
        return d


def aux_running(state_dir, jid, role):
    """The listener's saved state shows this role running for the job (a guard rail: OPSCTL_ROLE is only an env var)."""
    aux = (load(state_dir).get("listener") or {}).get("aux") or {}
    return isinstance(aux, dict) and "%s:%s" % (jid, role) in aux


def pm_run(state_dir, pid):
    """The listener's record of the PM run whose claude process is pid, None without one. The session id in the command
    line of that process proves that the pid was not reused."""
    aux = (load(state_dir).get("listener") or {}).get("aux") or {}
    return next((a for a in (aux.values() if isinstance(aux, dict) else ()) if isinstance(a, dict) and a.get("role") == "pm"
                 and a.get("pid") == pid and proc.is_claude(pid, a.get("session_id"))), None)


def status_text(state_dir, lane=None, job_lines=None):
    d = load(state_dir)
    slots = (d.get("listener") or {}).get("slots") if isinstance(d.get("listener"), dict) else None
    lines = ["lane: %s" % (lane or "not set")]
    if d.get("claims_paused"):
        lines.append("claims paused: %s" % d["claims_paused"])
    if job_lines is not None:  # `opsctl status` renders them with repos and pid liveness (opsctl/status.py)
        lines += job_lines or ["idle: no job running"]
    elif isinstance(slots, dict) and slots:
        for jid, s in sorted(slots.items()):
            s = s if isinstance(s, dict) else {}
            lines.append("job %s: %s %s%s" % (jid, s.get("role") or "?", s.get("state") or "?",
                                              " in %s" % s["cwd"] if s.get("cwd") else ""))
    else:
        lines.append("idle: no job running")
    hb = d.get("last_heartbeat_at")
    lines.append("last heartbeat: %s%s" % (hb or "never", "" if not hb else (" (ok)" if d.get("last_heartbeat_ok")
                                                                            else " (not delivered)")))
    lines.append("outbox: %d pending" % Outbox(os.path.join(state_dir, "outbox")).count())
    return "\n".join(lines)


def acquire_lock(state_dir):
    """One listener per state dir: the open lock file, or None when another listener holds it."""
    os.makedirs(state_dir, mode=0o700, exist_ok=True)
    h = open(os.path.join(state_dir, "daemon.lock"), "w")
    try:
        fcntl.flock(h, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        h.close()
        return None
    return h
