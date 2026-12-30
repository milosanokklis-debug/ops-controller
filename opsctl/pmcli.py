"""`opsctl pm ...`: what the project manager (PM) of an AI-managed project or a standing board may do on its own board.

The listener names the board in OPSCTL_BOARD_ID; OPSCTL_JOB_ID is the project's plan job, or on a standing board the job
of the event, and gets the HELPMEEs. Every action needs --why, is held to the board's limits first (opsctl/limits.py) and
is logged as `manager: <action>: <why>` in the project's changes or the board's log (hub contract v3.109).
An owner run is one the listener started for an owner message in this board's chat (hub contract v3.113): only it may reply
and cancel a person's job, and its message is the yes to a priority or a new job. The listener's record of the run says which
event that was (_event); OPSCTL_PM_EVENT only has to agree with it. What this cannot stop: docs/design.md, "owner run".
Exit 0 done, 1 hub error, 2 refused.
"""
import argparse
import json
import os
import re
import sys
import time
from typing import NamedTuple

from opsctl import ci, config, direction, fastfix, limits, owner_path, proc, rules, state
from opsctl.agents import board_id, is_plan, job_prs, pm_questions
from opsctl.claude import RepoError, parse_repo
from opsctl.hub import HubError, seconds
from opsctl.jobcli import _ID, ENDED, Refused, _gh, _Parser, request_restart
from opsctl.projectcli import (CLAIM_PROOF_HELP, CLEARABLE, NOT_ACHIEVED, _limits_list, _read, hold_to_limits, log_change,
                               pr_state, refuse_owners_question, start_fix_job, with_proof)

BOARD_PRIORITY = {"hub-fixes": 1, "agent-improvement": 3}  # where the hub puts a new job by its priority (v3.103)
RETRYABLE = ("failed", "dead")
RUNNING = ("qualifying", "building", "review")
NOT_A_PERSONS = re.compile(r"project:[^:]+:(section|job:pm):|pm:")  # idempotency keys of jobs a plan or a PM started
PREFIX = "PM: "  # starts its devops flags and HELPMEEs; hub v3.109 takes such a HELPMEE on a done job of a standing board
LAST_PROGRESS = 500
_MESSAGE = re.compile(r"message:(\d+)")  # the event of an owner message
OWNER_ONLY = ("reply",)
ASKS_THE_CHAT = OWNER_ONLY + ("cancel", "priority", "new-job", "remember", "forget")  # these differ in an owner run
JOBS_PER_MESSAGE = 5
MAX_REPLY, MAX_MEMORY = 4000, 300  # the hub's limits
NOTE_MAX = 900  # of an escalation: the hub shows the owner 1000 characters of a HELPMEE
TITLE_MAX, WHY_MAX = 200, 2000  # of an efficiency proposal; the hub takes 4000 characters of evidence (v3.114)


def _repo(text):
    """owner/name, as the limits and the hub's jobs have it."""
    try:
        return parse_repo(text)
    except RepoError as e:
        raise argparse.ArgumentTypeError(e)


