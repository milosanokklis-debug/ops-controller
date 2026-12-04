#!/usr/bin/env python3
"""agent-kit WorktreeCreate hook: create .claude/worktrees/<name> on branch worktree-<name> from the
calling cwd's current HEAD. Prints only the absolute path on stdout; failures go to stderr, exit 1.
The branch is left behind when the worktree is removed (Claude Code never deletes it for hook worktrees)."""
import json
import os
import re
import subprocess
import sys


def die(msg):
    print("worktree-create: " + msg, file=sys.stderr)
    sys.exit(1)


GIT_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def git(*args):
    r = subprocess.run(["git", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=GIT_ENV)
    if r.returncode:
        die("git %s failed: %s" % (" ".join(args[:3]), r.stderr.strip()))
    return r.stdout.strip()


try:
    ev = json.load(sys.stdin)
except ValueError:
    die("stdin is not valid JSON")
if not isinstance(ev, dict):
    die("stdin JSON is not an object")
name, cwd = ev.get("name"), ev.get("cwd")
if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", name) or name[0] in ".-" or ".." in name:
    die("invalid worktree name: %r" % (name,))
if not isinstance(cwd, str) or not os.path.isabs(cwd) or not os.path.isdir(cwd):
    die("cwd is not an absolute directory: %r" % (cwd,))
def probe(*args):
    r = subprocess.run(["git", *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=GIT_ENV)
    return "" if r.returncode else r.stdout.strip()


top = probe("-C", cwd, "rev-parse", "--show-toplevel")
com = probe("-C", cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
kit = nested = None
for x in ((top, os.path.dirname(com)) if top and com else ()):
    d = os.path.dirname(os.path.dirname(x))
    if os.path.basename(os.path.dirname(x)) == "projects" and os.path.isfile(os.path.join(d, "agent-kit.sh")):
        t = probe("-C", d, "rev-parse", "--show-toplevel")
        if t and os.path.realpath(t) == os.path.realpath(d):
            kit, nested = d, os.path.basename(x)
            break
first = git("-C", kit or cwd, "worktree", "list", "--porcelain").split("\n", 1)[0]
if not first.startswith("worktree ") or not os.path.isabs(first[9:]):
    die("cannot determine the main worktree from git worktree list")
root = os.path.realpath(first[9:])
parent = os.path.join(root, ".claude", "worktrees")
if os.path.realpath(parent) != parent:
    die("worktree parent is a symlink or outside the repo: " + parent)
os.makedirs(parent, exist_ok=True)
path = os.path.join(parent, name)
if os.path.lexists(path):
    die("path already exists: " + path)
base = git("-C", kit or cwd, "rev-parse", "HEAD")
nbase = git("-C", top, "rev-parse", "HEAD") if nested else None
r = subprocess.run(["git", "-C", root, "worktree", "add", "-b", "worktree-" + name, path, base],
                   stdout=sys.stderr, stderr=sys.stderr, env=GIT_ENV)
if r.returncode:
    die("git worktree add failed")
if nested:
    npath = os.path.join(path, "projects", nested)
    try:
        os.makedirs(os.path.dirname(npath), exist_ok=True)
        r = subprocess.run(["git", "-C", top, "worktree", "add", "-b", "worktree-" + name, npath, nbase],
                           stdout=sys.stderr, stderr=sys.stderr, env=GIT_ENV)
        ok = not r.returncode
    except OSError as e:
        print("worktree-create: " + str(e), file=sys.stderr)
        ok = False
    if not ok:
        for c in (["worktree", "remove", "--force", path], ["branch", "-D", "worktree-" + name]):
            subprocess.run(["git", "-C", root, *c], stdout=sys.stderr, stderr=sys.stderr, env=GIT_ENV)
        die("nested git worktree add failed")
print(path)
