"""`opsctl watchdog`: one pass, no model (a systemd timer runs it every 30 minutes). It sets the hub's stalled flag
on this lane's stuck jobs; the listener then starts Devops for them.

Renew counts as hub activity, so for jobs this device holds the watchdog reads local liveness from the listener's
state file: a dead slot, an agent whose log has not changed, a question with no Steven. For jobs nobody holds it
reads last_activity_at. A job waiting on the owner (needs_answers, awaiting_approval, an open owner question) is
never stalled, nor one that already has an active stalled or devops flag, nor one paused for the Claude usage
limit (a usage slot or an active usage flag: the listener resumes it after the reset). An approved job is also
left alone while a fresh listener state says it waits on purpose: build slots full, its repo (or a related repo) at
max_builds_per_repo (state.json listener.busy_repos), or an update hold (listener.update_hold). A dead slot is left
alone too while its queued resume waits for a build slot (listener.resume_blocked).
While a run of the lane is stopped on the limit (state.json listener.usage_until), or waits for a Claude
sign-in (a fresh listener.login_hold), the pass flags nothing. A slot in state `login` is never stalled, and the
listener's own sign-in HELPMEE (listener.login_flag) hides no stalled job.
A review job whose QA Kevin request is pending QA_LOST_SECS with no Kevin run and no live Builder gets a devops flag
instead (the request is read from the listener's saved progress log, listener.progress).

It lists open jobs only (hub v3.19 open=1): closed jobs (done, failed, dead, cancelled) are in OWNER_WAIT and never
flagged, so open=1 loses no check. It sends its stored progress cursor (hub v3.33) and keeps, per listed job, the
cursor and the newest progress time it has seen in state.json key `watchdog` (never `listener`).

Once the list succeeds it also runs the sweep's tmp kind alone (sweep.tmp_pass) with those open jobs as the live
set: stale kit temp dirs in $TMPDIR and the TMPDIR folders of jobs that are not live (no extra hub read, no report).
"""
import os
import sys
import time
from types import SimpleNamespace

from opsctl import claude, owner_path, progress, qa, state, sweep
from opsctl.listen.common import AUX_MAX, AUX_TRIES
from opsctl.hub import HubError, quota_line, seconds
from opsctl.usage import utc

DEAD_SECS = 300
IDLE_SECS = 1800
UNHELD_SECS = 1800
QA_LOST_SECS = 1200  # a QA Kevin request with no Kevin run and a dead Builder slot here this long is lost: devops
QA_LOST = "QA Kevin request for %s@%s pending %d min with no QA run and no live Builder"
OWNER_WAIT = {"draft", "needs_answers", "awaiting_approval", "done", "dead", "failed", "cancelled"}


def _active(job, kind):
    for f in job.get("flags") or []:
        if f.get("kind") == kind and f.get("cleared_at") is None:
            return f
    return None


def _asks_owner(job):
    """A question waits for the owner, or for the PM who asks him."""
    return any(q.get("answer") is None and owner_path.owner_text(q) for q in job.get("questions") or [])