def parser():
    p = _Parser(prog="opsctl pm", description="the project manager's commands on its own board")
    sub = p.add_subparsers(dest="action", parser_class=_Parser, required=True)

    def action(name, text, job=True):
        c = sub.add_parser(name, help=text)
        if job:
            c.add_argument("--job", required=True, help="a job of this board")
        c.add_argument("--why", required=True, help="what you decided and where that comes from; the owner reads it in the log")
        return c

    s = sub.add_parser("show", help="JSON: the board's jobs with state, waiting time, last progress, flags and CI of open PRs, "
                       "its log, its fast fixes, the chat with the owner, your memory and the results of earlier runs")
    s.add_argument("--job", help="one job in full instead: task, handoff, progress, questions, flags")
    a = action("answer", "answer an open question on a job, or settle an item kept for you")
    a.add_argument("--question", required=True, help="its id; of an event owner:<ref> the ref")
    a.add_argument("--text", required=True)
    a.add_argument("--proof-file", help=CLAIM_PROOF_HELP)
    action("approve", "approve an AUTO job that waits for approval")
    action("priority", "change a job's priority").add_argument("--to", required=True, type=int, choices=range(4),
                                                               help="0 is the most urgent")
    action("move", "move an open job to another board of this lane; a project's plan and section jobs stay").add_argument(
        "--to", required=True, help="the board id: a project's id, or a standing board such as general-work")
    action("cancel", "cancel an open job the owner's message asks you to stop; without one, only a job the plan or a PM started")
    action("retry", "start a failed or dead job again")
    action("restart", "ask the listener to restart the job's agent; it reads --why")
    action("devops", "give the job to Devops with what you found")
    n = action("new-job", "start a fix or change job on this board, once per fault; at most 3 a day, and %d per owner message"
               % JOBS_PER_MESSAGE, job=False)
    n.add_argument("--fault", help="the event key you were started for, e.g. failed:<job id>; not needed for an owner message")
    n.add_argument("--title", required=True)
    n.add_argument("--prompt-file", required=True)
    n.add_argument("--repo", type=_repo)
    n.add_argument("--related-repo", type=_repo, action="append", default=[])
    action("clear-flag", "clear a settled devops or stalled flag").add_argument("--kind", required=True, choices=CLEARABLE)
    r = action("propose", "file one proposal for the cause that slows a job down or fails it again; cause and numbers come from "
               "the listener")
    r.add_argument("--title", required=True)
    r.add_argument("--board", choices=sorted(BOARD_PRIORITY), help="who decides it (default: agent-improvement for a slow job, "
                   "hub-fixes for a repeated failure)")
    d = action("decide", "accept or dismiss an efficiency proposal of this standing board", job=False)
    d.add_argument("--proposal", required=True)
    how = d.add_mutually_exclusive_group(required=True)
    how.add_argument("--accept", action="store_true", help="start its fix job first: new-job --fault proposal:<id>")
    how.add_argument("--dismiss", action="store_true")
    d.add_argument("--fix-job", help="with --accept: the job that fixes it")
    o = action("note", "log what you saw or decided", job=False)
    o.add_argument("--job", help="the job of this board it is about")
    o.add_argument("--proof-file", help=CLAIM_PROOF_HELP)
    f = action("fast-fix-link", "name the PR of a normal job as the permanent PR of a merged fast fix", job=False)
    f.add_argument("--id", required=True, help="the fast fix, from `show`")
    f.add_argument("--pr", required=True, help="a PR of a job of this project, on the repo of the fast fix")
    r = action("reply", "answer the owner's message you were started for", job=False)
    r.add_argument("--text-file", required=True)
    r.add_argument("--goal-file", help="a new project goal you propose; the owner saves it")
    r.add_argument("--limits-file", help='new limits you propose, {"rules": {...}, "notes": [...]}; the owner saves them')
    m = action("remember", "keep something for later runs; from an owner message it is marked as the owner's", job=False)
    m.add_argument("--kind", required=True, choices=("decision", "preference", "open"))
    m.add_argument("--text", required=True, help="at most %d characters" % MAX_MEMORY)
    m.add_argument("--replaces", type=int, metavar="ID", help="the item this one takes the place of")
    action("forget", "drop an item from memory", job=False).add_argument("--id", required=True, type=int)
    e = action("escalate", "raise something to the owner in one complete message; --why says why only he can settle it", job=False)
    e.add_argument("--text", required=True, help="what you need from the owner")
    e.add_argument("--tried", required=True, help="what was tried")
    e.add_argument("--recommend", required=True, help="what you recommend")
    e.add_argument("--question", help="the open question or kept item it raises: the ref of the event owner:<ref>. The owner "
                   "gets it with the button or answer form of its kind")
    e.add_argument("--job", help="the job it is about, needed for a question (default: the job of the event)")
    e.add_argument("--proof-file", help=CLAIM_PROOF_HELP)
    return p


def main(argv, env=None, hub=None, out=None, gh=None, run=None):
    """gh: argv -> (rc, stdout), for the PRs in `show` (default: the gh CLI). run: () -> the listener's record of the PM run
    this process is in, or None (default: _started_run)."""
    env = os.environ if env is None else env
    out = out or sys.stdout
    try:
        return _run(argv, env, hub, out, ci.Reads(gh or _gh), run or (lambda: _started_run(env)))
    except Refused as e:
        out.write("opsctl pm: refused: %s\n" % e)
        return 2
    except HubError as e:
        out.write("opsctl pm: hub said: %s\n" % e)
        return 1


