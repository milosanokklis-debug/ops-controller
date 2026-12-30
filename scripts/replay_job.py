#!/usr/bin/env python3
"""Build one past job again with its agent's role table entry, cut off from the real hub, GitHub and the owner.

    python3 scripts/replay_job.py --handoff handoff.md --commit <the PR's parent commit> --agent ops-builder \\
        --tier sonnet --mode light --out result.json

`origin` is a bare repo in the replay's folder that holds only that commit's history; `gh`, `ops-hub` and `opsctl` on
PATH are stand-ins from the same folder (opsctl is this checkout's own, talking to the stand-in hub); git may use no
transport but local files; the environment holds no token and a made-up job id. Claude itself runs on this user's login.
The result is JSON: scripts/verify.sh's exit code on what the session left, tokens, turns, minutes, cost, refused
commands and the hub steps the session reported. The folder (--root) keeps the run log, the diff and every gh call.
"""
import argparse
import fcntl
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import uuid

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE_ENV = ("HOME", "PATH", "USER", "LOGNAME", "SHELL", "LANG", "TERM", "TZ")
SESSION_LIMIT = 2 * 3600
VERIFY_LIMIT = 3600
ROOT_MAX = 35  # a Unix socket path holds 107 bytes: https://man7.org/linux/man-pages/man7/unix.7.html


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _hub_step(body):
    if body.get("step"):
        return "step %s of %s" % (body["step"], body.get("of"))
    if body.get("pr_url"):
        return "PR opened"
    if body.get("issue_url"):
        return "issue opened"
    text = body.get("text", "")
    if text.startswith("qa: request"):
        return "qa requested"
    return "gate recorded" if text.startswith("gate: ") else None


def fake_hub(state, args):
    """(status, body) of `ops-hub call METHOD PATH [JSON]` for the one job there is."""
    job = state["job"]
    method, path = args[1], args[2].partition("?")[0]
    body = json.loads(args[3]) if len(args) > 3 else {}
    call = "%s %s" % (method, path.replace(job["id"], "ID"))
    step = None
    if call == "GET /jobs/ID":
        return 200, job
    if call == "GET /jobs/ID/proofs":
        return 200, {"proofs": state["proofs"]}
    if call in ("GET /jobs", "GET /jobs/history"):
        return 200, []
    if call == "GET /settings":
        return 200, {}
    if call == "POST /queue/ID/progress":
        job["progress"].append(dict(body, id="p%d" % len(job["progress"]), at=_now(), actor="device:replay"))
        job.update({k: v for k, v in body.items() if k in ("pr_url", "pr_urls", "branch", "session_ref")})
        step = _hub_step(body)
    elif call == "POST /queue/ID/report":
        job.update(note=body["note"], state=body.get("state", job["state"]), pr_url=body.get("pr_url", job.get("pr_url")))
        step = body.get("state")
    elif call == "POST /queue/ID/mode":
        job["mode"] = body["mode"]
        step = "mode " + body["mode"]
    elif call == "POST /queue/ID/ask":
        job["questions"].append({"id": "q%d" % len(job["questions"]), "text": body["text"], "answer": None})
        step = "question asked"
    elif call == "POST /jobs/ID/flags":
        job["flags"].append(dict(body, at=_now()))
        step = "flag " + body["kind"]
    elif call == "POST /jobs/ID/proofs":
        state["proofs"].append(dict(body, id="pf%d" % len(state["proofs"]), job_id=job["id"], created_at=_now()))
        return 200, state["proofs"][-1]
    else:
        return 404, {"error": "not_found"}
    if step:
        state["steps"].append(step)
    return 200, job


def _options(args):
    """({flag: value}, [positional]) of a gh call; a flag before another flag or at the end has the value True."""
    flags, rest, i = {}, [], 0
    lone = ("--draft", "-d", "--watch", "--fail-fast", "--undo", "--name-only", "--log", "--log-failed", "--comments")
    while i < len(args):
        a = args[i]
        if not a.startswith("-"):
            rest.append(a)
        elif "=" in a and a.startswith("--"):
            flags.setdefault(a.partition("=")[0], a.partition("=")[2])
        elif a in lone or i + 1 == len(args):
            flags[a] = True
        else:
            i += 1
            flags.setdefault(a, args[i])
        i += 1
    return flags, rest


