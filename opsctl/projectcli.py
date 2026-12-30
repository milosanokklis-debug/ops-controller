"""`opsctl project ...`: the project of the agent's own job (OPSCTL_JOB_ID -> project_id), hub contract v3.27.

There is no project id argument: an agent only ever reaches its own job's project. What it may do depends on its
role (OPSCTL_ROLE) and its job's project_role (PROJECT_CMDS). Exit 0 done, 1 hub error, 2 refused (nothing written).
"""
import json
import os
import sys

from opsctl import ci, config, direction, limits, priorities, proof, qa, rescap, rules, searchcap
from opsctl.hub import HubError
from opsctl.jobcli import (NOT_ACHIEVED, PROOF_HELP, _ID, Refused, _Parser, _claim_items, _estimate, _gh,
                           _old_hub_field, _qa_why, estimate_args)

READ = {"show", "doc"}
CLAIM_PROOF_HELP = "required when the text claims (works, fixed, passes...); stored with the change: " + PROOF_HELP
PROJECT_CMDS = {
    ("qualifier", "plan"): READ | {"put-doc", "put-sections", "start-sections", "put-limits", "put-goal"},
    ("qualifier", "section"): READ,
    ("qualifier", "change"): READ,
    ("scribe", "plan"): READ | {"put-doc", "change"},
    ("scribe", "section"): READ | {"put-doc", "change"},
    ("scribe", "change"): READ | {"put-doc", "change"},
    ("manager", "plan"): READ | {"put-doc", "put-sections", "change", "new-job", "retry", "escalate", "answer",
                                 "clear-flag", "verify", "finish", "proofs", "search-limit", "resource-limit"},
    ("pm", "plan"): READ | {"put-doc", "put-sections", "verify", "finish", "proofs", "search-limit", "resource-limit"},  # the rest: opsctl/pmcli.py
    ("builder", "change"): READ | {"change"},  # a local-builder logs its results in a workspace (hub v3.76)
}
MANAGERS = ("manager", "pm")
CHANGE_KINDS = ("note", "scope", "job")
MAX_TRIES = 3
LOCKED_STATES = ("done", "active")
SECTION_FIELDS = ("title", "summary", "repo", "related_repos", "depends_on", "priority")
CLEARABLE = ("devops", "stalled")  # the hub lets only a person clear helpmee
AUTO_ONLY = {"answer", "clear-flag", "verify", "finish"}
RED = 3


