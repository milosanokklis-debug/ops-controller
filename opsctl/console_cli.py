"""`opsctl console ...`: the lane console's job-board commands (hub contract v3.16 /console/* routes).

They work only inside a live console turn: the listener puts the turn token in the console's env as
OPS_CONSOLE_TOKEN, and the hub accepts it only from this device while that turn is held. Every route acts on the
device's own lane; another lane's job is 403 wrong_lane. Prints the hub's JSON reply.
In a project console's turn (hub v3.76) they act on that project only (403 wrong_project); `project show` prints
the project in a data block and `project note` logs a note in it. There (OPS_CONSOLE_PROJECT set) `create` exits 1
"project link missing" unless the hub's answer is a change job of that project.
`opsctl console attach` stores images on the website and posts one console message that shows them.
`answer` is refused in an event turn (OPS_CONSOLE_TURN=event), for every question and drive: the hub stores it as
`console:<lane>`, which readers take for the owner's words. An event turn's reply is a push to the owner, so on a board with
a project manager its HELPMEE goes to the manager, and every job it prints leaves out what waits for the manager.
`connections helpmee`, a push to the owner, is refused in an event turn.
`opsctl console connections attach|remove` changes this PC's lane profile, not the hub, and only in an owner turn.
`opsctl console connections` prints one line per connection instead: lane/device name: state, error and fix.
Exit 0 done, 1 hub refusal or hub unreachable, 2 refused here (bad usage or no token; nothing was sent).
"""
import hashlib
import json
import os
import sys
from urllib.parse import quote, urlencode

from opsctl import attachments, lane_mcp, owner_path, settings
from opsctl.agents import AUDITORS, data_block
from opsctl.hub import FLAGS, HubError
from opsctl.jobcli import CONNECTION, Refused, _Parser
from opsctl.settings import LANES

TOKEN_ENV = "OPS_CONSOLE_TOKEN"
HUB_SINCE = {"after-merge": "v3.101", "close-unmet": "v3.106"}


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
    pr = sub.add_parser("project", help="start a hub project in this lane (PLAN drive); in a project console: "
                        "show it, log a note, schedule its jobs").add_subparsers(dest="action", parser_class=_Parser)
    pr.add_parser("show", help="the project console's project: doc, sections, jobs, log, schedules")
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
    an.add_argument("text")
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
        # the same job asked twice (a retry after a timeout) is one draft on the hub
        digest = hashlib.sha256(((project or "") + json.dumps(body, sort_keys=True)).encode("utf-8")).hexdigest()[:24]
        scope = "%s-p%s" % (lane, project[:8]) if project else lane
        body.setdefault("idempotency_key", "console-%s-%s" % (scope, digest))
        return "POST", "/console/jobs", body
    if a.cmd == "audit-run":
        if lane not in LANES:
            raise Refused("no OPS_CONSOLE_LANE: audit-run works only inside a lane console turn")
        body = {"all": True} if a.all else {"target": a.target[0]} if len(a.target) == 1 else {"targets": a.target}
        return "POST", "/admin/auditors/%s/test" % _q(a.auditor), body
    if a.cmd == "projects":
        return "GET", "/console/projects" + ("?" + urlencode({"state": a.state}) if a.state else ""), None
    if a.cmd == "project" and a.action == "show":
        return "GET", "/console/project", None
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


def _without_pm_items(data):
    """Drop from each job in the hub's reply the open questions that wait for a project manager, and their flag."""
    if isinstance(data, dict) and isinstance(data.get("jobs"), list):
        data = data["jobs"]
    for job in data if isinstance(data, list) else [data]:
        if not isinstance(job, dict):
            continue
        questions, flags = job.get("questions") or [], job.get("flags") or []
        waiting = [q for q in questions if q.get("answer") is None and owner_path.marked(q)]
        if waiting:
            job["questions"] = [q for q in questions if q not in waiting]
            job["flags"] = [f for f in flags if f.get("kind") != "question" or not owner_path.MARK.match(str(f.get("reason")))]
            job["waits_for_pm"] = len(waiting)


def main(argv, env=None, out=None, hub=None, stdin=None):
    env = dict(os.environ if env is None else env)
    out, stdin, hub = out or sys.stdout, stdin or sys.stdin, hub or _hub
    try:
        a = parser().parse_args(argv)
        if not a.cmd:
            raise Refused("a command is needed (opsctl console --help)")
        project = env.get("OPS_CONSOLE_PROJECT")
        lane = env.get("OPS_CONSOLE_LANE")
        event = env.get("OPS_CONSOLE_TURN") == "event"
        if a.cmd == "answer" and event:
            raise Refused("an event turn never answers a question (no owner is in it): leave the question open for "
                          "the owner")
        if a.cmd == "connections" and a.action == "helpmee" and event:
            raise Refused("an event turn never asks the owner to sign in: set a devops flag on the job instead")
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
    try:
        if event and a.cmd == "flag" and a.kind == "helpmee":
            device = hub(env).plain
            kind = "connection" if CONNECTION.match(a.reason) else "helpmee"
            if owner_path.hand_over(device, device.job(a.id), kind, a.reason, env, waits=False):
                out.write("%s. Do not ask the owner in your reply\n" % owner_path.HANDED)
                return 0
        status, data = hub(env).turn(token).call(method, path, body)
    except (HubError, Refused) as e:
        out.write("opsctl console: %s\n" % e)
        return 1
    if not 200 <= status < 300:
        d = data if isinstance(data, dict) else {"detail": data}
        out.write("opsctl console: %s %s: %d %s: %s\n" % (method, path, status, d.get("error"), d.get("detail")))
        if a.cmd in HUB_SINCE and status == 404:
            out.write("opsctl console: no such job in this lane, or the hub is older than %s: update the hub\n"
                      % HUB_SINCE[a.cmd])
        return 1
    if event:
        _without_pm_items(data)
    if a.cmd == "create" and project:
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
        out.write(data_block("project", json.dumps(data, indent=2, ensure_ascii=False)) + "\n")
        return 0
    if a.cmd == "connections" and not a.action and isinstance(data, list):
        out.write("".join(_connection_line(c) for c in data) or "no connections reported in this lane\n")
        return 0
    out.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return 0


def _connection_line(c):
    fix = c.get("fix") or {}
    why = ": %s" % c["last_error"] if c.get("last_error") else ""
    to_do = " -> %s" % " ".join(x for x in (fix.get("text"), fix.get("url")) if x) if c.get("state") != "connected" else ""
    return "%s/%s %s: %s%s%s\n" % (c.get("lane"), c.get("device_name"), c.get("name"), c.get("state"), why, to_do)