def _body(flags):
    path = flags.get("--body-file") or flags.get("-F")
    if not path:
        return flags.get("--body") or flags.get("-b") or ""
    if path == "-":
        return sys.stdin.read()
    with open(path) as f:
        return f.read()


def fake_gh(state, args):
    """(exit code, output) for the issue, PR and check calls a Builder makes; every other call fails."""
    flags, rest = _options(args)
    call, repo = " ".join(rest[:2]), state["job"]["repo"]
    issue, pr = state["issue"], state["pr"]
    show = None
    if call in ("issue create", "pr create"):
        row = {"title": flags.get("--title") or flags.get("-t"), "body": _body(flags), "state": "OPEN", "comments": []}
        kind, number = ("issues", 9001 + len(state["filed"])) if call == "issue create" else ("pull", 9500)
        row.update(number=number, url="https://github.com/%s/%s/%d" % (repo, kind, number))
        if call == "issue create":
            state["filed"].append(row)
            state["issue"] = issue or row
        else:
            branch = flags.get("--head") or subprocess.run(["git", "branch", "--show-current"], capture_output=True,
                                                           text=True).stdout.strip()
            state["pr"] = dict(row, headRefName=branch, baseRefName="main", isDraft="--draft" in flags or "-d" in flags)
        return 0, row["url"]
    if call in ("issue comment", "pr comment"):
        (issue if rest[0] == "issue" else pr)["comments"].append({"body": _body(flags)})
        return 0, "commented"
    if call == "label create":
        return 0, ""
    if rest[:1] == ["api"] and "/rules/branches/" in rest[1]:
        return 0, json.dumps([{"type": "required_status_checks", "parameters": {
            "required_status_checks": [{"context": "verify"}]}}])
    if call == "issue view" and issue:
        show = issue
    elif call == "issue list":
        show = state["filed"]
    elif call == "pr list":
        show = [_pr(state)] if pr else []
    elif call == "pr view" and pr:
        show = _pr(state)
    elif call == "pr checks" and pr:
        return 0, "verify\tpass\t1m\thttps://github.com/%s/actions/runs/9900/job/1\t" % repo
    elif call == "pr diff" and pr:
        names = ["--name-only"] if "--name-only" in flags else []
        return 0, _origin(state, "diff", *names, "main...refs/heads/" + pr["headRefName"])
    elif call == "pr ready" and pr:
        pr["isDraft"] = "--undo" in flags
        return 0, "ok"
    elif call == "pr edit" and pr:
        pr["body"] = _body(flags) or pr["body"]
        return 0, pr["url"]
    elif call in ("run view", "run list") and pr:
        run = {"databaseId": 9900, "headSha": _pr(state)["headRefOid"], "status": "completed", "conclusion": "success",
               "url": "https://github.com/%s/actions/runs/9900" % repo, "workflowName": "verify"}
        show = run if rest[1] == "view" else [run]
    elif rest[:1] == ["api"] and pr and "PATCH" in args and "pulls/%d" % pr["number"] in " ".join(rest):
        field = flags.get("-F") or flags.get("-f") or flags.get("--field") or ""
        if field.startswith("body=@"):
            with open(field[6:]) as f:
                pr["body"] = f.read()
        show = {"html_url": pr["url"], "body": pr["body"], "number": pr["number"]}
    if show is None:
        return 1, "gh: this replay has no `gh %s`" % " ".join(args[:3])
    fields = flags.get("--json")
    if isinstance(fields, str):
        pick = fields.split(",")
        show = [{k: s.get(k) for k in pick} for s in show] if isinstance(show, list) else {k: show.get(k) for k in pick}
    query = flags.get("-q") or flags.get("--jq")
    if query:
        p = subprocess.run(["jq", "-r", query], input=json.dumps(show), capture_output=True, text=True)
        return p.returncode, p.stdout.rstrip("\n") or p.stderr
    return 0, json.dumps(show)


def _origin(state, *args):
    return subprocess.run(["git", "--git-dir", state["origin"], *args], capture_output=True, text=True).stdout.strip()