def parser():
    p = _Parser(prog="opsctl project", description="the project of this agent's own job")
    sub = p.add_subparsers(dest="action", parser_class=_Parser)
    sub.add_parser("show", help="the project as JSON without the doc: doc_version, sections, jobs, changes, "
                                "usage (cost in USD, runs_without_cost); usage_incomplete: the real totals are higher")
    sub.add_parser("doc", help="print the project doc (markdown); its version is doc_version in `show`")
    d = sub.add_parser("put-doc", help="write the doc on top of the version you read (409 version_conflict if stale)")
    d.add_argument("--file", required=True)
    d.add_argument("--base-version", required=True, type=int)
    d.add_argument("--note")
    s = sub.add_parser("put-sections", help="replace the ordered sections: a JSON array of "
                       "{key, title, summary, repo, priority, related_repos?, depends_on?}; a stored section sent without a "
                       "priority keeps its own")
    s.add_argument("--file", required=True)
    estimate_args(s)
    t = sub.add_parser("start-sections", help="mark ready sections to start together when the project runs "
                       "(build limits queue the extra jobs)")
    t.add_argument("--key", required=True, action="append", help="a section key; repeat for each section")
    g = sub.add_parser("put-goal", help="planner: store the goal every job is held against (AI-managed project, while planning)")
    g.add_argument("--text", required=True)
    m = sub.add_parser("put-limits", help="planner: draft what the project manager may do without asking (AI-managed "
                       'project; the owner approves it): JSON {"rules": {key: "allow"|"ask"}, "notes": [text]}')
    m.add_argument("--file", required=True)
    c = sub.add_parser("change", help="append a change to the project's log, for this job")
    c.add_argument("--kind", required=True, choices=CHANGE_KINDS)
    c.add_argument("--text", required=True)
    c.add_argument("--section-key")
    c.add_argument("--proof-file", help=CLAIM_PROOF_HELP)
    n = sub.add_parser("new-job", help="manager: start a fix or change job in the project, once per fault "
                       "(hub key pm:<fault>; at most 3 a day per project)")
    n.add_argument("--fault", required=True, help="the fault key from your trigger, e.g. failed:<job id>")
    n.add_argument("--title", required=True)
    n.add_argument("--prompt-file", required=True)
    n.add_argument("--repo")
    n.add_argument("--related-repo", action="append", default=[])
    priorities.add_option(n)
    r = sub.add_parser("retry", help="manager: start a failed section again (only below %d tries)" % MAX_TRIES)
    r.add_argument("--key", required=True)
    r.add_argument("--text", required=True, help="why a retry should work this time")
    f = sub.add_parser("proofs", help="manager: one JSON line per proof a job of this project recorded")
    f.add_argument("--job", required=True)
    w = sub.add_parser("search-limit", help="manager: raise the web search limit (%d) of one job of this project"
                       % searchcap.LIMIT)
    w.add_argument("--job", required=True)
    w.add_argument("--limit", required=True, type=int)
    w = sub.add_parser("resource-limit", help="manager: raise a counted limit of one job of this project (%s)"
                       % ", ".join("%s: %d" % kv for kv in rescap.LIMITS.items()))
    w.add_argument("job")
    w.add_argument("kind", choices=list(rescap.LIMITS))
    w.add_argument("--limit", required=True, type=int)
    e = sub.add_parser("escalate", help="manager: HELPMEE to the owner on the plan job, with a change")
    e.add_argument("--text", required=True)
    e.add_argument("--proof-file", help=CLAIM_PROOF_HELP)
    a = sub.add_parser("answer", help="manager: answer an open question on a job of this project")
    a.add_argument("--question", required=True)
    a.add_argument("--text", required=True)
    a.add_argument("--proof-file", help=CLAIM_PROOF_HELP)
    f = sub.add_parser("clear-flag", help="manager: clear a devops or stalled flag on a job of this project")
    f.add_argument("--job", required=True)
    f.add_argument("--kind", required=True, choices=CLEARABLE)
    f.add_argument("--text", help="what settled it")
    sub.add_parser("verify", help="manager: JSON check of the done jobs' PRs (merged, CI green, QA PASS where needed) "
                   "and each repo's latest default-branch CI; exit 0 all green, %d any red" % RED)
    n = sub.add_parser("finish", help="manager: verify, then move the AUTO project to done with the proof (exit 2 on red)")
    n.add_argument("--proof-file", required=True)
    return p


def main(argv, env=None, hub=None, out=None, gh=None):
    """gh: argv -> (rc, stdout), for verify and finish (default: the gh CLI)."""
    env = os.environ if env is None else env
    out = out or sys.stdout
    try:
        return _run(argv, env, hub, out, ci.Reads(gh or _gh))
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


def _limits_list(path, env):
    """The limits list in the file, refused when malformed or when a note repeats a context file."""
    try:
        listed = limits.parsed(json.loads(_read(path)))
    except ValueError as e:
        raise Refused("%s is not a limits list: %s" % (path, e))
    try:
        copied = limits.copied_note(listed["notes"], env)
    except OSError as e:
        raise Refused("the notes cannot be checked against the context files: %s" % e)
    if copied:
        raise Refused("note %d repeats a context file: say it in your own words" % copied)
    return listed


def with_proof(say, args):
    """say, plus the text's claim proof (refused when the text claims and has none) appended as a Proof: line."""
    word = proof.claims(args.text)
    if not (word or args.proof_file):
        return say
    items = _claim_items(args.proof_file, what="a text that claims %r" % word if word else "this text")
    tail = "\nProof: " + json.dumps(items, separators=(",", ":"))
    if len(say(args.text) + tail) > 3800:  # room for the change note's own words, checked before anything is posted
        raise Refused("the text and its --proof-file are over 3800 characters: shorten them")
    return lambda t: say(t) + tail


