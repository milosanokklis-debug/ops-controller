"""`opsctl project ...`: the project of the agent's own job (OPSCTL_JOB_ID -> project_id), hub contract v3.27.

There is no project id argument: an agent only ever reaches its own job's project. What it may do depends on its
role (OPSCTL_ROLE) and its job's project_role (PROJECT_CMDS). Exit 0 done, 1 hub error, 2 refused (nothing written).
"""
import json
import os
import sys

from opsctl.hub import HubError
from opsctl.jobcli import _ID, Refused, _Parser, _estimate, _old_hub_field, estimate_args

READ = {"show", "doc"}
PROJECT_CMDS = {
    ("qualifier", "plan"): READ | {"put-doc", "put-sections", "start-sections"},
    ("qualifier", "section"): READ,
    ("qualifier", "change"): READ,
    ("scribe", "plan"): READ | {"put-doc", "change"},
    ("scribe", "section"): READ | {"put-doc", "change"},
    ("scribe", "change"): READ | {"put-doc", "change"},
    ("manager", "plan"): READ | {"put-doc", "put-sections", "change", "new-job", "retry", "escalate", "proofs"},
    ("builder", "change"): READ | {"change"},  # a local-builder logs its results in a workspace (hub v3.76)
}
CHANGE_KINDS = ("note", "scope", "job")
MAX_TRIES = 3
LOCKED_STATES = ("done", "active")
SECTION_FIELDS = ("title", "summary", "repo", "related_repos", "depends_on")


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
    c = sub.add_parser("change", help="append a change to the project's log, for this job")
    c.add_argument("--kind", required=True, choices=CHANGE_KINDS)
    c.add_argument("--text", required=True)
    c.add_argument("--section-key")
    n = sub.add_parser("new-job", help="manager: start a fix or change job in the project, once per fault "
                       "(hub key pm:<fault>; at most 3 a day per project)")
    n.add_argument("--fault", required=True, help="the fault key from your trigger, e.g. failed:<job id>")
    n.add_argument("--title", required=True)
    n.add_argument("--prompt-file", required=True)
    n.add_argument("--repo")
    n.add_argument("--related-repo", action="append", default=[])
    r = sub.add_parser("retry", help="manager: start a failed section again (only below %d tries)" % MAX_TRIES)
    r.add_argument("--key", required=True)
    r.add_argument("--text", required=True, help="why a retry should work this time")
    f = sub.add_parser("proofs", help="manager: one JSON line per proof a job of this project recorded")
    f.add_argument("--job", required=True)
    e = sub.add_parser("escalate", help="manager: HELPMEE to the owner on the plan job, with a change")
    e.add_argument("--text", required=True)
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
    say = (lambda t: "manager: " + t) if role == "manager" else (lambda t: t)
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
        if role == "manager":
            _manager_sections_ok(hub.get_project(pid), sections)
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
    elif args.action == "new-job":
        try:
            j = hub.create_project_job(pid, args.title, _read(args.prompt_file), "pm:" + args.fault,
                                       repo=args.repo, related_repos=args.related_repo)
        except HubError as e:
            if e.status == 429 and isinstance(e.body, dict) and e.body.get("error") == "manager_limit":
                raise Refused("hub manager_limit: 3 manager jobs in 24 h on this project; escalate instead")
            raise
        hub.add_project_change(pid, "job", say("job %s for %s: %s" % (j["id"], args.fault, args.title)), job_id=j["id"])
        out.write("job %s\n" % j["id"])
    elif args.action == "retry":
        p = hub.get_project(pid)
        s = next((s for s in p["sections"] if s["key"] == args.key), None)
        if s is None or s.get("state") != "failed":
            raise Refused("section %s is %s; only a failed section is retried" % (args.key, s and s.get("state")))
        if p["drive"] == "auto" and (s.get("job") or {}).get("state") == "dead" and "helpmee" not in _flags(p, s):
            raise Refused("section %s's dead job is still in the hub's auto-retry; leave it" % args.key)
        tries = s.get("tries") or 0
        if tries >= MAX_TRIES:
            raise Refused("section %s has had %d tries; escalate instead" % (args.key, tries))
        old = (s.get("job") or {}).get("id")
        hub.retry_project_section(pid, args.key)
        hub.add_project_change(pid, "note", say("retried section %s (job %s failed, try %d of %d): %s"
                                                % (args.key, old, tries + 1, MAX_TRIES, args.text)), section_key=args.key)
        out.write("section %s retried\n" % args.key)
    elif args.action == "proofs":
        if args.job not in {j.get("id") for j in hub.get_project(pid).get("jobs") or []}:
            raise Refused("job %s is not in this project" % args.job)
        for x in hub.proofs(args.job):
            out.write(json.dumps(x, sort_keys=True) + "\n")
    elif args.action == "escalate":
        hub.set_flag(jid, "helpmee", args.text)
        hub.add_project_change(pid, "note", say("escalated to the owner: " + args.text), job_id=jid)
        out.write("escalated\n")
    else:
        hub.add_project_change(pid, args.kind, say(args.text), job_id=jid, section_key=args.section_key)
        out.write("change posted\n")
    return 0


def _flags(p, section):
    jid = (section.get("job") or {}).get("id")
    return next((j.get("flags") or [] for j in p.get("jobs") or [] if j.get("id") == jid), [])


def _manager_sections_ok(p, sections):
    """The manager changes sections only under AUTO drive, and never a done or active one."""
    if p.get("drive") != "auto":
        raise Refused("the project is in PLAN drive: scope changes are the owner's; escalate instead")
    new = {s.get("key"): s for s in sections if isinstance(s, dict)}
    norm = lambda s: tuple(s.get(f) or ([] if f in ("related_repos", "depends_on") else None) for f in SECTION_FIELDS)
    for s in p["sections"]:
        if s.get("state") not in LOCKED_STATES:
            continue
        if s["key"] not in new:
            raise Refused("section %s is %s and may not be removed" % (s["key"], s["state"]))
        if norm(new[s["key"]]) != norm(s):
            raise Refused("section %s is %s and may not be changed" % (s["key"], s["state"]))