def verdict(job, slot, aux, now, mtime, gone=None, waiting_on_purpose=False, ci_fixing=False,
            resume_queued=False):
    """Why the job is stuck, or None. ci_fixing: the listener is fixing this review job's CI (its Builder is dead
    on purpose until the checks are green). resume_queued: its Builder's resume waits for a build slot."""
    st = job.get("state")
    if st in OWNER_WAIT or _asks_owner(job) or _active(job, "stalled") or _active(job, "devops") \
            or _active(job, "helpmee") or _active(job, "usage") or (slot or {}).get("state") in ("usage", "login"):
        return None
    q = _active(job, "question")
    if q and not any(a.get("job_id") == job.get("id") and a.get("role") == "steven" for a in aux.values()):
        age = now - (seconds(q.get("set_at")) or now)
        if age >= IDLE_SECS:
            return "question open %d min with no BigBossSteven running" % (age // 60)
    if resume_queued and (slot or {}).get("state") == "dead":
        return None
    todo = st == "review" and not ci_fixing and "%s:qa-kevin" % job.get("id") not in aux and qa.pending(job)
    if todo and (not slot or slot.get("state") == "dead"):
        pr, sha = todo[0]
        at = max(seconds(p.get("at")) or 0 for p in job["progress"] if p.get("text") == qa.request_entry(pr, sha))
        if now - at < QA_LOST_SECS + (0 if slot else AUX_TRIES * AUX_MAX):
            return None
        return QA_LOST % (pr, sha[:12], (now - at) // 60)
    if slot:
        if slot.get("state") == "dead" and (ci_fixing or "%s:qa-kevin" % job.get("id") in aux):
            return None  # the listener fixes CI, or QA Kevin reviews the PR: the Builder is dead on purpose
        if slot.get("state") == "dead" and slot.get("dead_at") is not None and now - slot["dead_at"] >= DEAD_SECS:
            return "%s dead for %d min (%s)" % (slot.get("role"), (now - slot["dead_at"]) // 60,
                                                slot.get("why") or "exited")
        if slot.get("state") == "running" and gone and gone(slot):
            return "%s process %s is gone and the listener has not seen it (listener down?)" % (
                slot.get("role"), slot.get("pid"))
        if slot.get("state") == "running" and slot.get("log"):
            try:
                idle = now - mtime(slot["log"])
            except OSError:
                return None
            if idle >= IDLE_SECS:
                return "%s log idle %d min (session %s)" % (slot.get("role"), idle // 60, slot.get("session_id"))
        return None
    if waiting_on_purpose:  # usage near the limit, claims paused, build slots full or project cap: held on purpose
        return None
    unheld = st == "approved" or (st == "qualifying" and not job.get("lease_expires_at") and not job.get("holder"))
    last = seconds(job.get("last_activity_at"))
    if unheld and last is not None and now - last >= UNHELD_SECS:
        return "%s for %d min and nobody picked it up (is the listener running?)" % (st, (now - last) // 60)
    return None


def _seen(hub, jobs, known, sent):
    """v3.33: {job id: {cursor, last_progress_at}} of the listed jobs; a job with no stored cursor is read in full once.
    A failed full read only leaves that job without a cursor: progress never decides a flag."""
    seen = {}
    for j in jobs if sent is not None else []:
        if not isinstance(j, dict):
            continue
        jid = str(j.get("id"))
        rec = known.get(jid)
        try:
            entries, cur = progress.merged(hub, j, rec, sent)
        except HubError:
            continue
        if cur is None:
            continue
        ats = [e["at"] for e in entries if seconds(e.get("at")) is not None]
        if isinstance(rec, dict) and seconds(rec.get("last_progress_at")) is not None:
            ats.append(rec["last_progress_at"])
        seen[jid] = {"cursor": cur, "last_progress_at": max(ats, key=seconds, default=None)}
    return seen


def _job_repos(job, owner):
    """The job's repo and related_repos as the listener names them in busy_repos; none when they do not parse."""
    try:
        return set(claude.job_repos(job, owner=owner))
    except claude.RepoError:
        return set()


def run(hub, state_dir, now, out=None, mtime=os.path.getmtime, pid_alive=None, env=None):
    """One pass. Returns how many jobs it flagged. With env (main passes the process env) the pass also runs the
    sweep's tmp kind (sweep.tmp_pass) once the hub listed the open jobs; its failure is only logged."""
    out = out or sys.stdout
    saved = state.load(state_dir)
    li = saved.get("listener") or {}
    wd = saved.get("watchdog")
    known = wd.get("progress") if isinstance(wd, dict) else None
    known = known if isinstance(known, dict) else {}
    if isinstance(wd, dict) and isinstance(wd.get("quota_until"), (int, float)) and now < wd["quota_until"]:
        return 0
    slots, aux = li.get("slots") or {}, li.get("aux") or {}
    if not li.get("lane"):
        try:
            from opsctl import settings
            li = dict(li, lane=settings.load().get("lane"))
        except Exception:
            pass
    try:
        jobs, sent = progress.list_jobs(hub, SimpleNamespace(open_ok=True, progress_ok=True), progress.since(known),
                                        lambda m: out.write("watchdog: %s\n" % m))
        seen = _seen(hub, jobs, known, sent)
    except HubError as e:
        if e.quota:
            wait = e.quota_wait(now)
            state.update(state_dir, watchdog={"progress": known, "quota_until": now + wait})
            out.write("watchdog: %s\n" % quota_line(wait))
        else:
            out.write("watchdog: cannot list jobs: %s\n" % e)
        return 0
    state.update(state_dir, watchdog={"progress": seen})
    if env is not None:
        try:
            n, mb = sweep.tmp_pass(jobs, state_dir, env, now, out)
            out.write("watchdog: tmp pass freed %d item(s), %.1f MB\n" % (n, mb))
        except Exception as e:
            out.write("watchdog: tmp pass failed: %s: %s\n" % (type(e).__name__, e))
    stale = now - (seconds(li.get("saved_at")) or now) >= DEAD_SECS  # the listener saves at least once a minute
    if pid_alive is None:
        from opsctl.listener import _pid_alive as pid_alive
    gone = (lambda s: not (isinstance(s.get("pid"), int) and pid_alive(s["pid"], s.get("session_id")))) \
        if stale else None
    from opsctl.listener import CI_QUIET
    fixing = {str(r.get("job_id")) for r in (li.get("ci") or {}).values() if isinstance(r, dict) and r.get("busy")
              and now - (seconds(r.get("acted_at")) or 0) < CI_QUIET}
    paused = seconds(li.get("usage_until")) or 0
    if paused > now:  # a run stopped on the usage limit: nothing can run until it resets, so nothing is stalled
        out.write("watchdog: the lane is paused for the Claude usage limit until %s\n" % utc(paused))
        return 0
    if li.get("login_hold") and not stale:
        out.write("watchdog: the lane waits for a Claude sign-in\n")
        return 0
    try:
        from opsctl import settings
        owner = settings.load()["github"]["default"]
    except Exception:
        owner = None
    busy = li.get("busy_repos") if isinstance(li.get("busy_repos"), list) else []
    blocked = li.get("build_blocked") if isinstance(li.get("build_blocked"), list) else []
    queued = li.get("resume_blocked") if not stale and isinstance(li.get("resume_blocked"), list) else []
    kept = set() if stale else owner_path.holds(state_dir)
    n = 0
    for j in jobs or []:
        if not isinstance(j, dict) or j.get("flow") != "v3":
            continue
        if li.get("lane") and j.get("lane") not in (None, li["lane"]):
            continue
        jid = str(j.get("id"))
        if jid in kept:  # something of it waits for the PM: the same as an open HELPMEE
            continue
        held = not stale and j.get("state") == "approved" and bool(
            li.get("build_full") or li.get("update_hold") or jid in blocked or set(busy) & _job_repos(j, owner)
            or (li.get("project_capped") and (j.get("project_id") or j.get("section_key"))))
        entries = ((li.get("progress") or {}).get(jid) or {}).get("entries")
        if isinstance(entries, list):  # the listener's full progress log; the listed job holds only the new entries
            j = dict(j, progress=entries)
        if li.get("login_flag"):
            j = dict(j, flags=[f for f in j.get("flags") or [] if f.get("id") != li["login_flag"]["id"]])
        why = verdict(j, slots.get(jid), aux, now, mtime, gone,
                      bool((li.get("near") and not stale) or li.get("paused") or held),
                      ci_fixing=j.get("state") == "review" and jid in fixing, resume_queued=jid in queued)
        if not why:
            continue
        kind = "devops" if why.startswith(QA_LOST[:16]) else "stalled"
        try:
            hub.set_flag(jid, kind, "watchdog: " + why)
            n += 1
            out.write("watchdog: job %s %s: %s\n" % (jid, kind, why))
        except HubError as e:
            out.write("watchdog: job %s: %s flag not set: %s\n" % (jid, kind, e))
    if n == 0:
        out.write("watchdog: nothing stalled\n")
    return n


def main(env=None, out=None):
    from opsctl import config
    from opsctl.hub import CliHub
    env = dict(os.environ if env is None else env)
    env.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
    run(CliHub(cli=config.hub_cli(env), env=env), config.state_dir(env), time.time(), out=out, env=env)
    return 0
