"""Incremental progress reads (hub contract v3.33), shared by the listener and the watchdog.

`GET /jobs?progress_since=<n>` returns each v3 job's progress entries with seq > n, each with its `seq`, and the job's
`progress_cursor`: the client now has every entry of that job up to it. A client keeps a cursor per job, sends the
smallest one, and reads a job it has no cursor for in full once (`GET /jobs/:id?progress_since=0`). Entries are
merged by seq, never by `at`, so entries that share an `at` are never skipped or repeated.
"""
from opsctl.hub import HubError


def cursor(rec):
    """The stored cursor of a job record, or None when it is missing or not an int (then the job is read in full)."""
    c = rec.get("cursor") if isinstance(rec, dict) else None
    return c if type(c) is int else None


def since(store):
    """The progress_since to send: the smallest stored cursor, or 0 (a full read of every job) when none is stored."""
    return min([c for c in map(cursor, store.values()) if c is not None] or [0])


def list_jobs(hub, ok, since, log):
    """GET /jobs with open=1 and progress_since while `ok` (open_ok, progress_ok) allows them. A hub before v3.33
    answers 422 to progress_since: progress_ok goes False (logged once) and the same list is asked without it. A hub
    before v3.19 then answers 422 to open=1: open_ok goes False and every job is listed.
    Returns (jobs, the progress_since sent or None)."""
    if since is not None and ok.progress_ok:
        try:
            return hub.jobs(open_only=ok.open_ok, progress_since=since) or [], since
        except HubError as e:
            if e.status != 422:
                raise
            ok.progress_ok = False
            log("hub has no progress_since (v3.33): reading full progress logs")
    if ok.open_ok:
        try:
            return hub.jobs(open_only=True) or [], None
        except HubError as e:
            if e.status != 422:
                raise
            ok.open_ok = False
            log("hub has no open=1 filter: listing every job")
    return hub.jobs() or [], None


def merge(old, new):
    """The entries of both lists, one per seq, sorted by (at, seq) as the hub orders a full read."""
    by = {e["seq"]: e for e in list(old) + list(new) if isinstance(e, dict) and type(e.get("seq")) is int}
    return sorted(by.values(), key=lambda e: (str(e.get("at") or ""), e["seq"]))


def merged(hub, job, rec, sent):
    """(entries, cursor) of a job listed with progress_since=sent: the stored record's entries plus the new ones.
    A job with no stored cursor is read in full once (GET /jobs/:id?progress_since=0), unless sent was 0.
    (None, None) when the hub gave no cursor (a v1 job, or the full read found nothing)."""
    if type(job.get("progress_cursor")) is not int:
        return None, None
    old = (rec.get("entries") or []) if cursor(rec) is not None else None
    if old is None and sent != 0:
        job = hub.job(str(job["id"]), progress_since=0) or {}
        if type(job.get("progress_cursor")) is not int:
            return None, None
        old = []
    return merge(old or [], job.get("progress") or []), job["progress_cursor"]
