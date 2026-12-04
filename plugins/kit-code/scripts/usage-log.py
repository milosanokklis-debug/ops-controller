#!/usr/bin/env python3
"""Stop/SubagentStop hook: append per-model token usage to usage.jsonl. Never fails a session."""
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def git(cwd, *args):
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=10)
    return r.stdout.strip() if r.returncode == 0 else ""


def usage_dir(cwd):
    d = os.environ.get("KIT_USAGE_DIR")
    if d:
        return d
    gcd = git(cwd, "rev-parse", "--git-common-dir")
    if not gcd:
        return None
    return os.path.join(os.path.abspath(os.path.join(cwd, gcd)), "agent-kit", "usage")


def build_of(cwd, task):
    """The part's build mode (light|critical) from its kit record, or None."""
    if not task:
        return None
    gcd = git(cwd, "rev-parse", "--git-common-dir")
    if not gcd:
        return None
    path = os.path.join(os.path.abspath(os.path.join(cwd, gcd)), "agent-kit", "runs", task + ".json")
    try:
        with open(path) as f:
            build = json.load(f).get("build")
    except (OSError, ValueError, AttributeError):
        return None
    return build if build in ("light", "critical") else None


def slug_of(branch):
    m = re.match(r"^sup-(.+)$", branch or "")
    return m.group(1) if m else None


def main():
    p = json.load(sys.stdin)
    event = p.get("hook_event_name") or ("SubagentStop" if p.get("agent_id") else "Stop")
    cwd = p.get("cwd") or os.getcwd()
    sid = p.get("session_id")
    agent_id = None
    if event == "SubagentStop":
        agent_id = p.get("agent_id")
        tp = p.get("agent_transcript_path")
        if not tp:
            base = os.path.dirname(p["transcript_path"])
            tp = os.path.join(base, sid, "subagents", "agent-%s.jsonl" % agent_id)
        atype = p.get("agent_type")
        if not atype:
            try:
                atype = json.load(open(tp[:-6] + ".meta.json")).get("agentType")
            except Exception:
                atype = None
        atype = atype or "subagent"
    else:
        tp = p["transcript_path"]
        atype = "main"

    udir = usage_dir(cwd)
    if not udir:
        return
    sdir = os.path.join(udir, "state")
    spath = os.path.join(sdir, hashlib.sha1(tp.encode()).hexdigest() + ".json")
    offset, seen = 0, []
    try:
        st = json.load(open(spath))
        offset, seen = int(st["offset"]), list(st["ids"])
    except Exception:
        pass
    if os.path.getsize(tp) < offset:
        offset, seen = 0, []

    with open(tp, "rb") as f:
        f.seek(offset)
        data = f.read()
    end = data.rfind(b"\n") + 1  # only complete lines
    if end == 0:
        return
    ids = set(seen)
    new_ids = []
    totals = {}
    branch = None
    for line in data[:end].splitlines():
        try:
            e = json.loads(line)
            if e.get("gitBranch"):
                branch = e["gitBranch"]
            if e.get("type") != "assistant":
                continue
            m = e["message"]
            u = m["usage"]
            if not isinstance(u, dict):
                continue
        except Exception:
            continue
        mid = m.get("id")
        if mid is not None:
            if mid in ids:
                continue
            ids.add(mid)
            new_ids.append(mid)
        t = totals.setdefault(m.get("model") or "unknown", {**dict.fromkeys(KEYS, 0), "messages": 0})
        for k in KEYS:
            v = u.get(k)
            t[k] += v if isinstance(v, int) else 0
        t["messages"] += 1

    task = slug_of(branch) or slug_of(git(cwd, "rev-parse", "--abbrev-ref", "HEAD"))
    if not task:
        m = re.search(r"/\.claude/worktrees/sup-([^/]+)", cwd)
        task = m.group(1) if m else None

    build = build_of(cwd, task)
    os.makedirs(sdir, exist_ok=True)
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(os.path.join(udir, "usage.jsonl"), "a") as f:
        for model, t in totals.items():
            rec = {"ts": ts, "event": event, "session_id": sid, "agent_id": agent_id,
                   "agent_type": atype, "model": model, **t, "task": task, "cwd": cwd}
            if build:
                rec["build"] = build
            f.write(json.dumps(rec) + "\n")
    fd, tmp = tempfile.mkstemp(dir=sdir, suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump({"offset": offset + end, "ids": (seen + new_ids)[-200:]}, f)
    os.replace(tmp, spath)


try:
    main()
except BaseException:
    pass