def _run(argv, env, hub, out, gh, run):
    event_id, board = env.get("OPSCTL_JOB_ID") or "", env.get("OPSCTL_BOARD_ID") or ""
    if env.get("OPSCTL_ROLE") != "pm" or not _ID.match(event_id) or not _ID.match(board):
        raise Refused("only for a project manager the listener started (OPSCTL_ROLE, OPSCTL_JOB_ID, OPSCTL_BOARD_ID)")
    args = parser().parse_args(list(argv))
    if args.action != "show" and not args.why.strip():
        raise Refused("--why may not be empty")
    record = run() if args.action in ASKS_THE_CHAT or args.action == "escalate" else None
    if args.action == "escalate":
        _may_escalate(args, env, record)
    event = _event(env, record) if args.action in ASKS_THE_CHAT else None
    if hub is None:
        from opsctl.hub import CliHub
        hub = CliHub(cli=config.hub_cli(), env=dict(env))
    if args.action == "show":
        shown = _own_job(hub, board, args.job) if args.job else _board(hub, board, env, gh)
        out.write(json.dumps(shown, indent=1, sort_keys=True) + "\n")
        return 0
    seq = _owner_message(hub, board, event) if event else None
    if args.action in OWNER_ONLY and seq is None:
        raise Refused("only in a run the owner's message started, on a hub that has the chat (v3.113)")
    job = _own_job(hub, board, getattr(args, "job", None) or event_id)
    p = _project(hub, job) if job.get("project_id") else _standing(job if job["id"] == event_id else hub.job(event_id) or {}, board)
    entry = lambda detail="": "manager: %s: %s%s" % (args.action, args.why.strip(), " (%s)" % detail if detail else "")
    ACTIONS[args.action](Act(hub, p, job, event_id, args, env, out, entry, seq))
    return 0


class Act(NamedTuple):
    """One action: p is the board as limits.above reads it, job the job it is about, event_id where a HELPMEE goes,
    seq the owner message of an owner run (None: an event run, or an action that does not ask)."""
    hub: object
    p: dict
    job: dict
    event_id: str
    args: object
    env: dict
    out: object
    entry: object
    seq: int

    def held(self, **does):
        hold_to_limits(self.hub, self.p, self.args.action, "job " + self.job["id"], self.event_id,
                       ordered=self.seq is not None, **does)

    def log(self, text, job_id=None, kind="note"):
        log_change(self.hub, self.p, text, job_id or self.job["id"], kind=kind)


def _started_run(env):
    """The listener's record of the PM run this process is in, None without one. The run is the topmost process above this one
    that was started as a PM: what a run starts itself is below it. Its own start environment names the state dir; without
    /proc only env can."""
    found = None
    for pid in proc.ancestors():
        started = proc.start_env(pid)
        if started is None:
            found = state.pm_run(config.state_dir(env), pid) or found
        elif started.get("OPSCTL_ROLE") == "pm":
            found = state.pm_run(config.state_dir(started), pid)
    return found


def _event(env, record):
    """The event this run was started for, from the listener's record of it. Without a record no run is an owner run."""
    event = env.get("OPSCTL_PM_EVENT") or ""
    if record is None:
        if _MESSAGE.fullmatch(event):
            raise Refused("this is not a run the listener started for an owner's message")
        return event
    if (event, env["OPSCTL_BOARD_ID"], env["OPSCTL_JOB_ID"]) != (
            str(record.get("key")).partition(":")[2], record.get("board"), record.get("job_id")):
        raise Refused("OPSCTL_PM_EVENT, OPSCTL_BOARD_ID and OPSCTL_JOB_ID are not those the listener started this run with")
    return event


def _owner_message(hub, board, event):
    """The seq of the owner message that started this run, None in an event run and on a hub without the chat."""
    m = _MESSAGE.fullmatch(event)
    if not m:
        return None
    try:
        chat = hub.board_chat(board)
    except HubError as e:
        if e.status == 404:
            return None
        raise
    seq = int(m[1])
    if not any(e["seq"] == seq and e["kind"] == "message" for e in chat["messages"]):
        raise Refused("%s is not an owner's message in the chat of this board" % event)
    return seq


def _own_job(hub, board, jid):
    job = hub.job(jid)
    if not job or board_id(job) != board:
        raise Refused("job %s is not a job of this board" % jid)
    return job


def _project(hub, job):
    p = hub.get_project(job["project_id"])
    if p.get("mode") != "managed":
        raise Refused("project %s is not AI-managed: it has no project manager" % job["project_id"])
    return p


def _standing(event, board):
    """A standing board has no stored limits: the defaults hold, and only the repos of the event's job are its own."""
    return {"id": board, "standing": True, "mode": "managed", "limits": None, "lane": event.get("lane"), "repos": _repos(event)}