def _run(argv, env, hub, out, gh):
    jid, role = env.get("OPSCTL_JOB_ID"), env.get("OPSCTL_ROLE")
    if not jid or not _ID.match(jid) or role not in {r for r, _ in PROJECT_CMDS}:
        raise Refused("only for project agents the listener started (OPSCTL_JOB_ID and OPSCTL_ROLE)")
    args = parser().parse_args(list(argv))
    if not args.action:
        raise Refused("no command")
    if hub is None:
        from opsctl.hub import CliHub
        hub = CliHub(cli=config.hub_cli(), env=dict(env))
    job = hub.job(jid)
    if not job or not job.get("project_id"):
        raise Refused("job %s is not a project job" % jid)
    if args.action not in PROJECT_CMDS.get((role, job.get("project_role")), ()):
        raise Refused("%s on a %s job may not run `%s`" % (role, job.get("project_role"), args.action))
    pid = job["project_id"]
    say = (lambda t: "manager: " + t) if role in MANAGERS else (lambda t: t)
    if args.action in ("change", "escalate", "answer"):
        say = with_proof(say, args)
    limited = role in MANAGERS and args.action in limits.ACTION_KEYS
    if args.action in AUTO_ONLY or limited:
        p = hub.get_project(pid)
        if role == "pm" and p.get("mode") != "managed":
            raise Refused("the project is not AI-managed")
    if args.action in AUTO_ONLY and p.get("drive") != "auto":
        raise Refused("`%s` is for AUTO projects; in PLAN drive the owner decides" % args.action)
    if args.action == "show":
        p = hub.get_project(pid)
        p.pop("doc", None)
        out.write(json.dumps(p, indent=1, sort_keys=True) + "\n")
    elif args.action == "doc":
        out.write(hub.get_project(pid)["doc"])
    elif args.action == "put-doc":
        doc = _read(args.file)
        if limited:
            hold_to_limits(hub, p, args.action, "the doc", jid, goal=limits.goal_of(doc) != limits.goal_of(p.get("doc") or ""))
        p = hub.put_project_doc(pid, doc, args.base_version, note=args.note)
        out.write("doc_version %s\n" % p["doc_version"])
    elif args.action == "put-sections":
        try:
            sections = json.loads(_read(args.file))
        except ValueError as e:
            raise Refused("%s is not JSON: %s" % (args.file, e))
        if not isinstance(sections, list):
            raise Refused("%s must hold a JSON array of sections" % args.file)
        if not limited:
            p = hub.get_project(pid)
        _section_priorities(p, sections)
        estimate = _estimate(args)
        if limited:
            _manager_sections_ok(p, sections)
            new = _changed_sections(p, sections)
            hold_to_limits(hub, p, args.action, "sections " + " ".join(str(s.get("key")) for s in new), jid,
                            texts=[str(s.get(f) or "") for s in new for f in ("title", "summary")],
                            repos=[str(r) for s in new for r in [s.get("repo") or ""] + list(s.get("related_repos") or [])])
        try:
            p = hub.put_project_sections(pid, sections, estimate=estimate)
        except HubError as e:
            if _old_hub_field(e, {"estimate": estimate, "related_repos": None}) != "estimate":
                raise
            out.write("opsctl project: this hub does not take the estimate yet (before v3.32); sections set without it "
                      "(put the bucket in the project doc)\n")
            p = hub.put_project_sections(pid, sections)
        out.write("sections %s\n" % " ".join(s["key"] for s in p["sections"]))
    elif args.action == "put-goal":
        if hub.get_project(pid).get("mode") != "managed":
            raise Refused("a goal is for AI-managed projects only")
        hub.put_project_goal(pid, args.text)
        out.write("goal stored; the owner approves it with Start project\n")
    elif args.action == "put-limits":
        listed = _limits_list(args.file, env)
        p = hub.get_project(pid)
        if p.get("mode") != "managed":
            raise Refused("limits are for AI-managed projects only")
        if "limits_draft" not in p:
            raise Refused("hub too old for put-limits (needs contract v3.108); the default limits apply")
        hub.put_project_limits(pid, listed)
        out.write("limits drafted; the owner approves them with Start project\n")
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
        priority = priorities.chosen(args)
        j = start_fix_job(hub, p, args, jid, lambda prompt: hub.create_project_job(
            pid, args.title, prompt, "pm:" + args.fault, priority=priority, repo=args.repo, related_repos=args.related_repo))
        hub.add_project_change(pid, "job", say("job %s for %s: %s" % (j["id"], args.fault, args.title)), job_id=j["id"])
        out.write("job %s\n" % j["id"])
    elif args.action == "retry":
        s = next((s for s in p["sections"] if s["key"] == args.key), None)
        if s is None or s.get("state") != "failed":
            raise Refused("section %s is %s; only a failed section is retried" % (args.key, s and s.get("state")))
        if p["drive"] == "auto" and (s.get("job") or {}).get("state") == "dead" and "helpmee" not in _flags(p, s):
            raise Refused("section %s's dead job is still in the hub's auto-retry; leave it" % args.key)
        tries = s.get("tries") or 0
        if tries >= MAX_TRIES:
            raise Refused("section %s has had %d tries; escalate instead" % (args.key, tries))
        old = (s.get("job") or {}).get("id")
        hold_to_limits(hub, p, args.action, "section " + args.key, jid)
        hub.retry_project_section(pid, args.key)
        hub.add_project_change(pid, "note", say("retried section %s (job %s failed, try %d of %d): %s"
                                                % (args.key, old, tries + 1, MAX_TRIES, args.text)), section_key=args.key)
        out.write("section %s retried\n" % args.key)
    elif args.action == "proofs":
        _own_job(hub.get_project(pid), args.job)
        for x in hub.proofs(args.job):
            out.write(json.dumps(x, sort_keys=True) + "\n")
    elif args.action == "search-limit":
        if args.limit < searchcap.LIMIT:
            raise Refused("--limit must be at least %d" % searchcap.LIMIT)
        _own_job(p, args.job)
        hold_to_limits(hub, p, args.action, "job " + args.job, jid)
        try:
            searchcap.set_limit(config.state_dir(env), args.job, args.limit)
        except (OSError, ValueError) as e:
            raise Refused("the limit was not set: %s" % e)
        hub.add_project_change(pid, "note", say("search limit of job %s set to %d" % (args.job, args.limit)),
                               job_id=args.job)
        out.write("search limit %d\n" % args.limit)
    elif args.action == "resource-limit":
        if args.limit < rescap.LIMITS[args.kind]:
            raise Refused("--limit must be at least %d" % rescap.LIMITS[args.kind])
        _own_job(p, args.job)
        hold_to_limits(hub, p, args.action, "%s of job %s" % (args.kind, args.job), jid)
        try:
            rescap.set_limit(config.state_dir(env), args.job, args.kind, args.limit)
        except (OSError, ValueError) as e:
            raise Refused("the limit was not set: %s" % e)
        hub.add_project_change(pid, "note", say("%s limit of job %s set to %d" % (args.kind, args.job, args.limit)),
                               job_id=args.job)
        out.write("%s limit %d\n" % (args.kind, args.limit))
    elif args.action == "answer":
        q = _question(hub, p, args.question)
        refuse_owners_question(hub, p, q, args.text)
        hub.answer(q["id"], args.text)
        hub.add_project_change(pid, "note", say("answered question %s on job %s: %s" % (q["id"], q["job_id"], args.text)),
                               job_id=q["job_id"])
        out.write("answered\n")
    elif args.action == "clear-flag":
        _own_job(p, args.job)
        hold_to_limits(hub, p, args.action, "%s on job %s" % (args.kind, args.job), jid)
        hub.clear_flag(args.job, args.kind)
        hub.add_project_change(pid, "note", say("cleared %s on job %s%s" % (args.kind, args.job,
                                                                             ": " + args.text if args.text else "")),
                               job_id=args.job)
        out.write("cleared\n")
    elif args.action == "verify":
        report = verify(hub, p, env, gh)
        out.write(json.dumps(report, indent=1, sort_keys=True) + "\n")
        return 0 if report["ok"] else RED
    elif args.action == "finish":
        proof = _read(args.proof_file)
        report = verify(hub, p, env, gh)
        if not report["ok"]:
            raise Refused("verify is red, the project stays open: %s" % json.dumps(report, sort_keys=True))
        hub.finish_project(pid, proof)
        out.write("project done\n")
    elif args.action == "escalate":
        hub.set_flag(jid, "helpmee", args.text)
        hub.add_project_change(pid, "note", say("escalated to the owner: " + args.text), job_id=jid)
        out.write("escalated\n")
    else:
        hub.add_project_change(pid, args.kind, say(args.text), job_id=jid, section_key=args.section_key)
        out.write("change posted\n")
    return 0


