"""The web search limit of a managed job (opsctl/managed.py): a PreToolUse hook on WebSearch.

One count per job id, <state dir>/searches/<job>.json, so every session, resume and subagent of a job shares it. Exit
2 refuses the search. Claude Code runs the search on any other failure exit, so every error here ends in 2, and the
shell line (COMMAND) turns a crash or a missing python into 2 as well: https://code.claude.com/docs/en/hooks
"""
import contextlib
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


@contextlib.contextmanager
def record(state_dir, jid, folder, fresh):
    """The job's {count, limit} in <state dir>/<folder> (fresh when it has none) to change in place, held under its lock
    and stored afterwards."""
    if not _ID.match(jid):
        raise ValueError("bad job id %r" % jid)
    path = os.path.join(state_dir, folder, jid + ".json")
    with state.locked(path + ".lock"):
        try:
            with open(path) as f:
                rec = json.load(f)
        except FileNotFoundError:
            rec = fresh
        except ValueError as e:
            raise ValueError("%s is not valid JSON (%s)" % (path, e))
        yield rec
        settings.write_atomic(path, json.dumps(rec))


def _record(state_dir, jid):
    return record(state_dir, jid, "searches", {"count": 0, "limit": LIMIT})


def take(state_dir, jid):
    """(True when this search may run, the job's limit); a search that may run is counted."""
    with _record(state_dir, jid) as rec:
        ok = rec["count"] < rec["limit"]
        rec["count"] += ok
        return ok, rec["limit"]


def set_limit(state_dir, jid, limit):
    with _record(state_dir, jid) as rec:
        rec["limit"] = limit


def main(env, stdin, err):
    signal.alarm(LOCK_WAIT)
    try:
        if json.load(stdin)["tool_name"] != "WebSearch":
            return 0
        ok, limit = take(env["OPSCTL_STATE_DIR"], env["OPSCTL_JOB_ID"])
    except Exception as e:  # noqa: BLE001 (any other exit code would let the search run)
        err.write("Web search refused: it could not be counted (%s: %s).\n" % (type(e).__name__, e))
        return 2
    if ok:
        return 0
    err.write("Web search refused: this job has used its %d searches. Use the saved research (`opsctl research list`) "
              "and what you have; only the project manager can raise the limit.\n" % limit)
    return 2


if __name__ == "__main__":
    sys.exit(main(os.environ, sys.stdin, sys.stderr))
