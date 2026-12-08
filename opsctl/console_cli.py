"""`opsctl console ...`: the lane console's job-board commands (hub contract v3.16 /console/* routes).

They work only inside a live console turn: the listener puts the turn token in the console's env as
OPS_CONSOLE_TOKEN, and the hub accepts it only from this device while that turn is held. Every route acts on the
device's own lane; another lane's job is 403 wrong_lane. Prints the hub's JSON reply.
Exit 0 done, 1 hub refusal or hub unreachable, 2 refused here (bad usage or no token; nothing was sent).
"""
import hashlib
import json
import os
import re
import sys
from datetime import datetime
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

from opsctl.hub import FLAGS, HubError
from opsctl.jobcli import Refused, _Parser
from opsctl.settings import LANES

TOKEN_ENV = "OPS_CONSOLE_TOKEN"
EASTERN = ZoneInfo("America/New_York")  # the hub's timezone setting: every schedule time is Eastern
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_AFTER = re.compile(r"^([^+]+)(?:\+(\d+)([mh]))?$")
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _when_args(p, required=False):
    w = p.add_mutually_exclusive_group(required=required)
    w.add_argument("--at", help="start at this Eastern time: 03:00 (the next one), 2026-12-09T09:00, or ISO with a zone")
    w.add_argument("--after", help="start when job ID is done: ID, ID+30m or ID+2h (waits that long after)")


def _when(a):
    """The hub v3.57 schedule fields of --at or --after, {} without either."""
    if a.at == "" or a.after == "":
        raise Refused("--at and --after need a value")
    if a.at:
        return {"start_at": a.at}
    if not a.after:
        return {}
    m = _AFTER.match(a.after)
    if not m:
        raise Refused("--after must be ID, ID+Nm or ID+Nh, not %r" % a.after)
    n = int(m.group(2) or 0)
    return {"after": {"job_id": m.group(1), "delay_min": n * 60 if m.group(3) == "h" else n}}


def parser():
    p = _Parser(prog="opsctl console", description="the lane console's job board (only inside a console turn)")
    sub = p.add_subparsers(dest="cmd", parser_class=_Parser)
    j = sub.add_parser("jobs", help="the lane's jobs (as GET /jobs)")
    for k in ("flag", "state", "fields", "limit", "cursor"):
        j.add_argument("--" + k)
    sub.add_parser("job", help="one job: state, handoff, questions, flags, progress").add_argument("id")
    c = sub.add_parser("create", help="a v3 draft job in this lane (then submit it)")
    c.add_argument("--repo", help="owner/name; leave it out and the Qualifier picks the repos")
    c.add_argument("--title")
    c.add_argument("--prompt")
    c.add_argument("--related", action="append", help="a related repo (repeatable)")
    c.add_argument("--path", default=".", help="where in the repo the work happens (default .)")
    c.add_argument("--json", help="the whole JobInput as JSON; - reads stdin")
    c.add_argument("--drive", choices=("plan", "auto"), help="plan: the owner shapes the plan with the Qualifier and "
                   "allows the merge; auto (the hub's default): the agents run it end to end")
    _when_args(c)
    sub.add_parser("scheduled", help="the lane's held jobs: created with --at or --after, not started yet")
    rs = sub.add_parser("reschedule", help="a new time or trigger for a held job")
    rs.add_argument("id")
    _when_args(rs, required=True)
    pr = sub.add_parser("project", help="start a hub project in this lane (PLAN drive)").add_subparsers(
        dest="action", parser_class=_Parser)
    pc = pr.add_parser("create", help="the Project-Planner then plans it with the owner")
    pc.add_argument("--title")
    pc.add_argument("--brief", help="the proposal: what the project is for")
    pc.add_argument("--repo", action="append", help="owner/name, repeatable, the first is the main repo")
    sc = pr.add_parser("schedule", help="a repeating schedule: one change job in the project at each run")
    sc.add_argument("pid")
    _schedule_args(sc)
    ps = sub.add_parser("projects", help="the lane's projects")
    ps.add_argument("--state")
    sub.add_parser("submit", help="draft -> qualifying").add_argument("id")
    for name, need in (("approve", False), ("reject", True), ("cancel", False), ("retry", False)):
        a = sub.add_parser(name, help="%s a job of this lane" % name)
        a.add_argument("id")
        a.add_argument("--note", required=need)
    d = sub.add_parser("drive", help="set a job's drive (owner turns only, before approval)")
    d.add_argument("id")
    d.add_argument("drive", choices=("plan", "auto"))
    f = sub.add_parser("flag", help="set a flag")
    f.add_argument("id")
    f.add_argument("kind", choices=FLAGS)
    f.add_argument("reason")
    cl = sub.add_parser("clear", help="clear a flag (any kind, helpmee too)")
    cl.add_argument("id")
    cl.add_argument("kind", choices=FLAGS)
    an = sub.add_parser("answer", help="answer an open question of a job (- reads the answer from stdin)")
    an.add_argument("id")
    an.add_argument("question")
    an.add_argument("text")
    h = sub.add_parser("history", help="archived console sessions; with an id, that session's messages")
    h.add_argument("id", nargs="?")
    h.add_argument("--limit", type=int)
    return p