def _own_job(p, jid):
    if jid not in {j.get("id") for j in p.get("jobs") or []}:
        raise Refused("job %s is not a job of this project" % jid)


def log_change(hub, p, text, job_id=None, kind="note"):
    """One entry in the project's changes, or in the log of a standing board (p["standing"], opsctl/pmcli.py)."""
    if p.get("standing"):
        hub.log_board(p["id"], text, job_id)
    else:
        hub.add_project_change(p["id"], kind, text, job_id=job_id)


def hold_to_limits(hub, p, action, what, flag_job, **does):
    """Refused, with one HELPMEE on flag_job and one change, when the manager needs the owner for this (limits.above)."""
    why = limits.above(p, action, **does)
    if not why:
        return
    open_ = open_helpmees(hub.job(flag_job))
    if why not in open_:
        if not open_:
            hub.set_flag(flag_job, "helpmee", why)
        log_change(hub, p, "manager: %s. Not done: %s" % (why, what), flag_job)
    raise Refused(why + ". The owner has been told; go on with other work")


def open_helpmees(job):
    """The reasons of the job's open HELPMEEs."""
    return [f.get("reason") for f in job.get("flags") or [] if f.get("kind") == "helpmee" and not f.get("cleared_at")]


def refuse_owners_question(hub, p, q, text):
    """Refused when `text` is not the manager's to give as the answer to question q."""
    if str(q.get("text")).startswith(NOT_ACHIEVED):
        raise Refused("only BigBossSteven approves question %s (it ends a job as not achieved): leave it open" % q["id"])
    hold_to_limits(hub, p, "answer", "question " + q["id"], q["job_id"], texts=[q.get("text"), text])
    why = "art direction" if direction.reserved(q.get("text")) else rules.needs_owner(q.get("text"))
    if why:
        raise Refused("question %s is the owner's (%s): leave it open" % (q["id"], why))