def _repos(job):
    return [r for r in [job.get("repo")] + list(job.get("related_repos") or []) if r]


def _may_escalate(args, env, record):
    if record is None:
        raise Refused("this is not a run the listener started: only the board's project manager reaches the owner")
    event = _event(env, record)
    for part in ("text", "tried", "recommend"):
        if not getattr(args, part).strip():
            raise Refused("--%s may not be empty" % part)
    if event.startswith("owner:") and not args.question:
        raise Refused("name what you raise: --question %s" % event.partition(":")[2])


def _item(a):
    """What --question names, as owner_path.raise_to_owner takes it: a question that waits for the PM, or an item kept on this
    device. None when it is neither."""
    ref = a.args.question
    kept = owner_path.items(config.state_dir(a.env)).get(ref)
    if kept:
        return kept if kept["job"] == a.job["id"] else None
    q = next((q for q in a.job.get("questions") or [] if q.get("id") == ref and q.get("answer") is None), None)
    waits = q and owner_path.marked(q)
    return {"job": a.job["id"], "question": ref, "kind": waits[0], "text": waits[1]} if waits else None


def _refuse_owners_item(a, item):
    """As strict as refuse_owners_question, but the owner is not told here: he hears of the item once, when it is raised."""
    text = item["text"]
    why = (item["kind"] if item["kind"] in owner_path.OWNER_ONLY else "it ends a job as not achieved" if text.startswith(NOT_ACHIEVED)
           else "art direction" if direction.reserved(text)
           else rules.needs_owner(text) or rules.needs_login(text) or limits.above(a.p, "answer", texts=[text, a.args.text]))
    if why:
        raise Refused("only the owner decides this (%s): opsctl pm escalate --job %s --question %s" % (why, a.job["id"], a.args.question))


def _answer(a):
    item = _item(a)
    if item:
        _refuse_owners_item(a, item)
    if item and not item.get("question"):
        return _settle(a, item)
    q = next((q for q in a.job.get("questions") or [] if q.get("id") == a.args.question and q.get("answer") is None), None)
    if q is None:
        raise Refused("question %s is not an open question on job %s" % (a.args.question, a.job["id"]))
    if is_plan(a.job) and q.get("audience") == "owner" and q not in pm_questions(a.job):
        raise Refused("question %s is the owner's (a PLAN job): leave it open" % q["id"])
    say = with_proof(lambda t: a.entry("question %s on job %s: %s" % (q["id"], a.job["id"], t)), a.args)
    if not item:
        refuse_owners_question(a.hub, a.p, q, a.args.text)
    a.hub.answer(q["id"], a.args.text)
    a.log(say(a.args.text))
    a.out.write("answered\n")


def _settle(a, item):
    """An item kept on this device has no question to answer: the job reads the PM's words in its progress and goes on."""
    ref, jid = a.args.question, a.job["id"]
    say = with_proof(lambda t: a.entry("item %s on job %s: %s" % (ref, jid, t)), a.args)
    told = "settled"
    try:
        a.hub.progress(jid, PREFIX + a.args.text)
    except HubError as e:
        if e.status != 409:
            raise
        told = "settled; no agent holds the job, so your words are only in the board's log"
    owner_path.drop(config.state_dir(a.env), ref)
    a.log(say(a.args.text))
    a.out.write(told + "\n")


def _approve(a):
    if is_plan(a.job):
        raise Refused("job %s is a PLAN job: only the owner approves it" % a.job["id"])
    a.held(texts=[a.job.get(k) for k in ("title", "prompt", "handoff")], repos=_repos(a.job))
    a.hub.approve_job(a.job["id"])
    a.log(a.entry("job " + a.job["id"]))
    a.out.write("approved\n")


def _priority(a):
    a.held()
    a.hub.set_priority(a.job["id"], a.args.to)
    a.log(a.entry("job %s to %d" % (a.job["id"], a.args.to)))
    a.out.write("priority %d\n" % a.args.to)


def _move(a):
    a.held()
    a.hub.move_job(a.job["id"], a.args.to)
    # without the job's id: a standing board's log takes only its own jobs, and this one has left
    log_change(a.hub, a.p, a.entry("job %s to %s" % (a.job["id"], a.args.to)))
    a.out.write("moved\n")


