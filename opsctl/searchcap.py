"""The web search limit of a managed job (opsctl/managed.py): a PreToolUse hook on WebSearch.

One count per job id, <state dir>/searches/<job>.json, so every session, resume and subagent of a job shares it. Exit
2 refuses the search. Claude Code runs the search on any other failure exit, so every error here ends in 2, and the
shell line (COMMAND) turns a crash or a missing python into 2 as well: https://code.claude.com/docs/en/hooks
"""
import json
import os
import shlex
import signal
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if __name__ == "__main__":
    sys.path.insert(0, HERE)

from opsctl import settings, state  # noqa: E402 (needs the path above)
from opsctl.jobcli import _ID  # noqa: E402 (needs the path above)

LIMIT = 10
LOCK_WAIT = 5  # seconds; Claude Code runs the search when a hook times out, so a stuck lock must end it first
COMMAND = "python3 -I %s || exit 2" % shlex.quote(os.path.join(HERE, "opsctl", "searchcap.py"))


def _update(state_dir, jid, change):
    """Run change on the job's {count, limit} under its lock and store what it returns; None stores nothing."""
    if not _ID.match(jid):
        raise ValueError("bad job id %r" % jid)
    path = os.path.join(state_dir, "searches", jid + ".json")
    with state.locked(path + ".lock"):
        try:
            with open(path) as f:
                rec = json.load(f)
        except FileNotFoundError:
            rec = {"count": 0, "limit": LIMIT}
        except ValueError as e:
            raise ValueError("%s is not valid JSON (%s)" % (path, e))
        new = change(rec)
        if new is not None:
            settings.write_atomic(path, json.dumps(new))
        return new or rec, new is not None


def take(state_dir, jid):
    """(the job's record, True when this search may run; it is counted then)."""
    return _update(state_dir, jid, lambda r: dict(r, count=r["count"] + 1) if r["count"] < r["limit"] else None)


def set_limit(state_dir, jid, limit):
    _update(state_dir, jid, lambda r: dict(r, limit=limit))


def main(env, stdin, err):
    signal.alarm(LOCK_WAIT)
    try:
        if json.load(stdin)["tool_name"] != "WebSearch":
            return 0
        rec, ok = take(env["OPSCTL_STATE_DIR"], env["OPSCTL_JOB_ID"])
    except Exception as e:  # noqa: BLE001 (any other exit code would let the search run)
        err.write("Web search refused: it could not be counted (%s: %s).\n" % (type(e).__name__, e))
        return 2
    if ok:
        return 0
    err.write("Web search refused: this job has used its %d searches. Use the saved research (`opsctl research list`) "
              "and what you have; only the project manager can raise the limit.\n" % rec["limit"])
    return 2


if __name__ == "__main__":
    sys.exit(main(os.environ, sys.stdin, sys.stderr))
