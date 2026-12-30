"""`opsctl console ...`: the lane console's job-board commands (hub contract v3.16 /console/* routes).

They work only inside a live console turn: the listener puts the turn token in the console's env as
OPS_CONSOLE_TOKEN, and the hub accepts it only from this device while that turn is held. Every route acts on the
device's own lane; another lane's job is 403 wrong_lane. Prints the hub's JSON reply.
In a project console's turn (hub v3.76) they act on that project only (403 wrong_project); `project show` prints
the project in a data block and `project note` logs a note in it. There (OPS_CONSOLE_PROJECT set) `create` exits 1
"project link missing" unless the hub's answer is a change job of that project.
In a lane terminal, `create --project <id>` makes the job in that project (the same check), `move` puts a job on another
board and `project show <id>` prints a short view of one project of the lane (hub v3.123). The hub takes create and move
only in an owner turn, and no AUTO job the owner has not approved in a project that approves its jobs itself.
`opsctl console attach` stores images on the website and posts one console message that shows them.
`answer` is refused in an event turn (OPS_CONSOLE_TURN=event), for every question and drive: the hub stores it as
`console:<lane>`, which readers take for the owner's words.
`opsctl console connections attach|remove` changes this PC's lane profile, not the hub, and only in an owner turn.
`opsctl console connections` prints one line per connection instead: lane/device name: state, error and fix.
Exit 0 done, 1 hub refusal or hub unreachable, 2 refused here (bad usage or no token; nothing was sent).
"""
import hashlib
import json
import os
import sys
from urllib.parse import quote, urlencode

from opsctl import attachments, lane_mcp, settings
from opsctl.agents import AUDITORS, data_block
from opsctl.hub import FLAGS, HubError
from opsctl.jobcli import Refused, _Parser
from opsctl.settings import LANES

TOKEN_ENV = "OPS_CONSOLE_TOKEN"
HUB_SINCE = {"after-merge": ("job", "v3.101"), "close-unmet": ("job", "v3.106"), "move": ("job or board", "v3.104")}
PROJECT_SINCE = ("project", "v3.123")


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
    c.add_argument("--project", help="make it in this project of the lane (owner turns only; hub v3.123)")
    mv = sub.add_parser("move", help="put a job on another board of the lane (owner turns only; hub v3.104)")
    mv.add_argument("id")
    mv.add_argument("board", help="a project id, or a standing board such as general-work")
    pr = sub.add_parser("project", help="start a hub project in this lane (PLAN drive) or show one; in a project "
                        "console: show it, log a note, schedule its jobs").add_subparsers(dest="action", parser_class=_Parser)
    sh = pr.add_parser("show", help="a project of the lane: sections, jobs, last changes (hub v3.123); without an id, the "
                       "project console's project: doc, sections, jobs, log, schedules")
    sh.add_argument("id", nargs="?")
    pr.add_parser("note", help="log a note (a result, a link) in the project console's project").add_argument("text")
    sc = pr.add_parser("schedule", help="a repeating job in a project")
    sc.add_argument("id", help="the project id")
    sc.add_argument("--cadence", choices=("daily", "weekly"), required=True)
    sc.add_argument("--at", required=True, help="HH:MM, the hub's time zone")
    sc.add_argument("--weekday", help="mon..sun, weekly only")
    sc.add_argument("--title", required=True)
    sc.add_argument("--prompt", required=True)
    pr.add_parser("schedules", help="a project's schedules").add_argument("id")
    us = pr.add_parser("unschedule", help="stop a schedule")
    us.add_argument("id")
    us.add_argument("schedule")
    pc = pr.add_parser("create", help="the Project-Planner then plans it with the owner")
    pc.add_argument("--title")
    pc.add_argument("--brief", help="the proposal: what the project is for")
    pc.add_argument("--repo", action="append", help="owner/name, repeatable, the first is the main repo; leave it out and the Qualifier picks the repos")
    ps = sub.add_parser("projects", help="the lane's projects")
    ps.add_argument("--state")
    sub.add_parser("submit", help="draft -> qualifying").add_argument("id")
    for name, need in (("approve", False), ("reject", True), ("cancel", False), ("retry", False)):
        a = sub.add_parser(name, help="%s a job of this lane" % name)
        a.add_argument("id")
        a.add_argument("--note", required=need)
    sub.add_parser("infra-approve", help="the owner approves a work-lane job's infra cost over the cap (owner turns "
                   "only; never Grafana over the free plan)").add_argument("id")
    d = sub.add_parser("drive", help="set a job's drive (owner turns only, before approval)")
    d.add_argument("id")
    d.add_argument("drive", choices=("plan", "auto"))
    am = sub.add_parser("after-merge", help="set which steps and Done-when items are proven after the merge (owner "
                        "turns only; hub v3.101)")
    am.add_argument("id")
    am.add_argument("--items", required=True, help='proof steps, e.g. 3,done:2; they replace the list, "" clears it')
    am.add_argument("--reason", required=True, help="why, in the owner's words")
    cu = sub.add_parser("close-unmet", help="end a merged job with after-merge items that will not be met (owner turns "
                        "only; hub v3.106)")
    cu.add_argument("id")
    cu.add_argument("--items", required=True, help="every open after-merge item, e.g. 3,done:2")
    cu.add_argument("--reason", required=True, help="why they are not met, in the owner's words")
    cu.add_argument("--follow-up", help="the job that takes the items over")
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
    an.add_argument("text", help="the answer; - reads stdin; put -- before a text that starts with -")
    ar = sub.add_parser("audit-run", help="owner turns, any lane: a test run of an auditor on chosen targets or all")
    ar.add_argument("auditor", choices=AUDITORS)
    ag = ar.add_mutually_exclusive_group(required=True)
    ag.add_argument("--target", action="append", help="a target, e.g. agents/qualifier.md (repeatable)")
    ag.add_argument("--all", action="store_true", help="every target of the auditor")
    cn = sub.add_parser("connections", help="the lane's logins and OAuth connections with their fix steps (hub "
                        "v3.66); test: re-test them; helpmee: tell the owner").add_subparsers(dest="action",
                                                                                         parser_class=_Parser)
    cn.add_parser("test", help="re-test the lane's devices, or one").add_argument("--device", help="a device name or id")
    hm = cn.add_parser("helpmee", help="send the owner one notification with the fix step")
    hm.add_argument("device")
    hm.add_argument("name")
    lane_mcp.add_ops(cn)
    at = sub.add_parser("attach", help="show the owner images (PNG, JPEG, WebP) in this console")
    at.add_argument("images", nargs="+")
    at.add_argument("--caption", help="one line shown with the images")
    h = sub.add_parser("history", help="archived console sessions; with an id, that session's messages")
    h.add_argument("id", nargs="?")
    h.add_argument("--limit", type=int)
    return p


