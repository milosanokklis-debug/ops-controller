"""Notes opsctl leaves on a job when an attempt does not end done: one line, capped, with secrets redacted.

The hub shows the last note on the job, so a job that went dead after three attempts still says why.
"""
import re

MAX = 500
_SECRET = re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-ant-[A-Za-z0-9_-]{16,}"
                     r"|(?i:bearer)\s+[A-Za-z0-9._~+/=-]{16,}")
LEASE = "the hub returns the job to ready when its lease expires"


def clean(s):
    """One line, tokens replaced by [redacted]."""
    return _SECRET.sub("[redacted]", " ".join(str(s if s is not None else "").split()))


def attempt_of(job):
    """The attempt number of this claim: the hub counts earlier failed or expired attempts in `attempts`."""
    n = job.get("attempts") if isinstance(job, dict) else None
    return n + 1 if isinstance(n, int) and not isinstance(n, bool) and n >= 0 else 1


def _fit(head, reason, tail=""):
    reason = clean(reason)
    room = MAX - len(head) - len(tail)
    if len(reason) > room:
        reason = reason[:max(0, room - 3)] + "..."
    return (head + reason + tail)[:MAX]


def failure(attempt, device, reason, log=None):
    return _fit("attempt %d failed on %s: " % (attempt, device), reason or "no reason given",
                " (log on the device: %s)" % clean(log) if log else "")


def stopped(attempt, device, cause):
    return _fit("attempt %d stopped on %s: " % (attempt, device), cause, "; " + LEASE)


def abandoned(device, why):
    return _fit("attempt abandoned: opsctl %s on %s; " % (why, device), LEASE)
