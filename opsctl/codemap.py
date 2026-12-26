"""The hub repos' codebase map: a local CodeGraph index in <checkout>/.codegraph that the agents query (the kit's
code-graph skill). `opsctl setup` installs the tool; workspace.py builds or refreshes the map when a job's worktree is
prepared, updater.py after it fast-forwards a checkout. Local files and git only. Why CodeGraph:
docs/codemap-comparison.md."""
import os
import shlex
import shutil
import signal
import subprocess

PACKAGE, VERSION = "@colbymchenry/codegraph", "1.6.7"
REPOS = tuple("milosanokklis-debug/" + n for n in ("ops-hub", "ops-controller", "personal-planner"))
FOLDER = ".codegraph"
TIMEOUT = 60  # seconds; the slowest hub repo took under 10


def tool(home):
    return os.path.join(home, ".local", "bin", "codegraph")


def prefix(home):
    """Where npm installs the package, outside every repo."""
    return os.path.join(home, ".local", "share", "opsctl-codegraph")


def binary(home):
    return os.path.join(prefix(home), "node_modules", ".bin", "codegraph")


def shim(home):
    """The `codegraph` command: the pinned package with no token of the caller, telemetry, daemon or download."""
    return ('#!/bin/sh\nexec env -i HOME="$HOME" PATH="$PATH" CODEGRAPH_TELEMETRY=0 DO_NOT_TRACK=1 '
            'CODEGRAPH_NO_DAEMON=1 CODEGRAPH_NO_DOWNLOAD=1 %s "$@"\n' % shlex.quote(binary(home)))


def refresh(path, slug, env):
    """Build or update the map of the checkout at path. Nothing for a repo outside the hub or without the tool. Never
    raises: a failure removes the map (an old one would answer wrongly) and returns the reason, else None."""
    env = {"HOME": env.get("HOME") or os.path.expanduser("~"), "PATH": env.get("PATH") or os.defpath}
    cmd = tool(env["HOME"])
    if (slug or "").lower() not in REPOS or not os.path.isfile(cmd):
        return None
    folder = os.path.join(path, FOLDER)
    try:
        _exclude(path, env)
        built = os.path.isfile(os.path.join(folder, "codegraph.db"))
        _run([cmd, "sync", "."] if built else [cmd, "init", "--local-only", "."], path, env)
    except (OSError, subprocess.SubprocessError) as e:
        shutil.rmtree(folder, ignore_errors=True)
        return "no codebase map in %s: %s" % (path, e)
    return None


def _exclude(path, env):
    """Keep the map out of `git status`: the updater leaves a dirty checkout alone."""
    p = subprocess.run(["git", "rev-parse", "--git-path", "info/exclude"], cwd=path, env=env, check=True, timeout=20,
                       stdin=subprocess.DEVNULL, capture_output=True, text=True)
    exclude, line = os.path.join(path, p.stdout.strip()), b"/%s/" % FOLDER.encode()
    os.makedirs(os.path.dirname(exclude), exist_ok=True)
    with open(exclude, "a+b") as f:
        f.seek(0)
        old = f.read()
        if line not in old.splitlines():
            f.write((b"\n" if old and not old.endswith(b"\n") else b"") + line + b"\n")


def _run(argv, cwd, env):
    """Run argv; after TIMEOUT its whole process group is killed, since the tool starts children."""
    with subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, start_new_session=True) as p:
        try:
            rc = p.wait(TIMEOUT)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            raise
    if rc:
        raise subprocess.CalledProcessError(rc, argv)