def _schedule_args(p):
    """The project schedule flags, shared with `opsctl project schedule`."""
    p.add_argument("--daily", metavar="HH:MM", help="run at this Eastern time every day (with --weekday: that day)")
    p.add_argument("--weekday", choices=WEEKDAYS, help="run weekly on this day")
    p.add_argument("--title")
    p.add_argument("--prompt")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--list", action="store_true", help="the project's schedules, stopped ones too")
    g.add_argument("--stop", metavar="SID", help="stop this schedule")


def schedule_body(a):
    """The ScheduleInput of `--daily HH:MM [--weekday D] --title --prompt`."""
    if not (a.daily and a.title and a.prompt):
        raise Refused("a schedule needs --daily HH:MM, --title and --prompt (or --list, --stop SID)")
    if not _HHMM.match(a.daily):
        raise Refused("--daily must be HH:MM (24 h), not %r" % a.daily)
    body = {"cadence": "weekly" if a.weekday else "daily", "at_hhmm": a.daily, "title": a.title, "prompt": a.prompt}
    if a.weekday:
        body["weekday"] = a.weekday
    return body


def _q(s):
    s = str(s)
    if s in ("", ".", ".."):
        raise Refused("bad id: %r" % s)
    return quote(s, safe="")


def route(a, stdin, lane):
    """(method, path, body) of the parsed command."""
    if a.cmd == "jobs":
        q = [(k, getattr(a, k)) for k in ("flag", "state", "fields", "limit", "cursor") if getattr(a, k)]
        return "GET", "/console/jobs" + ("?" + urlencode(q) if q else ""), None
    if a.cmd == "job":
        return "GET", "/console/jobs/%s" % _q(a.id), None
    if a.cmd == "history":
        if not a.id:
            return "GET", "/console/archives", None
        return "GET", "/console/archives/%s/messages%s" % (_q(a.id), "?limit=%d" % a.limit if a.limit else ""), None
    if a.cmd == "create":
        if lane not in LANES:
            raise Refused("no OPS_CONSOLE_LANE: create works only inside a lane console turn")
        if a.json:
            try:
                body = json.loads(stdin.read() if a.json == "-" else a.json)
            except ValueError as e:
                raise Refused("--json: %s" % e)
            if not isinstance(body, dict):
                raise Refused("--json must be a JSON object")
            if body.get("lane", lane) != lane:
                raise Refused("this console's lane is %s, not %s" % (lane, body.get("lane")))
        else:
            if not (a.title and a.prompt):
                raise Refused("create needs --title and --prompt (or --json)")
            if a.related and not a.repo:
                raise Refused("--related needs --repo (without both, the Qualifier picks the repos)")
            body = {"path": a.path, "title": a.title, "prompt": a.prompt}
            if a.repo:
                body["repo"] = a.repo
            if a.related:
                body["related_repos"] = list(a.related)
        if a.drive:
            body["drive"] = a.drive
        body.update(_when(a))
        body.setdefault("flow", "v3")
        body.setdefault("lane", lane)
        if not body.get("path"):
            body["path"] = "."  # the hub needs a non-empty path
        # the same job asked twice (a retry after a timeout) is one draft on the hub
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()[:24]
        body.setdefault("idempotency_key", "console-%s-%s" % (lane, digest))
        return "POST", "/console/jobs", body
    if a.cmd == "scheduled":
        return "GET", "/console/jobs?scheduled=1", None
    if a.cmd == "projects":
        return "GET", "/console/projects" + ("?" + urlencode({"state": a.state}) if a.state else ""), None
    if a.cmd == "project":
        if a.action == "schedule":
            base = "/console/projects/%s/schedules" % _q(a.pid)
            if a.list:
                return "GET", base, None
            if a.stop:
                return "DELETE", "%s/%s" % (base, _q(a.stop)), None
            return "POST", base, schedule_body(a)
        if lane not in LANES:
            raise Refused("no OPS_CONSOLE_LANE: project create works only inside a lane console turn")
        if a.action != "create" or not (a.title and a.brief and a.repo):
            raise Refused("project create needs --title, --brief and at least one --repo")
        body = {"lane": lane, "title": a.title, "proposal": a.brief, "repos": list(a.repo)}
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()[:24]
        body["idempotency_key"] = "console-project-%s-%s" % (lane, digest)
        return "POST", "/console/projects", body
    base = "/console/jobs/%s" % _q(a.id)
    if a.cmd == "submit":
        return "POST", base + "/submit", {}
    if a.cmd in ("approve", "reject", "cancel", "retry"):
        return "POST", "%s/%s" % (base, a.cmd), ({"note": a.note} if a.note else {})
    if a.cmd == "reschedule":
        return "PATCH", base + "/schedule", _when(a)
    if a.cmd == "drive":
        return "POST", base + "/drive", {"drive": a.drive}
    if a.cmd == "flag":
        return "POST", base + "/flags", {"kind": a.kind, "reason": a.reason}
    if a.cmd == "clear":
        return "POST", "%s/flags/%s/clear" % (base, _q(a.kind)), {}
    if a.cmd == "answer":
        text = stdin.read().strip() if a.text == "-" else a.text
        if not text:
            raise Refused("the answer is empty")
        return "POST", "%s/questions/%s/answer" % (base, _q(a.question)), {"answer": text}
    raise Refused("unknown command")


