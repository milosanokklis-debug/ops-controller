"""Adapter to the new_ai_setup kit: project mapping, claude commands, run records, controller markers.

opsctl reads the kit and runs it; it never edits it. Prompts always go to claude on stdin, never in argv, so a
prompt that starts with "-" can't be read as a flag and no text ever passes through a shell.
"""
import glob
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass

AUTOSTART_SECS = "5"  # an offered chip starts its builder after this many seconds; nobody clicks in a queue run
# Never bill the API or reroute claude: children get no ANTHROPIC_* variable and no CLAUDE_CODE_USE_* provider switch,
# so claude runs on the device's own login.
def _api_var(k):
    # model API settings, and the hub's: the controller knows the queue, nothing else about the hub
    return k.startswith(("ANTHROPIC_", "CLAUDE_CODE_USE_", "OPS_HUB_", "CF_ACCESS_"))


_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def _check_sid(sid):
    if not isinstance(sid, str) or not _UUID_RE.match(sid):
        raise KitError("bad session id: %r" % (sid,))
    return sid


class KitError(Exception):
    pass


@dataclass
class Command:
    argv: list
    cwd: str
    stdin: str


@dataclass
class Part:
    slug: str
    state: str
    pr: object
    session_id: object
    worktree: object
    pid: object
    tier: object
    blocker: object
    updated: object