def _cancel(a):
    """In a run the owner's message started, any job but the plan job; in an event run only one the plan or a PM started.
    The limit holds in both."""
    jid = a.job["id"]
    if a.job.get("state") in ENDED:
        raise Refused("job %s is already %s" % (jid, a.job["state"]))
    if a.seq is None:
        if not NOT_A_PERSONS.match(a.job.get("idempotency_key") or ""):
            raise Refused("job %s was not started by the plan or a PM, so only the owner cancels it: escalate" % jid)
    elif a.job.get("project_role") == "plan":
        raise Refused("job %s is the project's plan job: it is never cancelled" % jid)
    a.held()
    a.hub.cancel_job(jid, PREFIX + a.args.why)
    a.log(a.entry("job " + jid))
    a.out.write("cancelled\n")


def _retry(a):
    if a.job.get("state") not in RETRYABLE:
        raise Refused("job %s is %s; only a failed or dead job is retried" % (a.job["id"], a.job.get("state")))
    a.held()
    a.hub.retry_job(a.job["id"], a.args.why)
    a.log(a.entry("job " + a.job["id"]))
    a.out.write("retried\n")


def _restart(a):
    if a.job.get("state") not in RUNNING:
        raise Refused("job %s is %s: no agent of it runs, so there is nothing to restart" % (a.job["id"], a.job.get("state")))
    a.held(texts=[a.args.why])
    request_restart(a.hub, a.job["id"], "pm", a.args.why, a.env, a.out)
    a.log(a.entry("job " + a.job["id"]))


def _devops(a):
    reason = PREFIX + a.args.why
    if any(f.get("kind") == "devops" and not f.get("cleared_at") for f in a.job.get("flags") or []):
        a.hub.progress(a.job["id"], reason)
        a.out.write("the devops flag was already set: your finding is in the job's progress for Devops\n")
    else:
        a.hub.set_flag(a.job["id"], "devops", reason)
        a.out.write("flag devops set\n")
    a.log(a.entry("job " + a.job["id"]))


def _new_job(a):
    x = a.args
    if a.seq is None and not x.fault:
        raise Refused("--fault is required: the event key you were started for")
    fault = x.fault if a.seq is None else "message:%d" % a.seq
    if a.p.get("standing"):
        create = lambda prompt, key: _start_on_standing_board(a.hub, a.p, x, prompt, key)
    else:
        create = lambda prompt, key: a.hub.create_project_job(a.p["id"], x.title, prompt, key, repo=x.repo,
                                                              related_repos=x.related_repo)
    if a.seq is None:
        key = "pm:%s:%s" % (a.p["id"], x.fault) if a.p.get("standing") else "pm:" + x.fault
        start = lambda prompt: create(prompt, key)
    else:
        start = lambda prompt: _start_ordered(a, prompt, create)
    j = start_fix_job(a.hub, a.p, x, a.event_id, start, ordered=a.seq is not None)
    a.log(a.entry("job %s for %s: %s" % (j["id"], fault, x.title)), j["id"], kind="job")
    a.out.write("job %s\n" % j["id"])


def _same_work(p, job, args):
    """Without --repo it is the board's first repo; a board without one takes the repo the hub gave the job."""
    repo = args.repo or next(iter(p.get("repos") or []), "")
    return job["title"] == args.title and (not repo or repo.lower() == (job.get("repo") or "").lower())


def _start_ordered(a, prompt, create):
    """A job the owner's message asks for. The hub gives back the job a key already has: one with this title and repo is
    the same work, asked for again; any other is another job, on the next key."""
    for n in range(1, JOBS_PER_MESSAGE + 1):
        j = create(prompt, "chat:%s:%d:%d" % (a.p["id"], a.seq, n))
        if _same_work(a.p, j, a.args):
            return j
    raise Refused("message %d already started %d new jobs, the most one message can" % (a.seq, JOBS_PER_MESSAGE))


def _start_on_standing_board(hub, p, args, prompt, key):
    body = {"flow": "v3", "lane": p["lane"], "path": ".", "title": args.title, "prompt": prompt,
            "priority": BOARD_PRIORITY.get(p["id"], 2), "idempotency_key": key}
    repo = args.repo or next(iter(p["repos"]), None)
    body.update({k: v for k, v in (("repo", repo), ("related_repos", args.related_repo)) if v})
    j = hub.create_job(body)
    ours = key.startswith("pm:") or _same_work(p, j, args)
    return hub.submit_job(j["id"]) if j.get("state") == "draft" and ours else j


