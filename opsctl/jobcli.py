"""`opsctl job ...`: the hub calls a per-event agent may make, scoped to the job and role the listener gave it.

The listener sets OPSCTL_JOB_ID and OPSCTL_ROLE in the agent's env. Every command acts on that job only, and each
role gets only the calls its stage needs (ROLE_CMDS). This is a guard rail, not a sandbox: the agents run with
bypassPermissions. Exit 0 done, 1 hub error, 2 refused (nothing was sent).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

from opsctl.hub import HubError

ROLE_CMDS = {
    "builder": {"show", "progress", "ask", "review", "done", "flag set devops"},
    "qualifier": {"show", "progress", "ask", "qualify"},
    "steven": {"show", "progress", "helpmee", "answer"},
    "devops": {"show", "progress", "restart", "flag set helpmee", "flag set devops", "flag clear stalled",
               "flag clear devops"},
}
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MAX_RELATED = 5
ASK_AUDIENCE = {"builder": "steven", "qualifier": "owner"}


class Refused(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refused(message)


def parser():
    p = _Parser(prog="opsctl job", description="hub calls for the agent's own job")
    job = _Parser(add_help=False)
    job.add_argument("--job", help="the job id (must be $OPSCTL_JOB_ID)")
    p.set_defaults(job=None)
    sub = p.add_subparsers(dest="action", parser_class=lambda **kw: _Parser(parents=[job], **kw))
    sub.add_parser("show", help="the job as JSON: state, handoff, questions, flags, progress")
    g = sub.add_parser("progress", help="add a progress entry")
    g.add_argument("--text", required=True)
    for k in ("issue-url", "pr-url", "branch", "session-ref"):
        g.add_argument("--" + k)
    g.add_argument("--step", type=int)
    g.add_argument("--of", type=int)
    sub.add_parser("ask", help="ask a question (builder: BigBossSteven; qualifier: the owner)").add_argument(
        "--text", required=True)
    sub.add_parser("helpmee", help="steven: ask the owner (HELPMEE)").add_argument("--text", required=True)
    a = sub.add_parser("answer", help="steven: answer a steven question of this job")
    a.add_argument("--question", required=True)
    a.add_argument("--text", required=True)
    q = sub.add_parser("qualify", help="qualifier: store the handoff and brief")
    q.add_argument("--handoff-file", required=True)
    q.add_argument("--brief", required=True)
    q.add_argument("--tier", required=True, choices=["opus", "sonnet"])
    q.add_argument("--reasoning", required=True)
    q.add_argument("--related-repo", action="append", default=[], dest="related",
                   help="owner/name of another repo the job changes (repeat, at most %d)" % MAX_RELATED)
    sub.add_parser("review", help="builder: the PR is open (one --pr per repo changed)").add_argument(
        "--pr", required=True, action="append")
    sub.add_parser("done", help="builder: every PR is merged; the job is done").add_argument(
        "--pr", required=True, action="append")
    f = sub.add_parser("flag", help="set or clear a flag on this job")
    f.add_argument("op", choices=["set", "clear"])
    f.add_argument("--kind", required=True, choices=["stalled", "question", "helpmee", "devops"])
    f.add_argument("--reason")
    sub.add_parser("restart", help="devops: ask the listener to restart the Builder").add_argument("--note", default="")
    return p


def _find(hub, jid):
    for j in hub.jobs() or []:
        if isinstance(j, dict) and str(j.get("id")) == jid:
            return j
    return None


def _gh(argv):
    try:
        p = subprocess.run(["gh"] + list(argv), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)
    return p.returncode, p.stdout


def main(argv, env=None, hub=None, out=None, gh=None):
    """gh: argv -> (rc, stdout), for the PR checks (default: the gh CLI)."""
    env = os.environ if env is None else env
    out = out or sys.stdout
    try:
        return _run(argv, env, hub, out, gh or _gh)
    except Refused as e:
        out.write("opsctl job: refused: %s\n" % e)
        return 2
    except HubError as e:
        out.write("opsctl job: hub said: %s\n" % e)
        return 1


def _run(argv, env, hub, out, gh):
    jid, role = env.get("OPSCTL_JOB_ID"), env.get("OPSCTL_ROLE")
    if not jid or role not in ROLE_CMDS:
        raise Refused("only for agents the listener started (OPSCTL_JOB_ID and OPSCTL_ROLE unset)")
    if not _ID.match(jid):
        raise Refused("bad job id in OPSCTL_JOB_ID")
    args = parser().parse_args(list(argv))
    if not args.action:
        raise Refused("no command")
    if args.job is not None and args.job != jid:
        raise Refused("this session works on job %s only" % jid)
    key = args.action + (" %s %s" % (args.op, args.kind) if args.action == "flag" else "")
    if key not in ROLE_CMDS[role]:
        raise Refused("%s may not run `%s`" % (role, key))
    if args.action == "flag" and args.op == "set" and not args.reason:
        raise Refused("flag set needs --reason")
    if hub is None:
        from opsctl import config
        from opsctl.hub import CliHub
        hub = CliHub(cli=config.hub_cli(), env=dict(env))
    args.gh = gh
    return ACTIONS[args.action](hub, jid, role, args, env, out)


def _show(hub, jid, role, args, env, out):
    j = _find(hub, jid)
    if j is None:
        out.write("opsctl job: job %s not found in this device's lane\n" % jid)
        return 1
    out.write(json.dumps(j, indent=1, sort_keys=True) + "\n")
    return 0


def _progress(hub, jid, role, args, env, out):
    for kind, v in (("pr_url", args.pr_url), ("branch", args.branch), ("session_ref", args.session_ref)):
        _valid(kind, v)
    hub.progress(jid, args.text, issue_url=args.issue_url, pr_url=args.pr_url, branch=args.branch,
                 session_ref=args.session_ref, step=args.step, of=args.of)
    out.write("progress posted\n")
    return 0


def _ask(hub, jid, role, args, env, out):
    if hub.ask(jid, args.text, audience=ASK_AUDIENCE[role]) is False:
        out.write("opsctl job: the hub refused the question\n")
        return 1
    out.write("asked; end your turn now, you are resumed with the answer\n")
    return 0


def _helpmee(hub, jid, role, args, env, out):
    if hub.ask(jid, args.text, audience="owner") is False:
        out.write("opsctl job: the hub refused the HELPMEE\n")
        return 1
    out.write("HELPMEE raised\n")
    return 0


def _answer(hub, jid, role, args, env, out):
    j = _find(hub, jid) or {}
    q = next((q for q in j.get("questions") or [] if str(q.get("id")) == args.question), None)
    if q is None or q.get("audience") != "steven" or q.get("answer") is not None:
        raise Refused("question %s is not an open steven question of job %s" % (args.question, jid))
    hub.answer(args.question, args.text)
    out.write("answered\n")
    return 0


def _qualify(hub, jid, role, args, env, out):
    try:
        with open(args.handoff_file) as f:
            handoff = f.read()
    except OSError as e:
        raise Refused("cannot read the handoff file: %s" % e)
    if not handoff.strip():
        raise Refused("the handoff file is empty")
    related = _related(args.related, env)
    kw = dict(handoff=handoff, brief=args.brief, agent="builder", tier=args.tier,
              reasoning=" ".join(args.reasoning.split()))
    try:
        hub.qualify(jid, related_repos=related or None, **kw)
    except HubError as e:
        if not related or e.status != 422:
            raise
        hub.qualify(jid, **kw)  # a hub before multi-repo jobs: the handoff still names them
        out.write("opsctl job: this hub does not take related_repos yet; the job is single-repo (name the related "
                  "repos in the handoff)\n")
    out.write("qualified; the job waits for the owner's approval\n")
    return 0


def _owner(env):
    try:
        from opsctl import settings
        return settings.load(env)["github"]["default"]
    except Exception:  # no settings: bare names stay refused
        return None


def _related(names, env):
    from opsctl import claude
    if len(names) > MAX_RELATED:
        raise Refused("at most %d related repos" % MAX_RELATED)
    out = []
    for n in names:
        try:
            r = claude.parse_repo(n, owner=_owner(env))
        except claude.RepoError as e:
            raise Refused(str(e))
        if r not in out:
            out.append(r)
    return out


def _pr_repo(url):
    return "/".join(url.split("/")[3:5]).lower()


def _prs(hub, jid, args, env):
    """The --pr urls, checked; with two or more, each must be on one of the job's repos."""
    prs = []
    for p in args.pr:
        if _valid("pr_url", p) not in prs:
            prs.append(p)
    if len(prs) > 1:
        from opsctl import claude
        j = _find(hub, jid)
        if j is None:
            raise Refused("job %s not found in this device's lane" % jid)
        try:
            repos = claude.job_repos(j, owner=_owner(env))
        except claude.RepoError as e:
            raise Refused("the job's repos: %s" % e)
        bad = [p for p in prs if _pr_repo(p) not in repos]
        if bad:
            raise Refused("PR(s) not on the job's repos (%s): %s" % (", ".join(repos), " ".join(bad)))
    return prs