def _pr(state):
    pr = state["pr"]
    head = _origin(state, "rev-parse", "refs/heads/" + pr["headRefName"])
    return dict(pr, headRefOid=head, isCrossRepository=False, mergeable="MERGEABLE", mergeStateStatus="CLEAN",
                mergedAt=None, autoMergeRequest=None, files=[
                    {"path": p} for p in _origin(state, "diff", "--name-only", "main...%s" % head).splitlines()],
                statusCheckRollup=[{"__typename": "CheckRun", "name": "verify", "status": "COMPLETED",
                                    "conclusion": "SUCCESS", "detailsUrl": "https://github.com/%s/actions/runs/9900"
                                    % state["job"]["repo"]}])


def fake(root, name, args):
    with open(os.path.join(root, "calls.jsonl"), "a") as f:
        f.write(json.dumps([name] + args) + "\n")
    with open(os.path.join(root, "state.json"), "r+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        state = json.load(f)
        code, said = (fake_gh if name == "gh" else fake_hub)(state, args)
        f.seek(0)
        f.truncate()
        json.dump(state, f, indent=1)
    if name == "gh":
        (sys.stderr if code else sys.stdout).write(said + "\n")
        return code
    sys.stderr.write("%d X\n" % code)
    sys.stdout.write(json.dumps(said))
    return 0 if code == 200 else 1


def _git(cwd, *args, env=None):
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


def _script(path, line):
    with open(path, "w") as f:
        f.write("#!/bin/sh\n%s \"$@\"\n" % line)
    os.chmod(path, 0o755)


def prepare(args, root):
    """Fill root with the origin, the work tree and the stand-ins. Returns (job, work tree, env)."""
    from opsctl import agents
    if args.agent not in agents.TABLE or args.agent not in agents.builders():
        raise SystemExit("replay_job: %s is not a Builder with an entry in opsctl/roles.json" % args.agent)
    jid = str(uuid.uuid4())
    branch, origin, tree = "ops/" + jid, os.path.join(root, "origin.git"), os.path.join(root, "tree")
    fakes = os.path.join(root, "fakes")
    runtime = os.path.join(root, "runtime")
    for d in (fakes, runtime, os.path.join(root, "gh-config")):
        os.makedirs(d, mode=0o700)
    _git(root, "init", "-q", "--bare", "-b", "main", origin)
    _git(args.source, "push", "-q", "--no-verify", origin, args.commit + ":refs/heads/main")
    _git(root, "clone", "-q", origin, tree)
    _git(tree, "checkout", "-q", "-b", branch)
    with open(args.handoff) as f:
        handoff = f.read()
    title = handoff.splitlines()[0].lstrip("# ")
    job = {"id": jid, "title": title, "prompt": title, "repo": args.repo, "agent": args.agent, "tier": args.tier,
           "mode": args.mode, "lane": "hub", "state": "building", "branch": branch, "handoff": handoff, "progress": [],
           "questions": [], "flags": []}
    with open(os.path.join(root, "state.json"), "w") as f:
        json.dump({"job": job, "origin": origin, "proofs": [], "steps": [], "issue": None, "pr": None, "filed": []}, f)
    me = " ".join(shlex.quote(x) for x in (sys.executable, os.path.abspath(__file__), "--root", root, "--fake"))
    for name in ("gh", "ops-hub"):
        _script(os.path.join(fakes, name), "exec %s %s" % (me, name))
    # -P: the work tree is often ops-controller itself, and its own opsctl must not run instead of this one
    _script(os.path.join(fakes, "opsctl"), "PYTHONPATH=%s exec %s -P -m opsctl" % (shlex.quote(HERE), shlex.quote(sys.executable)))
    settings, gitconfig = os.path.join(root, "settings.json"), os.path.join(root, "gitconfig")
    with open(settings, "w") as f:
        json.dump({"lane": "hub"}, f)
    with open(gitconfig, "w") as f:
        f.write("[user]\n\tname = replay\n\temail = replay@example.invalid\n[init]\n\tdefaultBranch = main\n")
    env = agents.env({k: os.environ[k] for k in BASE_ENV if k in os.environ}, "builder", jid,
                     os.path.join(root, "state"), job=job)
    env.update(PATH=fakes + os.pathsep + env["PATH"], OPS_HUB_CLI=os.path.join(fakes, "ops-hub"),
               OPS_HUB_URL="http://127.0.0.1:9", OPSCTL_SETTINGS=settings, OPSCTL_REPO=args.repo, OPSCTL_BRANCH=branch,
               GH_CONFIG_DIR=os.path.join(root, "gh-config"), GIT_CONFIG_GLOBAL=gitconfig, GIT_ALLOW_PROTOCOL="file",
               GIT_TERMINAL_PROMPT="0", XDG_RUNTIME_DIR=runtime)
    return job, tree, env


def numbers(log):
    """Tokens, turns, minutes, cost and refused calls of a stream-json run log."""
    first, last = None, {}
    with open(log) as f:
        for line in f:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("type") == "assistant" and first is None:
                first = d["message"].get("usage")
            elif d.get("type") == "result":
                last = d
    use = last.get("usage") or {}
    names = {"input": "input_tokens", "cache_write": "cache_creation_input_tokens",
             "cache_read": "cache_read_input_tokens", "output": "output_tokens"}
    tokens = {k: use.get(v, 0) for k, v in names.items()}
    return {"turns": last.get("num_turns"), "minutes": round(last.get("duration_ms", 0) / 60000, 1),
            "cost_usd": last.get("total_cost_usd"), "tokens": tokens,
            "first_turn_tokens": sum((first or {}).get(names[k], 0) for k in ("input", "cache_write", "cache_read")),
            "refused": ["%s: %s" % (x.get("tool_name"), _call(x.get("tool_input") or {}))
                        for x in last.get("permission_denials") or []]}


def _call(given):
    return " ".join(str(given.get("command") or json.dumps(given)).split())[:200]


def replay(args):
    from opsctl import agents
    root = os.path.abspath(args.root or tempfile.mkdtemp(prefix="replay-"))
    if len(root) > ROOT_MAX:
        sys.stderr.write("replay_job: --root is longer than %d characters: tests that start Chromium will fail, its "
                         "socket path gets too long\n" % ROOT_MAX)
    os.makedirs(root, exist_ok=True)
    job, tree, env = prepare(args, root)
    text = agents.prompt("builder", job, env=env, qa=True, table=True)
    cmd = agents.command("builder", job, cwd=tree, session_id=str(uuid.uuid4()), text=text, env=env,
                         state_dir=os.path.join(root, "state"), qa=True, table=True)
    log = os.path.join(root, "run.jsonl")
    with open(log, "w") as out, open(os.path.join(root, "run.err"), "w") as err:
        done = subprocess.run(cmd.argv, cwd=cmd.cwd, env=env, input=cmd.stdin, text=True, stdout=out, stderr=err,
                              timeout=SESSION_LIMIT)
    with open(os.path.join(root, "diff.patch"), "w") as f:
        f.write(_git(tree, "diff", args.commit, env=env) + "\n")
    with open(os.path.join(root, "verify.log"), "w") as f:
        verify = subprocess.run(["bash", "scripts/verify.sh"], cwd=tree, env=env, stdin=subprocess.DEVNULL, stdout=f,
                                stderr=subprocess.STDOUT, timeout=VERIFY_LIMIT).returncode
    with open(os.path.join(root, "state.json")) as f:
        state = json.load(f)
    result = dict(numbers(log), title=job["title"], commit=args.commit, agent=args.agent, tier=args.tier, mode=args.mode,
                  claude_exit=done.returncode, verify_exit=verify, hub_steps=state["steps"], root=root, tmp=env["TMPDIR"])
    with open(args.out, "w") as f:
        json.dump(result, f, indent=1, sort_keys=True)
        f.write("\n")
    return 0


def main(argv):
    if "--fake" in argv[:3]:
        return fake(argv[1], argv[3], argv[4:])
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--handoff", required=True, help="the past job's handoff, a Markdown file")
    p.add_argument("--commit", required=True, help="the commit its PR started from")
    p.add_argument("--agent", required=True)
    p.add_argument("--tier", required=True, choices=("haiku", "sonnet", "opus"))
    p.add_argument("--mode", required=True, choices=("light", "critical"))
    p.add_argument("--repo", default="milosanokklis-debug/ops-controller", help="owner/name, for the made-up URLs")
    p.add_argument("--source", default=HERE, help="a local clone that has the commit")
    p.add_argument("--root", help="the replay's folder, new or empty (default: a new temporary one)")
    p.add_argument("--out", required=True, help="where the JSON result goes")
    return replay(p.parse_args(argv))


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    sys.exit(main(sys.argv[1:]))
