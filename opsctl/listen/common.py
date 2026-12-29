"""The listener's constants and small helpers (no Listener state)."""
import json
import os
import re
import time
import uuid

GONE = {403, 404}
ENDED = ("done", "failed", "dead", "cancelled")  # job states that are over
AUX_TRIES = 2  # Steven per question, Devops per flag; then HELPMEE
AUX_MAX = 3600  # a Steven or Devops run longer than this is killed (it counts as a try)
ESCALATED_HEAD = "Escalated to the owner as HELPMEE"
ESCALATED = ESCALATED_HEAD + " (%s). Wait for the owner's answer."
MAIN = ("qualifier", "builder")  # roles that hold a job's lease, one slot per job
QUALIFIERS = 2  # Qualifiers at once; they never count toward max_builds
UPDATE_UNIT = "opsctl-update.service"
SWEEP_UNIT = "opsctl-sweep.service"
SWEEP_UNIT_OF = "opsctl-sweep@%s.service"  # a named instance's (opsctl/instance.py)
CMD_BACKOFF = 3600  # a hub without the command routes is asked again after this long; also a stuck pending command
RUNNING = ("active", "activating", "deactivating", "reloading")  # a running oneshot is "activating" (exit 3)
MODE_WAIT_MAX = 600  # a project's mode is read again after this long; also the longest wait after a failed read
CI_EVERY = 60     # a job PR's checks are read at most this often
HELPMEE_RECHECK_SECS = 3600  # a Builder waiting this long on owner questions gets its PR re-checked
HELPMEE_RECHECK_EVERY = 1800  # and at most this often
AFTER_MERGE_EVERY = 600  # the proofs of a merged job with open after-merge items: the longest wait between two reads
INFRA_EVERY = 3600  # a PLAN job held by the infra gate retries this often (or when its infra review changes)
CI_SETTLE = 900   # after a fix, the same red result counts again only after this long (CI needs time to restart)
CI_BACKOFF_MAX = 4  # the wait after a try doubles every ci_attempts tries, up to CI_SETTLE * 2**4 (4h)
CI_QUIET = CI_SETTLE * 2 ** CI_BACKOFF_MAX + 3600  # watchdog: a CI fix this recent keeps a dead review slot unstalled
HOLD_MAX = 3 * 3600  # a merge marker or queue entry holds Builder claims this long at most (a running unit: longer)
MERGE_HOLD_MAX = 20 * 60  # queued merges alone (no marker, no running unit) hold Builder claims this long at most
UNREAD_MAX = 3600  # a merged PR whose changed files cannot be read waits this long before its owner is told
MARKER_STALE = 300  # a merge marker with no running update unit lapses after this long; the queued merge is retried
UPDATE_POLL = 300  # the main poll: each hub repo checkout's remote default branch is read this often
LS_TIMEOUT = 20  # one git call of the main poll
MERGE_SETTLE = 120  # a queued merge waits this long for more merges to join its update pass
MERGE_REFUSED = 3600  # a merged review job whose complete the hub refused (another device's): asked again after this
CI_HOLD = ("stalled", "devops", "helpmee", "question")  # flags that mean someone else is on the job
AUTO_RESUMES = 2  # a Builder that exits rc 0 with its work unfinished is resumed this often in a row; then stalled
PARTIAL_RESUMES = 2  # a multi-PR review job whose Builder is gone gets it back this often; then Devops
NET_EVERY = 600  # the safety net reads the unfinished PRs of done jobs this often,
NET_PRS = 20     # at most this many of them with gh a pass,
NET_SECS = 60    # and starts no more gh reads after this long (it runs inside the tick)
REOPEN_DAYS = 14  # a job done longer ago than this is not reopened for an open PR
REOPEN_REFUSED = 6 * 3600  # a reopen the hub refused (another device or job has it): asked again after this
RUN_RULES = ("Run checks, subagents and CI waits in the foreground; end your turn only when the job is done, handed to "
             "review with its work finished, waiting on a question, or blocked by a flag.")
AUTO_NOTE = ("You ended your turn with the job's work unfinished (a background task or subagent still pending?) and "
             "the headless session exited. Continue from the progress log and the branch. " + RUN_RULES)
AFTER_MERGE_NOTE = ("Every PR of this job is merged, and these after-merge items still need a proof: %s. Prove each one now "
                    "(`opsctl job proof run --step <item> --kind command -- <cmd>`), then run `opsctl job done` again. An item "
                    "you cannot prove yet: ask, or set a flag that says what it waits for. " + RUN_RULES)
CLEARED_FLAGS = ("devops", "helpmee")  # a dead Builder whose job had one is resumed once it is cleared
CLEARED_NOTE = ("The devops or helpmee flag on your job was cleared after your session had exited. See what was fixed "
                "(progress log, answers), then continue from the progress log and the branch. " + RUN_RULES)
PARK_EVERY = 600  # a parked slot's other job is read at most this often once the poll list does not show it
PARKABLE = ("dead", "resume", "usage", "login", "parked")  # slots a park request parks at once: no agent runs in them
UNPARKED_NOTE = ("The listener started you again: you were parked until job %s ended, and it is %s now. Continue "
                 "from the progress log and the branch. " + RUN_RULES)
CI_HANDBACK = ("Devops handed CI back to you: a check on your PR fails because of the job's own code. Fix it on the "
               "existing branch %s (the same PR): pull first (the listener may have updated the branch on GitHub), "
               "fix the failing check test first, push (never force, hooks on), watch CI until it is green, then "
               "merge and finish as usual. Devops' note with the failing check output:\n%s")
