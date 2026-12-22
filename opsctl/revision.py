"""Which code the running opsctl-listen has. The listener records its checkout's HEAD when it starts
($STATE/listener-rev.json: pid, sha, here, started_at); setup and the update pass compare it with HEAD. Without a
record for the running pid, the unit's start time is compared with the HEAD commit time. Anything unreadable is
"unknown" and never stale, so a restart can never loop.

`run` is a subprocess.run-like callable: run(argv, **kw) -> CompletedProcess.
"""
import json
import os
import subprocess
import time

from opsctl import settings

FILE = "listener-rev.json"
UNIT = "opsctl-listen.service"


class Clock:
    def time(self):
        return time.time()

    def monotonic(self):
        return time.clock_gettime(time.CLOCK_MONOTONIC)  # systemd's *TimestampMonotonic clock


def path(state_dir):
    return os.path.join(state_dir, FILE)


def _out(run, argv):
    """stdout of a read-only command, or None when it fails."""
    try:
        p = run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return (p.stdout or "").strip() if p.returncode == 0 else None


def head(here, run):
    """(sha, commit time) of the checkout's HEAD; None for what git cannot say."""
    sha = _out(run, ["git", "-C", here, "rev-parse", "HEAD"]) or None
    t = _out(run, ["git", "-C", here, "log", "-1", "--format=%ct"])
    try:
        t = int(t)
    except (TypeError, ValueError):
        t = None
    return sha, t


def record(state_dir, here, pid, now, run):
    """The listener at start: what it runs. Never raises (a missing record only means a start-time check)."""
    d = {"pid": pid, "sha": head(here, run)[0], "here": here,
         "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))}
    try:
        settings.write_atomic(path(state_dir), json.dumps(d, indent=1) + "\n", 0o600)
    except OSError:
        pass


def _read(state_dir):
    try:
        with open(path(state_dir)) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _int(s):
    try:
        return int(s)
    except (TypeError, ValueError):
        return None


def recorded(state_dir, run, unit):
    """The sha the unit's running process recorded at its start; None when the record is another process's."""
    pid, rec = _int(_out(run, ["systemctl", "--user", "show", "-p", "MainPID", "--value", unit])), _read(state_dir)
    return rec.get("sha") if pid and rec.get("pid") == pid else None


def stale(state_dir, head_sha, head_time, run, clock=Clock(), unit=UNIT):
    """(True, why) when the listener unit (the instance's own) has older code than HEAD; (False, why) otherwise."""
    if _out(run, ["systemctl", "--user", "is-active", unit]) is None:
        return False, "not active"
    sha = recorded(state_dir, run, unit)
    if sha and head_sha:
        return sha != head_sha, str(sha)[:12]
    usec = _int(_out(run, ["systemctl", "--user", "show", "-p", "ActiveEnterTimestampMonotonic", "--value", unit]))
    if not usec or head_time is None:
        return False, "unknown"
    started = clock.time() - (clock.monotonic() - usec / 1e6)
    when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started))
    if started < head_time:
        return True, "code started %s, before the HEAD commit" % when
    return False, "started %s, after the HEAD commit" % when