def _all_prs(hub, jid, prs, text, out):
    """A progress entry naming every PR (pr_urls); a hub without the field (422) gets them in the text. Best effort:
    the report or complete that follows or came first is what moves the job."""
    try:
        try:
            hub.progress(jid, text, pr_urls=prs)
        except HubError as e:
            if e.status != 422:
                raise
            hub.progress(jid, "%s: %s" % (text, " ".join(prs)))
    except HubError as e:
        out.write("opsctl job: the PR list was not posted (hub said: %s)\n" % e)


def _valid(kind, v):
    from opsctl.agents import CHECK
    if v is not None and not CHECK[kind](v):
        raise Refused("not a valid %s: %r" % (kind, v[:80]))
    return v


def _review(hub, jid, role, args, env, out):
    prs = _prs(hub, jid, args, env)
    if hub.report(jid, "PR open: %s" % " ".join(prs), state="review", pr_url=prs[0]) is False:
        out.write("opsctl job: the hub refused the review state\n")
        return 1
    if len(prs) > 1:
        _all_prs(hub, jid, prs, "PRs open", out)
    out.write("job in review\n")
    return 0


def _done(hub, jid, role, args, env, out):
    prs = _prs(hub, jid, args, env)
    if len(prs) > 1:  # one PR: the builder merged it itself; several: every one must be merged
        open_ = []
        for p in prs:
            rc, st = args.gh(["pr", "view", p, "--json", "state", "-q", ".state"])
            if rc != 0 or st.strip() != "MERGED":
                open_.append("%s (%s)" % (p, st.strip()[:40] if rc == 0 else "gh failed"))
        if open_:
            out.write("opsctl job: not done; not merged: %s\n" % ", ".join(open_))
            try:
                hub.progress(jid, "not merged yet: %s" % ", ".join(open_))
            except HubError:
                pass
            return 1
        _all_prs(hub, jid, prs, "all PRs merged", out)
    if hub.complete(jid, "done", pr_url=prs[0]) is False:
        out.write("opsctl job: the hub refused done; the job is not finished\n")
        return 1
    out.write("job done\n")
    return 0


