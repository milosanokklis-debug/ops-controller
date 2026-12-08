"""`opsctl project ...`: the project of the agent's own job (OPSCTL_JOB_ID -> project_id), hub contract v3.27.

There is no project id argument: an agent only ever reaches its own job's project. What it may do depends on its
role (OPSCTL_ROLE) and its job's project_role (PROJECT_CMDS). Exit 0 done, 1 hub error, 2 refused (nothing written).
"""
import json
import os
import sys

from opsctl.console_cli import _schedule_args, schedule_body
from opsctl.hub import HubError
from opsctl.jobcli import _ID, Refused, _Parser, _estimate, _old_hub_field, estimate_args

READ = {"show", "doc"}
PROJECT_CMDS = {
    ("qualifier", "plan"): READ | {"put-doc", "put-sections", "start-sections", "schedule"},
    ("qualifier", "section"): READ,
    ("qualifier", "change"): READ,
    ("scribe", "plan"): READ | {"put-doc", "change"},
    ("scribe", "section"): READ | {"put-doc", "change"},
    ("scribe", "change"): READ | {"put-doc", "change"},
}
CHANGE_KINDS = ("note", "scope", "job")


def parser():
    p = _Parser(prog="opsctl project", description="the project of this agent's own job")
    sub = p.add_subparsers(dest="action", parser_class=_Parser)
    sub.add_parser("show", help="the project as JSON without the doc: doc_version, sections, jobs, changes")
    sub.add_parser("doc", help="print the project doc (markdown); its version is doc_version in `show`")
    d = sub.add_parser("put-doc", help="write the doc on top of the version you read (409 version_conflict if stale)")
    d.add_argument("--file", required=True)
    d.add_argument("--base-version", required=True, type=int)
    d.add_argument("--note")
    s = sub.add_parser("put-sections", help="replace the ordered sections: a JSON array of "
                       "{key, title, summary, repo, related_repos?, depends_on?}")
    s.add_argument("--file", required=True)
    estimate_args(s)
    t = sub.add_parser("start-sections", help="mark ready sections to start together when the project runs "
                       "(build limits queue the extra jobs)")
    t.add_argument("--key", required=True, action="append", help="a section key; repeat for each section")
    _schedule_args(sub.add_parser("schedule", help="a repeating schedule: one change job in the project at each "
                                  "run (Eastern time)"))
    c = sub.add_parser("change", help="append a change to the project's log, for this job")
    c.add_argument("--kind", required=True, choices=CHANGE_KINDS)
    c.add_argument("--text", required=True)
    c.add_argument("--section-key")
    return p


def main(argv, env=None, hub=None, out=None):
    env = os.environ if env is None else env
    out = out or sys.stdout
    try:
        return _run(argv, env, hub, out)
    except Refused as e:
        out.write("opsctl project: refused: %s\n" % e)
        return 2
    except HubError as e:
        out.write("opsctl project: hub said: %s\n" % e)
        return 1


def _read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError as e:
        raise Refused("cannot read %s: %s" % (path, e))


def _run(argv, env, hub, out):
    jid, role = env.get("OPSCTL_JOB_ID"), env.get("OPSCTL_ROLE")
    if not jid or not _ID.match(jid) or role not in {r for r, _ in PROJECT_CMDS}:
        raise Refused("only for project agents the listener started (OPSCTL_JOB_ID and OPSCTL_ROLE)")
    args = parser().parse_args(list(argv))
    if not args.action:
        raise Refused("no command")
    if hub is None:
        from opsctl import config
        from opsctl.hub import CliHub
        hub = CliHub(cli=config.hub_cli(), env=dict(env))
    job = hub.job(jid)
    if not job or not job.get("project_id"):
        raise Refused("job %s is not a project job" % jid)
    if args.action not in PROJECT_CMDS.get((role, job.get("project_role")), ()):
        raise Refused("%s on a %s job may not run `%s`" % (role, job.get("project_role"), args.action))
    pid = job["project_id"]
    if args.action == "show":
        p = hub.get_project(pid)
        p.pop("doc", None)
        out.write(json.dumps(p, indent=1, sort_keys=True) + "\n")
    elif args.action == "doc":
        out.write(hub.get_project(pid)["doc"])
    elif args.action == "put-doc":
        p = hub.put_project_doc(pid, _read(args.file), args.base_version, note=args.note)
        out.write("doc_version %s\n" % p["doc_version"])
    elif args.action == "put-sections":
        try:
            sections = json.loads(_read(args.file))
        except ValueError as e:
            raise Refused("%s is not JSON: %s" % (args.file, e))
        if not isinstance(sections, list):
            raise Refused("%s must hold a JSON array of sections" % args.file)
        estimate = _estimate(args)
        try:
            p = hub.put_project_sections(pid, sections, estimate=estimate)
        except HubError as e:
            if _old_hub_field(e, {"estimate": estimate, "related_repos": None}) != "estimate":
                raise
            out.write("opsctl project: this hub does not take the estimate yet (before v3.32); sections set without it "
                      "(put the bucket in the project doc)\n")
            p = hub.put_project_sections(pid, sections)
        out.write("sections %s\n" % " ".join(s["key"] for s in p["sections"]))
    elif args.action == "start-sections":
        try:
            hub.start_project_sections(pid, args.key)
        except HubError as e:
            if e.status == 404 and isinstance(e.body, dict) and e.body.get("detail") == "no such route":
                raise Refused("hub too old for start-sections (needs contract v3.39); name the sections that start "
                              "together in the project doc instead")
            raise
        out.write("marked to start together: %s\n" % " ".join(args.key))
    elif args.action == "schedule":
        body = None if args.list or args.stop else schedule_body(args)
        try:
            if args.list:
                out.write(json.dumps(hub.list_project_schedules(pid), indent=1, sort_keys=True) + "\n")
            elif args.stop:
                hub.stop_project_schedule(pid, args.stop)
                out.write("schedule %s stopped\n" % args.stop)
            else:
                sc = hub.add_project_schedule(pid, body)
                out.write("schedule %s, next run %s\n" % (sc["id"], sc.get("next_run_at")))
        except HubError as e:
            if e.status == 404 and isinstance(e.body, dict) and e.body.get("detail") == "no such route":
                raise Refused("hub too old for project schedules (needs contract v3.57)")
            raise
    else:
        hub.add_project_change(pid, args.kind, args.text, job_id=jid, section_key=args.section_key)
        out.write("change posted\n")
    return 0