def _clear_flag(a):
    a.held()
    a.hub.clear_flag(a.job["id"], a.args.kind)
    a.log(a.entry("%s on job %s" % (a.args.kind, a.job["id"])))
    a.out.write("cleared\n")


def _listener(env):
    return state.load(config.state_dir(env)).get("listener") or {}


def _propose(a):
    """The signal of the event this run is for, else the job's newest one."""
    listener, jid = _listener(a.env), a.job["id"]
    found = {k: s for k, s in ((listener.get("efficiency") or {}).get("signals") or {}).items() if s["job_id"] == jid}
    if not found:
        raise Refused("no slow or repeat signal is saved for job %s: there are no numbers to propose from" % jid)
    running = next((r.get("key") for r in (listener.get("aux") or {}).values() if r.get("board") == a.env["OPSCTL_BOARD_ID"]), None)
    s = found.get(running) or max(found.values(), key=lambda s: s["at"])
    board = a.args.board or ("hub-fixes" if s["cause"].startswith("repeat:") else "agent-improvement")
    why = "\nCause found by the project manager: " + a.args.why.strip()[:WHY_MAX]
    p = a.hub.propose_efficiency({
        "cause": s["cause"], "board_id": board, "title": a.args.title[:TITLE_MAX], "job_id": jid,
        "evidence": s["evidence"] + why, "excess_minutes": s["minutes"], "excess_usd": s["usd"]})
    did = "filed" if p["created"] else "evidence added" if p["added"] else "already has this job"
    a.log(a.entry("proposal %s on %s, %s" % (p["id"], p["board_id"], did)))
    a.out.write("proposal %s on %s (%s): %s\n" % (p["id"], p["board_id"], p["state"], did))


def _decide(a):
    x, board = a.args, a.env["OPSCTL_BOARD_ID"]
    if not a.p.get("standing") or ((_listener(a.env).get("efficiency") or {}).get("proposals") or {}).get(x.proposal) != board:
        raise Refused("proposal %s is not an open proposal of this board: only the project manager of its board decides it" % x.proposal)
    if x.accept != bool(x.fix_job):
        raise Refused("--accept needs --fix-job, --dismiss takes none")
    a.hub.decide_efficiency(x.proposal, {"decision": "accept", "fix_job_id": x.fix_job, "reason": x.why} if x.accept
                            else {"decision": "dismiss", "reason": x.why})
    a.log(a.entry("proposal %s %s" % (x.proposal, "accepted, fix job " + x.fix_job if x.accept else "dismissed")))
    a.out.write("decided\n")


def _note(a):
    a.args.text = a.args.why
    a.log(with_proof(lambda _: a.entry("job " + a.args.job if a.args.job else ""), a.args)(a.args.text))
    a.out.write("logged\n")


def _fast_fix_link(a):
    if a.p.get("standing") or "fast_fixes" not in a.p:
        raise Refused("this board has no fast fixes (they need an AI-managed project and hub %s)" % fastfix.HUB)
    f, pr = fastfix.record(a.p, a.args.id), a.args.pr
    if f["undo_pr"]:
        raise Refused("fast fix %s is being undone: %s" % (f["id"], f["undo_pr"]))
    if not any(pr in job_prs(j, [f["repo"].lower()]) for js in a.hub.board(a.p["id"])["jobs"].values() for j in js):
        raise Refused("%s is not a PR of a job on this board in %s, the repo of the fast fix" % (pr, f["repo"]))
    a.hub.set_fast_fix(f["id"], {"permanent_pr": pr})
    a.log(a.entry("fast fix %s: %s" % (f["id"], pr)))
    a.out.write("linked\n")


def _text(text, most):
    if not text.strip() or len(text) > most:
        raise Refused("the text must have 1 to %d characters, it has %d" % (most, len(text)))
    return text.strip()


def _reply(a):
    x, proposal = a.args, {}
    text = _text(_read(x.text_file), MAX_REPLY)
    if x.goal_file:
        proposal["goal"] = _read(x.goal_file).strip()
    if x.limits_file:
        proposal["limits"] = _limits_list(x.limits_file, a.env)
    if proposal and a.p.get("standing"):
        raise Refused("a standing board has no goal and no limits of its own")
    a.hub.reply_board(a.p["id"], a.seq, text, proposal or None)
    a.log(a.entry("message:%d" % a.seq))
    a.out.write("replied\n")