def _q(s):
    s = str(s)
    if s in ("", ".", ".."):
        raise Refused("bad id: %r" % s)
    return quote(s, safe="")


def _items(text):
    return [x.strip() for x in text.split(",") if x.strip()]


def _project_job(a, lane, project):
    """The project's own job route, which takes neither lane, path nor flow."""
    if project:
        raise Refused("this project console's create already adds to its project: leave out --project")
    if a.json:
        raise Refused("--project does not go with --json: use --title and --prompt")
    if a.path != ".":
        raise Refused("--project does not take --path")
    if not (a.title and a.prompt):
        raise Refused("create needs --title and --prompt")
    if a.related and not a.repo:
        raise Refused("--related needs --repo (without both, the job uses the project's main repo)")
    path = "/console/projects/%s/jobs" % _q(a.project)
    body = {"title": a.title, "prompt": a.prompt}
    if a.repo:
        body["repo"] = a.repo
    if a.related:
        body["related_repos"] = list(a.related)
    if a.drive:
        body["drive"] = a.drive
    body["idempotency_key"] = _job_key(body, lane, a.project)
    return "POST", path, body


def _job_key(body, lane, project):
    """The same job asked twice (a retry after a timeout) is one draft on the hub."""
    digest = hashlib.sha256(((project or "") + json.dumps(body, sort_keys=True)).encode("utf-8")).hexdigest()[:24]
    return "console-%s-%s" % ("%s-p%s" % (lane, project[:8]) if project else lane, digest)