def start_fix_job(hub, p, args, flag_job, create, ordered=False):
    """The job create(prompt) makes, within the limits; refused when the hub's cap on manager jobs is reached."""
    prompt = _read(args.prompt_file)
    hold_to_limits(hub, p, "new-job", args.title, flag_job, texts=[args.title, prompt], repos=[args.repo] + args.related_repo,
                   ordered=ordered)
    try:
        return create(prompt)
    except HubError as e:
        if e.status == 429 and isinstance(e.body, dict) and e.body.get("error") == "manager_limit":
            raise Refused("hub manager_limit: 3 manager jobs in 24 h on this %s; escalate instead"
                          % ("board" if p.get("standing") else "project"))
        raise


def _flags(p, section):
    jid = (section.get("job") or {}).get("id")
    return next((j.get("flags") or [] for j in p.get("jobs") or [] if j.get("id") == jid), [])


def _section_priorities(p, sections):
    """Each section's job gets its section's priority: a new section names one, a stored one keeps its own."""
    stored = {s["key"]: s.get("priority") for s in p["sections"]}
    for s in (s for s in sections if isinstance(s, dict)):
        key = s.get("key")
        if "priority" in s or key not in stored:
            priorities.check(s.get("priority"), "the `priority` of section %s" % key)
        elif stored[key] is not None:  # a hub before v3.121 has none
            s["priority"] = stored[key]


def _section_fields(s):
    return tuple(s.get(f) or ([] if f in ("related_repos", "depends_on") else None) for f in SECTION_FIELDS)


def _changed_sections(p, sections):
    """The sections that are new or differ from project p's."""
    old = {s["key"]: _section_fields(s) for s in p["sections"]}
    return [s for s in sections if isinstance(s, dict) and old.get(s.get("key")) != _section_fields(s)]


def _manager_sections_ok(p, sections):
    """The manager changes sections only under AUTO drive, and never a done or active one."""
    if p.get("drive") != "auto":
        raise Refused("the project is in PLAN drive: scope changes are the owner's; escalate instead")
    new = {s.get("key"): s for s in sections if isinstance(s, dict)}
    for s in p["sections"]:
        if s.get("state") not in LOCKED_STATES:
            continue
        if s["key"] not in new:
            raise Refused("section %s is %s and may not be removed" % (s["key"], s["state"]))
        if _section_fields(new[s["key"]]) != _section_fields(s):
            raise Refused("section %s is %s and may not be changed" % (s["key"], s["state"]))