def _keep_the_owners(a, item):
    """Only a run the owner started changes what the owner said."""
    if a.seq is None and any(m["id"] == item and m["message_seq"] for m in a.hub.board_chat(a.p["id"])["memory"]):
        raise Refused("item %d is the owner's: only a run the owner's message started may change it" % item)


def _remember(a):
    x, text = a.args, _text(a.args.text, MAX_MEMORY)
    if x.replaces is not None:
        _keep_the_owners(a, x.replaces)
    try:
        m = a.hub.remember_on_board(a.p["id"], x.kind, text, a.seq, x.replaces)
    except HubError as e:
        if isinstance(e.body, dict) and e.body.get("error") == "memory_full":
            raise Refused("the memory is full: replace an item (--replaces) or forget one")
        raise
    a.log(a.entry("%s, item %s: %s" % (x.kind, m["id"], m["text"])))
    a.out.write("item %s\n" % m["id"])


def _forget(a):
    _keep_the_owners(a, a.args.id)
    m = a.hub.forget_on_board(a.p["id"], a.args.id)
    a.log(a.entry("item %s: %s" % (m["id"], m["text"])))
    a.out.write("forgotten\n")


def _escalate(a):
    x, jid, sd = a.args, a.job["id"], config.state_dir(a.env)
    say = with_proof(a.entry, x)
    note = "%s\nWhy: %s\nTried: %s\nRecommendation: %s" % tuple(t.strip() for t in (x.text, x.why, x.tried, x.recommend))
    if len(note) > NOTE_MAX:
        raise Refused("your message has %d characters and the owner sees %d: shorten it" % (len(note), NOTE_MAX))
    item = _item(a) if x.question else {"job": jid, "kind": "helpmee", "text": ""}
    if item is None:
        raise Refused("%s is not open for you on job %s; name its job with --job" % (x.question, jid))
    raised = owner_path.raise_to_owner(a.hub, item, note)
    if not raised:
        owner_path.keep_note(sd, item, note, x.question)
    elif x.question:
        owner_path.drop(sd, x.question)
    a.log(say("%s; tried: %s; recommended: %s" % (x.text, x.tried, x.recommend)))
    a.out.write("escalated\n" if raised else "another HELPMEE is open on job %s: yours is kept and sent when that one is cleared\n" % jid)


ACTIONS = {"answer": _answer, "approve": _approve, "priority": _priority, "move": _move, "cancel": _cancel,
           "retry": _retry, "restart": _restart, "devops": _devops, "new-job": _new_job, "clear-flag": _clear_flag,
           "propose": _propose, "decide": _decide, "note": _note,
           "fast-fix-link": _fast_fix_link, "escalate": _escalate, "reply": _reply,
           "remember": _remember, "forget": _forget}


def _board(hub, board, env, gh):
    view = hub.board(board)
    seen = _listener(env).get("progress") or {}
    jobs = [_shown(j, (seen.get(j["id"]) or {}).get("entries") or [], gh) for js in view["jobs"].values() for j in js]
    try:
        chat = hub.board_chat(board)
    except HubError:  # a hub without the chat, or one that failed: the rest is still worth showing
        chat = {}
    return {"board": view["board"], "jobs": jobs, "log": view.get("log") or [], "chat": chat.get("messages"),
            "memory": chat.get("memory"), "results": chat.get("results"),
            "fast_fixes": view.get("fast_fixes") or []}


def _shown(j, progress, gh):
    """The board's row of a job; last_progress is what the listener has seen, so it costs no hub read."""
    since = seconds(j.get("state_since"))
    prs = j.get("pr_urls") or ([j["pr_url"]] if j.get("pr_url") else [])
    return {**{k: j.get(k) for k in ("id", "title", "repo", "state", "priority", "project_role", "flags", "open_questions",
                                     "state_since")},
            "waiting_min": None if since is None else int((time.time() - since) // 60),
            "last_progress": {"at": progress[-1].get("at"), "text": str(progress[-1].get("text"))[:LAST_PROGRESS]} if progress else None,
            "prs": [{"pr": pr} if j.get("state") in ENDED else _pr(gh, pr) for pr in prs]}


def _pr(gh, pr):
    st, err = pr_state(gh, pr)
    if err:
        return {"pr": pr, "error": err}
    return {"pr": pr, "merged": st["merged"], "ci": st["status"], "failing": [c["name"] for c in st["failing"]]}
