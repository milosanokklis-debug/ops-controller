"""`opsctl research save|find|list`: findings the agents of one AI-managed project save for each other.

One JSON file per board, <state dir>/research/<board>.json, on the lane's PC. The listener names the board in
OPSCTL_BOARD_ID when it starts an agent of a managed project (opsctl/managed.py), so no call here reads the hub.
Exit 0 done (`find`: a fresh note), 1 the file cannot be used, 2 refused, 3 `find` has no fresh note: search.
"""
import datetime
import json
import os
import sys
from urllib.parse import urlsplit

from opsctl import agents, config, settings, state
from opsctl.jobcli import _ID, Refused, _Parser

FRESH_DAYS = 90
SEARCH = 3


def is_web_url(url):
    try:
        u = urlsplit(url)
        return u.scheme in ("http", "https") and bool(u.hostname) and url.isprintable() and " " not in url
    except ValueError:
        return False


def parser():
    p = _Parser(prog="opsctl research", description="this project's saved research")
    sub = p.add_subparsers(dest="action", parser_class=_Parser, required=True)
    s = sub.add_parser("save", help="save a finding with its sources; the date and the job are added")
    s.add_argument("--topic", required=True)
    s.add_argument("--finding", required=True)
    s.add_argument("--source", required=True, action="append", help="a http(s) URL; repeat for each source")
    f = sub.add_parser("find", help="print the fresh notes on a topic (exit 0), or exit %d: no note, or only notes "
                       "older than %d days" % (SEARCH, FRESH_DAYS))
    f.add_argument("topic")
    sub.add_parser("list", help="the date and topic of every note")
    return p


def main(argv, env=None, out=None, today=None):
    env = os.environ if env is None else env
    out = out or sys.stdout
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    try:
        return _run(argv, env, out, today)
    except Refused as e:
        out.write("opsctl research: refused: %s\n" % e)
        return 2
    except (OSError, ValueError) as e:
        out.write("opsctl research: failed: %s\n" % e)
        return 1


def _run(argv, env, out, today):
    jid, board = env.get("OPSCTL_JOB_ID") or "", env.get("OPSCTL_BOARD_ID") or ""
    if not _ID.match(jid) or not _ID.match(board):
        raise Refused("only for agents the listener started in an AI-managed project (OPSCTL_JOB_ID, OPSCTL_BOARD_ID)")
    args = parser().parse_args(list(argv))
    path = os.path.join(config.state_dir(env), "research", board + ".json")
    if args.action == "save":
        topic, finding = " ".join(args.topic.split()), args.finding.strip()
        if not topic or not finding:
            raise Refused("the topic and the finding may not be empty")
        for url in args.source:
            if not is_web_url(url):
                raise Refused("--source must be a http(s) URL, not %r" % url)
        note = {"topic": topic, "finding": finding, "sources": args.source, "date": today.isoformat(), "job": jid}
        with state.locked(path + ".lock"):
            settings.write_atomic(path, json.dumps(_load(path) + [note], indent=1) + "\n")
        out.write("saved: %s\n" % topic)
        return 0
    notes = _load(path)
    if args.action == "list":
        for n in notes:
            out.write("%s %s%s\n" % (n["date"], n["topic"], "" if _fresh(n, today) else " (out of date)"))
        return 0
    known = [n for n in notes if _key(n["topic"]) == _key(args.topic)]
    fresh = [n for n in known if _fresh(n, today)]
    for n in fresh or known:
        text = "\n".join(["%s (%s)" % (n["topic"], n["date"])] + ["source: " + u for u in n["sources"]] + [n["finding"]])
        out.write(agents.data_block("research" if fresh else "out of date", text) + "\n")
    if not known:
        out.write("no saved note on: %s\n" % args.topic)
    return 0 if fresh else SEARCH


def _key(topic):
    return " ".join(topic.split()).casefold()


def _fresh(note, today):
    return (today - datetime.date.fromisoformat(note["date"])).days <= FRESH_DAYS


def _load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return []
    except ValueError as e:
        raise ValueError("%s is not valid JSON (%s); fix or move it" % (path, e))
