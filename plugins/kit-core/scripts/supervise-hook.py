#!/usr/bin/env python3
"""agent-kit session hook (SessionStart).

Every session but a hub job (OPSCTL_JOB_ID set): says where agent-kit.sh is (the controller CLI), when the kit
recorded it.
A plain session (no --agent) in the main checkout of a kit project with .claude/agents/controller.md is the
controller: the hook marks it (<git common dir>/agent-kit/runs/sessions/<session id> = "@controller", which the
guard reads) and tells it to follow controller.md. Sessions in worktrees are not controllers: a supervisor there
claims its part with `agent-kit.sh claim <slug>`. (A settings `agent` key can't do this: the app copies
settings.local.json into the worktrees it makes.)
A repo nested at <kit>/projects/<name> (or a worktree of one) is not a controller: a plain session there gets a
hint to open Claude at the kit root, and no marker; a supervise prompt demotes the kit's own controller session.
Never blocks a session: on any problem it adds nothing.
"""
import json
import os
import re
import subprocess
import sys


def kit_script():
    d = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "agent-kit", "kit-dir")
    try:
        p = os.path.join(open(d).read().strip(), "agent-kit.sh")
    except OSError:
        return None
    return p if os.path.isfile(p) else None


def git(cwd, *args):
    try:
        p = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def kit_root(path):
    """(D, name) when `path` is in a repo nested at D/projects/<name> (or a worktree of one), else (None, None).
    The name comes from the common git dir, so a worktree (projects/sup-x) still reports its repo (projects/<name>)."""
    com = git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
    x = os.path.dirname(com) if com else None
    if not x or os.path.basename(os.path.dirname(x)) != "projects":
        return None, None
    d = os.path.dirname(os.path.dirname(x))
    t = git(d, "rev-parse", "--show-toplevel")
    if t and os.path.realpath(t) == os.path.realpath(d) and os.path.isfile(os.path.join(d, "agent-kit.sh")):
        return d, os.path.basename(x)
    return None, None


def controller_root(cwd):
    """The repo root when cwd is in the main checkout (not a linked worktree) of a project with a controller."""
    top = git(cwd, "rev-parse", "--show-toplevel")
    common = git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not top or not common:
        return None, None
    if os.path.realpath(common) != os.path.realpath(os.path.join(top, ".git")):
        return None, None
    if not os.path.isfile(os.path.join(top, ".claude", "agents", "controller.md")):
        return None, None
    return top, os.path.join(common, "agent-kit", "runs")


def demote(event):
    """UserPromptSubmit: an exact `/kit-core:supervise <slug>` prompt for a free offered/queued part, from the main
    checkout's @controller session, drops that session's marker so it can enter a worktree and claim the part."""
    cwd, sid, prompt = event.get("cwd"), event.get("session_id"), event.get("prompt")
    if not (isinstance(cwd, str) and isinstance(sid, str) and isinstance(prompt, str) and re.fullmatch(r"[\w-]+", sid)):
        return
    p = prompt.strip()
    if len(p) > 1 and p[0] == p[-1] == "`":
        p = p[1:-1]
    m = re.fullmatch(r"/kit-core:(?:supervise|build) ([\w.-]+)", p)
    if not m:
        return
    top, rd = controller_root(kit_root(cwd)[0] or cwd)
    if not top:
        return
    slug, mark = m.group(1), os.path.join(rd, "sessions", sid)
    try:
        if open(mark).read().strip() != "@controller":
            return
        rec = json.load(open(os.path.join(rd, slug + ".json")))
        if rec.get("state") not in ("offered", "queued") or rec.get("session_id"):
            return
        for f in os.listdir(os.path.join(rd, "sessions")):
            if open(os.path.join(rd, "sessions", f)).read().strip() == slug:
                return
        os.remove(mark)
    except (OSError, ValueError, AttributeError):
        return
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext":
        f"You are in the main checkout: call EnterWorktree (name sup-{slug}) first, then run claim for {slug}."}}))


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    if isinstance(event, dict) and event.get("hook_event_name") == "UserPromptSubmit":
        return demote(event)
    if not isinstance(event, dict) or event.get("hook_event_name") != "SessionStart":
        return
    lines, kit = [], None if os.environ.get("OPSCTL_JOB_ID") else kit_script()
    if kit:
        lines.append(f"agent-kit.sh (the controller CLI) is at {kit}")
    cwd, sid = event.get("cwd"), event.get("session_id")
    if isinstance(cwd, str) and isinstance(sid, str) and re.fullmatch(r"[\w-]+", sid) and not event.get("agent_type"):
        kit, name = kit_root(cwd)
        top, rd = (None, None) if kit else controller_root(cwd)
        if kit:
            lines.append(f"This folder is a project inside the agent kit at {kit}. Open Claude at the kit root ({kit}) so the "
                         "kit's settings, agents and hooks load; the project lives at "
                         f"projects/{name}.")
        if top:
            os.makedirs(os.path.join(rd, "sessions"), exist_ok=True)
            with open(os.path.join(rd, "sessions", sid), "w") as h:
                h.write("@controller\n")
            lines.append(f"You are this project's controller. Read {os.path.join(top, '.claude', 'agents', 'controller.md')} "
                         "now (skip its frontmatter) and follow it for the whole session, also after compaction. "
                         f"The project is {top}. A hook enforces the controller's limits."
                         " Cron jobs die with the session: run CronList now and, if the 30 minutes watchdog is "
                         "missing while any part is active, recreate it with CronCreate (see Watchdog in controller.md).")
    if lines:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "\n".join(lines)}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # a hook problem must never block a session
        pass