PARTIAL_NOTE = ("Your last session ended before every PR of this job was merged. The job is done only when each one is merged, "
                "or dropped with a reason. The PRs now:\n%s\n"
                "Finish the open ones on the same branch %s: never open a new PR for it, merge the base branch in (never force, hooks "
                "on), fix what is red and wait for green CI. On each PR a new head needs a fresh review gate (critical mode) and a "
                "fresh `opsctl job qa-request` where QA Kevin is required. A PR closed on purpose: `opsctl job pr-drop --pr "
                "<url> --reason <why>`; otherwise reopen it. Then `opsctl job done` with every merged PR.")
QA_HANDBACK = ("QA Kevin failed your PR %s at %s. Fix each finding on the same branch and PR: test first, push (never "
               "force, hooks on), wait for green CI, record the critical gate again at the new head if the job is "
               "critical, then run `opsctl job qa-request` again and end your turn. His findings:\n%s")
QA_PASS = ("QA Kevin passed every PR at its head: %s. Run `opsctl job done %s` now; it marks each PR ready and merges "
           "it at that head.")


def _day(now):
    return time.strftime("%Y-%m-%d", time.gmtime(now))


def _utc(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def _sid():
    return str(uuid.uuid4())


def session_exists(cwd, sid):
    """Claude keeps a session's transcript under ~/.claude/projects/<dir>/<sid>.jsonl; --resume needs it."""
    import glob
    return bool(glob.glob(os.path.join(os.path.expanduser("~/.claude/projects"), "*", "%s.jsonl" % sid)))


def _pid_alive(pid, sid):
    from opsctl.proc import is_ours
    return is_ours(pid, sid)


class PidHandle:
    """An agent adopted after a listener restart: only its pid is known."""

    def __init__(self, pid, sid, alive, out_path=None):
        self.pid, self.sid, self.alive, self.out_path = pid, sid, alive, out_path

    def poll(self):
        return None if self.alive(self.pid, self.sid) else -1

    def memory_note(self):
        """None: how the process ended is not known (see ProcHandle.memory_note)."""
        return None

    def kill(self):
        import signal
        try:
            os.killpg(self.pid, signal.SIGTERM)
        except OSError:
            pass


def _open_questions(job):
    """Open questions an agent waits for."""
    return [q for q in (job or {}).get("questions") or [] if q.get("answer") is None]


def _active(job, kind):
    for f in job.get("flags") or []:
        if f.get("kind") == kind and f.get("cleared_at") is None:
            return f
    return None


def priority(job):
    """The hub's priority, 0 (most urgent) to 3 (v3.103). A hub that sends none, or not one of these, means 2."""
    p = (job or {}).get("priority")
    return p if type(p) is int and 0 <= p <= 3 else 2


RISE_AFTER = 24 * 3600


def queue_key(job, held=0):
    """Where a job goes in line, smallest first: the hub's queue level (v3.120), restarted jobs, the oldest, the id.
    held: the seconds it waits on this device; each full day raises it a level, at most to 1. A hub that sends no
    level leaves the order to the priority, and ties to the caller."""
    job = job or {}
    level = job.get("queue_priority")
    if type(level) is not int:
        return priority(job), True, "", ""
    return (max(min(level, 1), level - int(held // RISE_AFTER)), not job.get("queue_restarted"),
            str(job.get("created_at") or ""), str(job.get("id") or ""))


def _unheld_qualifying(j):
    return j.get("state") == "qualifying" and not j.get("lease_expires_at") and not j.get("holder")


def _add_dirs(cwd, overlay):
    """The related repos' worktrees the Preparer named in OPSCTL_WORKTREES, besides cwd, and the attachments folder."""
    try:
        paths = json.loads((overlay or {}).get("OPSCTL_WORKTREES") or "{}")
    except ValueError:
        return []
    out = sorted(p for p in paths.values() if isinstance(p, str) and p != cwd) if isinstance(paths, dict) else []
    a = (overlay or {}).get("OPSCTL_ATTACHMENTS")
    return out + [a] if a else out


def update_job_device(job):
    """The device an update board job names ("update: <device> needs attention"), or None for any other job."""
    m = re.match(r"^update: (\S+) needs attention", str(job.get("title") or ""))
    if m:
        return m.group(1)
    m = re.match(r"^update-(.+)-(?:\d{4}-\d{2}-\d{2}|[0-9a-f]{10})$", str(job.get("idempotency_key") or ""))
    return m.group(1) if m else None


def update_notice(job):
    """True for the status job a kit update posts its owner notices on: no agent runs on it."""
    return str(job.get("title") or "").startswith("update notices: ")


def plan(jobs, lane):
    """What the listener would start for each job: [(job id, action)]. Used by tick and by --dry-run."""
    out = []
    for j in jobs or []:
        if not isinstance(j, dict) or j.get("flow") not in (None, "v3") or j.get("lane") not in (None, lane):
            continue
        if update_notice(j):
            continue
        if _unheld_qualifying(j):
            out.append((j["id"], "qualifier"))
        elif j.get("state") == "approved":
            out.append((j["id"], "auditor" if j.get("auditor") else "builder"))
    return out


def dry_run(hub, lane, out):
    jobs = hub.jobs(open_only=True)
    acts = plan(jobs, lane)
    if not acts:
        out.write("nothing to start\n")
    for jid, act in acts:
        out.write("%s: would start %s\n" % (jid, act))
    return 0