def _question(hub, p, qid):
    """The open question qid on a job of project p; refused when it is not one."""
    for j in p.get("jobs") or []:
        if not j.get("open_questions"):
            continue
        for q in hub.job(j["id"]).get("questions") or []:
            if q.get("id") == qid and q.get("answer") is None:
                return q
    raise Refused("question %s is not an open question on a job of this project" % qid)


def _gh_json(gh, argv):
    rc, outp = gh(argv)
    if rc != 0:
        return None, "gh %s failed: %s" % (" ".join(argv[:2]), " ".join(str(outp).split())[:200])
    try:
        return json.loads(outp), None
    except ValueError:
        return None, "gh %s gave no JSON" % " ".join(argv[:2])


def pr_state(gh, pr):
    """(ci.read of the PR with gh, a ci.Reads, None), or (None, why it cannot be read)."""
    try:
        return gh.pr(pr), None
    except ValueError as e:
        return None, "%s: %s" % (pr, e)


def _pr_item(job, pr, st, err, need_qa):
    """st, err: of pr_state."""
    item = {"job": job["id"], "pr": pr, "ok": False}
    if err:
        item["why"] = err
        return item
    item.update(merged=st["merged"], ci=st["status"], head=st["head"])
    why = [w for w in ("" if st["merged"] else "not merged", "" if st["status"] == "green" else "CI " + st["status"],
                       qa.check(job, pr, st["head"], None) if need_qa else None) if w]
    item.update(ok=not why, why="; ".join(why))
    return item


def _repo_item(gh, repo):
    item = {"repo": repo, "ok": False}
    rc, branch = gh(["repo", "view", repo, "--json", "defaultBranchRef", "-q", ".defaultBranchRef.name"])
    branch = branch.strip() if rc == 0 else ""
    if not branch:
        item["why"] = "default branch unreadable"
        return item
    runs, err = _gh_json(gh, ["run", "list", "-R", repo, "--branch", branch, "--limit", "1",
                              "--json", "conclusion,status,url,workflowName"])
    if err or not isinstance(runs, list):
        item.update(branch=branch, why=err or "gh run list gave no list")
        return item
    if not runs:
        item.update(branch=branch, ci="no CI", ok=True)
        return item
    r = runs[0]
    ok = r.get("status") == "completed" and r.get("conclusion") == "success"
    item.update(branch=branch, ci=r.get("conclusion") or r.get("status"), url=r.get("url"), workflow=r.get("workflowName"),
                ok=ok, why="" if ok else "latest %s run on %s is %s" % (r.get("workflowName"), branch,
                                                                         r.get("conclusion") or r.get("status")))
    return item


def verify(hub, p, env, gh):
    """{ok, prs, repos}: every PR of the project's done section and change jobs merged, CI green and QA Kevin's PASS
    at its merged head where qa.why says so; each project repo's latest default-branch CI run a success. A fast fix
    that is not permanent or undone yet is red, listed as fast_fixes."""
    prs, repos = [], list(p.get("repos") or [])
    for s in p.get("sections") or []:
        for r in [s.get("repo")] + list(s.get("related_repos") or []):
            if r and r not in repos:
                repos.append(r)
    for j in p.get("jobs") or []:
        if j.get("project_role") not in ("section", "change") or j.get("state") != "done":
            continue
        job = hub.job(j["id"])
        urls = job.get("pr_urls") or ([job["pr_url"]] if job.get("pr_url") else [])
        states = {pr: pr_state(gh, pr) for pr in urls}
        need_qa = _qa_why(job, env, p.get("mode") == "managed", gh, {pr: st and st["head"] for pr, (st, _) in states.items()})
        prs += [_pr_item(job, pr, st, err, need_qa) for pr, (st, err) in states.items()]
    items = prs + [_repo_item(gh, r) for r in repos]
    fast = [{k: f.get(k) for k in ("id", "state", "fast_pr", "permanent_pr", "undo_pr")} for f in p.get("fast_fixes") or []
            if f["state"] in ("open", "merged")]
    return {"ok": not fast and all(i["ok"] for i in items), "prs": prs, "repos": items[len(prs):], **({"fast_fixes": fast} if fast else {})}