def route(a, stdin, lane, project=None):
    """(method, path, body) of the parsed command; project: a project console turn's project id."""
    if a.cmd == "jobs":
        q = [(k, getattr(a, k)) for k in ("flag", "state", "fields", "limit", "cursor") if getattr(a, k)]
        return "GET", "/console/jobs" + ("?" + urlencode(q) if q else ""), None
    if a.cmd == "job":
        return "GET", "/console/jobs/%s" % _q(a.id), None
    if a.cmd == "history":
        if not a.id:
            return "GET", "/console/archives", None
        return "GET", "/console/archives/%s/messages%s" % (_q(a.id), "?limit=%d" % a.limit if a.limit else ""), None
    if a.cmd == "connections":
        if a.action == "test":
            return "POST", "/console/connections/test", ({"device": a.device} if a.device else {})
        if a.action == "helpmee":
            return "POST", "/console/connections/%s/%s/helpmee" % (_q(a.device), _q(a.name)), {}
        return "GET", "/console/connections", None
    if a.cmd == "create":
        if lane not in LANES:
            raise Refused("no OPS_CONSOLE_LANE: create works only inside a lane console turn")
        if a.project is not None:
            return _project_job(a, lane, project)
        if a.json:
            try:
                body = json.loads(stdin.read() if a.json == "-" else a.json)
            except ValueError as e:
                raise Refused("--json: %s" % e)
            if not isinstance(body, dict):
                raise Refused("--json must be a JSON object")
            if body.get("lane", lane) != lane:
                raise Refused("this console's lane is %s, not %s" % (lane, body.get("lane")))
            if project and ("project_id" in body or "project_role" in body):
                raise Refused("the hub links the project from the turn; do not send project_id/project_role")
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
        body.setdefault("flow", "v3")
        body.setdefault("lane", lane)
        if not body.get("path"):
            body["path"] = "."  # the hub needs a non-empty path
        body.setdefault("idempotency_key", _job_key(body, lane, project))
        return "POST", "/console/jobs", body
    if a.cmd == "audit-run":
        if lane not in LANES:
            raise Refused("no OPS_CONSOLE_LANE: audit-run works only inside a lane console turn")
        body = {"all": True} if a.all else {"target": a.target[0]} if len(a.target) == 1 else {"targets": a.target}
        return "POST", "/admin/auditors/%s/test" % _q(a.auditor), body
    if a.cmd == "projects":
        return "GET", "/console/projects" + ("?" + urlencode({"state": a.state}) if a.state else ""), None
    if a.cmd == "project" and a.action == "show":
        return "GET", "/console/project" if a.id is None else "/console/projects/%s" % _q(a.id), None
    if a.cmd == "project" and a.action == "note":
        if not a.text.strip():
            raise Refused("the note is empty")
        return "POST", "/console/project/changes", {"text": a.text}
    if a.cmd == "project" and a.action in ("schedule", "schedules", "unschedule"):
        base = "/console/projects/%s/schedules" % _q(a.id)
        if a.action == "schedules":
            return "GET", base, None
        if a.action == "unschedule":
            return "DELETE", "%s/%s" % (base, _q(a.schedule)), None
        body = {"cadence": a.cadence, "at_hhmm": a.at, "title": a.title, "prompt": a.prompt}
        if a.weekday:
            body["weekday"] = a.weekday
        return "POST", base, body
    if a.cmd == "project":
        if lane not in LANES:
            raise Refused("no OPS_CONSOLE_LANE: project create works only inside a lane console turn")
        if a.action != "create" or not (a.title and a.brief):
            raise Refused("project create needs --title and --brief")
        body = {"lane": lane, "title": a.title, "proposal": a.brief}
        if a.repo:
            body["repos"] = list(a.repo)
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()[:24]
        body["idempotency_key"] = "console-project-%s-%s" % (lane, digest)
        return "POST", "/console/projects", body
    base = "/console/jobs/%s" % _q(a.id)
    if a.cmd == "move":
        if not a.board.strip():
            raise Refused("move needs a board: a project id or a standing board")
        return "POST", base + "/board", {"board_id": a.board}
    if a.cmd == "submit":
        return "POST", base + "/submit", {}
    if a.cmd in ("approve", "reject", "cancel", "retry"):
        return "POST", "%s/%s" % (base, a.cmd), ({"note": a.note} if a.note else {})
    if a.cmd == "infra-approve":
        return "POST", base + "/infra-approve", {}
    if a.cmd == "drive":
        return "POST", base + "/drive", {"drive": a.drive}
    if a.cmd == "after-merge":
        return "POST", base + "/after-merge", {"items": _items(a.items), "reason": a.reason}
    if a.cmd == "close-unmet":
        body = {"items": _items(a.items), "reason": a.reason}
        if a.follow_up:
            body["follow_up"] = a.follow_up
        return "POST", base + "/close-unmet", body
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
        project = env.get("OPS_CONSOLE_PROJECT")
        lane = env.get("OPS_CONSOLE_LANE")
        if a.cmd == "answer" and env.get("OPS_CONSOLE_TURN") == "event":
            raise Refused("an event turn never answers a question (no owner is in it): leave the question open for "
                          "the owner")
        attaches = a.cmd == "connections" and a.action in ("attach", "remove")
        if attaches:
            if env.get("OPS_CONSOLE_TURN") != "owner" or project or lane not in LANES or settings.load(env)["lane"] != lane:
                raise Refused("only an owner turn of this lane's console attaches or removes a connection")
        elif a.cmd != "attach":
            method, path, body = route(a, stdin, lane, project)
        elif lane not in LANES:
            raise Refused("no OPS_CONSOLE_LANE: attach works only inside a lane console turn")
    except Refused as e:
        out.write("opsctl console: %s\n" % e)
        return 2
    token = env.pop(TOKEN_ENV, None)  # the hub CLI never sees it
    if not token:
        out.write("opsctl console: no %s: these commands work only inside a lane console turn\n" % TOKEN_ENV)
        return 2
    if attaches:
        a.op = a.action
        try:
            return lane_mcp.command(a, env, out)
        except lane_mcp.Refused as e:
            out.write("opsctl console: refused: %s\n" % e)
            return 2
    if a.cmd == "attach":
        def post(text):
            hub(env).turn(token).append([{"kind": "text", "body": {"text": text}}])
        return attachments.attach(a.images, a.caption, "/api/ops/console-attachments", {"lane": lane}, post, env, out)
    by_project = a.cmd == "create" and a.project or a.cmd == "project" and a.action == "show" and a.id
    try:
        status, data = hub(env).turn(token).call(method, path, body)
    except HubError as e:
        out.write("opsctl console: %s\n" % e)
        return 1
    if not 200 <= status < 300:
        d = data if isinstance(data, dict) else {"detail": data}
        out.write("opsctl console: %s %s: %d %s: %s\n" % (method, path, status, d.get("error"), d.get("detail")))
        since = PROJECT_SINCE if by_project else HUB_SINCE.get(a.cmd)
        if since and status == 404:
            out.write("opsctl console: no such %s in this lane, or the hub is older than %s: update the hub\n" % since)
        return 1
    project = a.project or project if a.cmd == "create" else None
    if project:
        d = data if isinstance(data, dict) else {}
        if d.get("project_id") != project or d.get("project_role") != "change":
            out.write("opsctl console: project link missing: job %s was created in the lane, not in project %s; "
                      "tell the owner, do not retry another way\n" % (d.get("id"), project))
            return 1
    if a.cmd == "history" and not a.id and isinstance(data, list):
        for x in data:
            if isinstance(x, dict):
                x.setdefault("terminal", 1)  # a hub before v3.59 has terminal 1 only
    if a.cmd == "project" and a.action == "show":
        if a.id is not None and isinstance(data, dict):
            data = _project_view(data)
        out.write(data_block("project", json.dumps(data, indent=2, ensure_ascii=False)) + "\n")
        return 0
    if a.cmd == "connections" and not a.action and isinstance(data, list):
        out.write("".join(_connection_line(c) for c in data) or "no connections reported in this lane\n")
        return 0
    out.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return 0


def _project_view(p):
    """What picks a project and reports its status; the doc and the proposal stay out of the context."""
    def pick(d, *keys):
        return {k: d.get(k) for k in keys}
    return dict(
        pick(p, "id", "title", "state", "drive", "mode", "goal", "repos"),
        sections=[dict(pick(s, "key", "title", "state"), job=pick(s["job"], "id", "state") if s.get("job") else None)
                  for s in p.get("sections") or []],
        jobs=[pick(j, "id", "title", "state", "project_role") for j in p.get("jobs") or []],
        changes=(p.get("changes") or [])[-5:])


def _connection_line(c):
    fix = c.get("fix") or {}
    why = ": %s" % c["last_error"] if c.get("last_error") else ""
    to_do = " -> %s" % " ".join(x for x in (fix.get("text"), fix.get("url")) if x) if c.get("state") != "connected" else ""
    return "%s/%s %s: %s%s%s\n" % (c.get("lane"), c.get("device_name"), c.get("name"), c.get("state"), why, to_do)