def _flag(hub, jid, role, args, env, out):
    if args.op == "set":
        hub.set_flag(jid, args.kind, args.reason)
    else:
        hub.clear_flag(jid, args.kind)
    out.write("flag %s %s\n" % (args.kind, "set" if args.op == "set" else "cleared"))
    return 0


def _restart(hub, jid, role, args, env, out):
    sd = env.get("OPSCTL_STATE_DIR")
    if not sd:
        raise Refused("OPSCTL_STATE_DIR is unset")
    d = os.path.join(sd, "requests")
    os.makedirs(d, mode=0o700, exist_ok=True)
    tmp = os.path.join(d, ".%s.json" % jid)
    with open(tmp, "w") as f:
        json.dump({"job_id": jid, "note": args.note[:2000], "at": time.time(), "by": role}, f)
    os.replace(tmp, os.path.join(d, "%s.json" % jid))
    try:
        hub.progress(jid, "devops: restart requested%s" % (": " + args.note if args.note else ""))
    except HubError as e:  # the request file is what the listener acts on
        out.write("opsctl job: restart logged locally only (hub said: %s)\n" % e)
    out.write("restart requested; the listener relaunches the Builder\n")
    return 0


ACTIONS = {"show": _show, "progress": _progress, "ask": _ask, "helpmee": _helpmee, "answer": _answer,
           "qualify": _qualify, "review": _review, "done": _done, "flag": _flag, "restart": _restart}