_REPO_RE = re.compile(r"^(?:https?://github\.com/|ssh://git@github\.com/|git@github\.com:)?"
                      r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$")


def parse_repo(s):
    """owner/name (lowercase) from owner/name or a github https/ssh URL."""
    m = _REPO_RE.match((s or "").strip())
    if not m or any(set(g) <= {"."} for g in m.groups()):
        raise KitError("not a GitHub repo: %r" % s)
    return ("%s/%s" % m.groups()).lower()


def _origin(path):
    p = subprocess.run(["git", "-C", path, "remote", "get-url", "origin"], capture_output=True, text=True)
    if p.returncode != 0:
        return None
    try:
        return parse_repo(p.stdout.strip())
    except KitError:
        return None


def _is_repo_root(path):
    return os.path.isdir(os.path.join(path, ".git")) or os.path.isfile(os.path.join(path, ".git"))


def _clean_path(path):
    p = (path or "").strip()
    if p in ("", ".", "/", "./"):
        return ""
    if any(ord(c) < 32 or ord(c) == 127 for c in p):
        raise KitError("job path has control characters: %r" % path)
    if os.path.isabs(p):
        raise KitError("job path must be relative to the repo: %r" % path)
    if any(seg.startswith("-") for seg in p.split("/")):
        raise KitError("job path segment starts with '-': %r" % path)
    norm = os.path.normpath(p)
    if norm == ".":
        return ""
    if norm == ".." or norm.startswith("../"):
        raise KitError("job path escapes the repo: %r" % path)
    return norm


def _inside(root, sub):
    """sub, after checking that it resolves (symlinks too) to a place inside root."""
    if sub:
        real, top = os.path.realpath(os.path.join(root, sub)), os.path.realpath(root)
        if real != top and not real.startswith(top + os.sep):
            raise KitError("job path leaves the repo: %r" % sub)
    return sub


def gh_canonical(repo, env=None):
    """The repo's current owner/name on GitHub (follows renames), or None. Used only when names differ.
    env carries the job's GH_TOKEN when its repo maps to an account (a private work repo)."""
    try:
        p = subprocess.run(["gh", "api", "repos/" + parse_repo(repo), "--jq", ".full_name"], env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError, KitError):
        return None
    name = p.stdout.strip().lower()
    return name if p.returncode == 0 and _REPO_RE.match(name) else None


def map_project(kit_root, repo, path, canon=None):
    """The kit <project> for a job's repo and path, and the sub path inside it ("" for the root).

    Contract mismatch (logged in docs/how-new-ai-setup-runs.md): the kit takes a project directory, not a repo slug.
    path may name the project inside the kit (projects/<name>), or a folder inside the repo.
    """
    want = parse_repo(repo)
    sub = _clean_path(path)
    kit_root = os.path.realpath(kit_root)
    memo = {}

    def same(origin):
        """origin is the job's repo: same name, or (when canon is given) the same repo after a rename."""
        if origin is None:
            return False
        if origin == want:
            return True
        if canon is None:
            return False
        for r in (want, origin):
            if r not in memo:
                memo[r] = canon(r)
        return memo[want] is not None and memo[want] == memo[origin]

    if sub:
        cand = os.path.join(kit_root, sub)
        if _is_repo_root(cand) and os.path.realpath(cand) != kit_root:
            _inside(kit_root, sub)
            got = _origin(cand)
            if same(got):
                return cand, ""
            raise KitError("%s is checked out from %s, not %s" % (sub, got, want))
    cands = [c for c in sorted(glob.glob(os.path.join(kit_root, "projects", "*")))
             if _is_repo_root(c) and os.path.realpath(c).startswith(kit_root + os.sep)]  # no symlinks out of the kit
    kit_origin = _origin(kit_root)
    if kit_origin == want:
        return kit_root, _inside(kit_root, sub)
    for cand in cands:
        if _origin(cand) == want:
            return cand, _inside(cand, sub)
    if canon is not None:  # only now ask GitHub, for renamed repos
        if same(kit_origin):
            return kit_root, _inside(kit_root, sub)
        for cand in cands:
            if same(_origin(cand)):
                return cand, _inside(cand, sub)
    raise KitError("repo %s is not checked out in the kit (%s or %s/projects/<name>)" % (want, kit_root, kit_root))


MAX_ANSWERS = 20  # the latest ones; 20 x ~1 KB keeps the rules far below the 128 KB argv limit


def _flat(s, n=500):
    """One printable line: no newline, NUL or escape can reach argv or start a marker line."""
    s = "".join(c for c in str(s or "") if c.isprintable() or c.isspace())
    return " ".join(s.split())[:n]


def queue_rules(controller_name, project, subpath, answered=()):
    """answered: (question, answer) pairs the owner gave this job, also in earlier runs of it."""
    where = project + ("/" + subpath if subpath else "")
    lines = [
        "This controller run comes from the ops-hub job queue, run headless by opsctl. These rules add to controller.md:",
        "- Your session name is %s: pass --controller %s to every agent-kit.sh spawn." % (controller_name, controller_name),
        "- The project is %s; the work is in %s. Use that project in every agent-kit.sh command." % (project, where),
        "- Queue jobs use PR mode: always pass --pr to spawn. Never push to the default branch.",
        "- There is no app here: no start_session, SendMessage or CronCreate. Chips start their builders by themselves.",
        "  opsctl resumes you when a part asks a question or changes state; answer with agent-kit.sh send as usual.",
        "- You still answer your builders yourself. Only when the idea, the code and sensible defaults cannot settle a",
        "  question, end your reply with one last line: OPSCTL ASK <the question, one line>. opsctl brings the owner's answer.",
        "- When the work is in its PR (merged, or open and ready when the job says not to merge), end your reply with:",
        "  OPSCTL DONE <PR url>. If the job cannot be done, end with:",
        "  OPSCTL FAILED <one-line reason>. Otherwise end your turn with no OPSCTL line and wait to be resumed.",
        "- A job can be claimed again after an earlier run stopped. First check agent-kit.sh status for this project:",
        "  if a part of this job already has an open PR, finish in that PR instead of opening a second one.",
    ]
    answered = [(q, a) for q, a in answered if a is not None][-MAX_ANSWERS:]
    if answered:
        lines.append("- The owner already answered these questions for this job; use the answers and do not ask again:")
        lines += ["  Q: %s / A: %s" % (_flat(q), _flat(a)) for q, a in answered]
    return "\n".join(lines)


def controller_command(kit_root, prompt, session_id, controller_name, project, subpath, answered=()):
    if not isinstance(controller_name, str) or not _NAME_RE.match(controller_name):
        raise KitError("bad controller name: %r" % (controller_name,))
    argv = ["claude", "-p", "--session-id", _check_sid(session_id), "--output-format", "stream-json", "--verbose",
            "--permission-mode", "bypassPermissions",
            "--append-system-prompt", queue_rules(controller_name, project, subpath, answered)]
    return Command(argv=argv, cwd=kit_root, stdin=prompt)


def controller_resume_command(kit_root, session_id, text, controller_name, project, subpath, answered=()):
    """claude builds the system prompt per call, so a resumed turn gets the queue rules again."""
    if not isinstance(controller_name, str) or not _NAME_RE.match(controller_name):
        raise KitError("bad controller name: %r" % (controller_name,))
    argv = ["claude", "-p", "--resume", _check_sid(session_id), "--output-format", "stream-json", "--verbose",
            "--permission-mode", "bypassPermissions",
            "--append-system-prompt", queue_rules(controller_name, project, subpath, answered)]
    return Command(argv=argv, cwd=kit_root, stdin=text)


def builder_resume_command(part, runs_dir, session_id, text):
    if not part.worktree or not os.path.isdir(part.worktree):
        raise KitError("part %s has no worktree to resume in: %r" % (part.slug, part.worktree))
    tier = part.tier if part.tier in ("opus", "sonnet") else "opus"
    argv = ["claude", "-p", "--resume", _check_sid(session_id), "--output-format", "stream-json", "--verbose",
            "--model", tier,
            "--permission-mode", "bypassPermissions", "--add-dir", runs_dir]
    return Command(argv=argv, cwd=part.worktree, stdin=text)


def child_env(base):
    env = {k: v for k, v in base.items() if not _api_var(k)}
    env["KIT_AUTOSTART_SECS"] = AUTOSTART_SECS
    return env


TOKEN_LOOKUP = ["secret-tool", "lookup", "service", "claude-code", "account", "oauth-token"]
TOKEN_TIMEOUT = 5  # a locked keyring with nobody to unlock it makes secret-tool hang


def take_token(environ):
    """Remove CLAUDE_CODE_OAUTH_TOKEN from environ (opsctl's own env, which the hub CLI, gh, git and agent-kit.sh
    inherit) and return it, or None when it was unset or empty. Only claude children get it back."""
    return environ.pop("CLAUDE_CODE_OAUTH_TOKEN", None) or None


def with_oauth_token(base, run=subprocess.run, token=None):
    """A copy of base with CLAUDE_CODE_OAUTH_TOKEN, for claude children only: token when given (one opsctl took
    from its own env), else the keychain's (the owner's `claude setup-token`). Unchanged when the variable is
    already set or there is no token. The token is never printed."""
    env = dict(base)
    if token:
        env["CLAUDE_CODE_OAUTH_TOKEN"] = token
        return env
    if env.get("CLAUDE_CODE_OAUTH_TOKEN") or env.get("OPSCTL_KEYCHAIN") == "off":
        return env
    try:
        p = run(TOKEN_LOOKUP, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=TOKEN_TIMEOUT)
    except subprocess.TimeoutExpired:
        sys.stderr.write("opsctl: keychain lookup timed out (locked keyring?); claude uses its normal login\n")
        return env
    except (OSError, subprocess.SubprocessError):
        return env
    tok = (p.stdout or "").strip()
    if p.returncode == 0 and tok and "\n" not in tok:
        env["CLAUDE_CODE_OAUTH_TOKEN"] = tok
    return env


def runs_dir(kit_root):
    p = subprocess.run(["git", "-C", kit_root, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise KitError("not a git checkout: %s" % kit_root)
    return os.path.join(p.stdout.strip(), "agent-kit", "runs")


def _pid(v):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def list_parts(runs_dir, controller_name):
    parts = []
    for f in sorted(glob.glob(os.path.join(runs_dir, "*.json"))):
        try:
            with open(f) as h:
                r = json.load(h)
        except (OSError, ValueError):
            continue
        if not isinstance(r, dict) or r.get("controller") != controller_name:
            continue
        parts.append(Part(
            slug=r.get("slug") or os.path.basename(f)[:-5],
            state=r.get("state"),
            pr=r.get("pr"),
            session_id=r.get("autostart_session_id") or r.get("session_id"),
            worktree=r.get("autostart_worktree") or r.get("worktree"),
            pid=_pid(r.get("autostart_claude_pid")),
            tier=r.get("tier"),
            blocker=r.get("blocker"),
            updated=r.get("updated"),
        ))
    return parts


_MARK = re.compile(r"^[`*\s]*OPSCTL (ASK|DONE|FAILED)\s+(.+?)[`*\s]*$")


def parse_marker(text):
    """The last OPSCTL ASK|DONE|FAILED line of a controller reply, as (kind, argument), or None."""
    found = None
    for line in (text or "").splitlines():
        m = _MARK.match(line)
        if m:
            found = (m.group(1), m.group(2).strip())
    return found