def _held(jobs):
    """The held jobs of GET ?scheduled=1, short, each with its due time in Eastern time (None until it is known)."""
    def et(due):
        return datetime.fromisoformat(due.replace("Z", "+00:00")).astimezone(EASTERN).strftime("%Y-%m-%d %H:%M %Z") if due else None
    return [{"id": j["id"], "title": j.get("title"), "state": j.get("state"), "drive": j.get("drive"),
             "due_et": et((j.get("scheduled") or {}).get("due_at")), "scheduled": j.get("scheduled")} for j in jobs]


def _scheduling(a):
    return a.cmd in ("reschedule", "scheduled") or getattr(a, "action", None) == "schedule" or bool(
        getattr(a, "at", None) or getattr(a, "after", None))


def _old_hub(status, d):
    detail = str(d.get("detail") or "")
    return (status == 404 and detail == "no such route") or (status == 422 and "unknown field" in detail)


def _hub(env):
    from opsctl import config
    from opsctl.console_hub import ConsoleHub
    return ConsoleHub(cli=config.hub_cli(env), env=env)


def main(argv, env=None, out=None, hub=None, stdin=None):
    env = dict(os.environ if env is None else env)
    out, stdin, hub = out or sys.stdout, stdin or sys.stdin, hub or _hub
    try:
        a = parser().parse_args(argv)
        if not a.cmd:
            raise Refused("a command is needed (opsctl console --help)")
        method, path, body = route(a, stdin, env.get("OPS_CONSOLE_LANE"))
    except Refused as e:
        out.write("opsctl console: %s\n" % e)
        return 2
    token = env.pop(TOKEN_ENV, None)  # the hub CLI never sees it
    if not token:
        out.write("opsctl console: no %s: these commands work only inside a lane console turn\n" % TOKEN_ENV)
        return 2
    try:
        status, data = hub(env).turn(token).call(method, path, body)
    except HubError as e:
        out.write("opsctl console: %s\n" % e)
        return 1
    if not 200 <= status < 300:
        d = data if isinstance(data, dict) else {"detail": data}
        out.write("opsctl console: %s %s: %d %s: %s\n" % (method, path, status, d.get("error"), d.get("detail")))
        if _scheduling(a) and _old_hub(status, d):
            out.write("opsctl console: this hub is too old for scheduled jobs (needs hub contract v3.57)\n")
        return 1
    if a.cmd == "scheduled":
        data = _held(data)
    out.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return 0
