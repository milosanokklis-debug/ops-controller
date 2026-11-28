"""What every claude child shares: the command shape, repo names, and the Claude token that only claude children
get. Prompts always go to claude on stdin, never in argv, so a prompt that starts with "-" can't be read as a flag
and no text ever passes through a shell.
"""
import os
import re
import subprocess
import sys
from dataclasses import dataclass


class RepoError(Exception):
    pass


@dataclass
class Command:
    argv: list
    cwd: str
    stdin: str


_REPO_RE = re.compile(r"^(?:https?://github\.com/|ssh://git@github\.com/|git@github\.com:)?"
                      r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$")


_BARE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$")
_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")


def bare_name(s):
    return bool(_BARE_RE.match(s or "")) and not set(s) <= {"."}


def parse_repo(s, owner=None):
    """owner/name (lowercase) from owner/name or a github https/ssh URL. A bare name ('personal-planner') is
    resolved to <owner>/<name> when owner (the lane's GitHub login) is given, and refused otherwise."""
    s = (s or "").strip() if isinstance(s, str) or s is None else ""
    if owner is not None and _BARE_RE.match(s) and not set(s) <= {"."}:
        if not _OWNER_RE.match(owner):
            raise RepoError("not a GitHub login: %r" % owner)
        if s.endswith(".git"):
            s = s[:-4]
        if not s or set(s) <= {"."}:
            raise RepoError("not a GitHub repo: %r" % s)
        return ("%s/%s" % (owner, s)).lower()
    m = _REPO_RE.match(s)
    if not m or any(set(g) <= {"."} for g in m.groups()):
        raise RepoError("not a GitHub repo: %r" % s)
    return ("%s/%s" % m.groups()).lower()


MAX_RELATED = 5


def job_repos(job, owner=None):
    """[primary, related...] of a job as lowercase owner/name: its `repo` first, then `related_repos` (a list of at
    most MAX_RELATED repos; missing or null means none), with duplicates and the primary repeated dropped. Raises
    RepoError on a bad name or too many."""
    job = job or {}
    out = [parse_repo(job.get("repo"), owner=owner)]
    rel = job.get("related_repos")
    if rel is None:
        return out
    if not isinstance(rel, list) or len(rel) > MAX_RELATED:
        raise RepoError("related_repos must be a list of at most %d repos" % MAX_RELATED)
    for r in rel:
        r = parse_repo(r if isinstance(r, str) else "", owner=owner)
        if r not in out:
            out.append(r)
    return out


TOKEN_LOOKUP = ["secret-tool", "lookup", "service", "claude-code", "account", "oauth-token"]
TOKEN_TIMEOUT = 5  # a locked keyring with nobody to unlock it makes secret-tool hang


def token_file(env):
    """Where setup.sh keeps the token when the user has no keyring: $XDG_CONFIG_HOME/ops/claude-token (0600)."""
    home = env.get("HOME") or os.path.expanduser("~")
    return os.path.join(env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "ops", "claude-token")


def read_token_file(env):
    """The token in the file, or None (missing, unreadable, empty or more than one line). Never printed."""
    try:
        with open(token_file(env)) as f:
            tok = f.read().strip()
    except (OSError, ValueError):
        return None
    return tok if tok and "\n" not in tok else None


def take_token(environ):
    """Remove CLAUDE_CODE_OAUTH_TOKEN from environ (opsctl's own env, which the hub CLI, gh and git
    inherit) and return it, or None when it was unset or empty. Only claude children get it back."""
    return environ.pop("CLAUDE_CODE_OAUTH_TOKEN", None) or None


def with_oauth_token(base, run=subprocess.run, token=None):
    """A copy of base with CLAUDE_CODE_OAUTH_TOKEN, for claude children only: token when given (one opsctl took
    from its own env), else the keychain's (the owner's `claude setup-token`), else the token file. Unchanged when the variable is
    already set or there is no token. The token is never printed."""
    env = dict(base)
    if token:
        env["CLAUDE_CODE_OAUTH_TOKEN"] = token
        return env
    if env.get("CLAUDE_CODE_OAUTH_TOKEN"):
        return env
    tok = None
    if env.get("OPSCTL_KEYCHAIN") != "off":
        try:
            p = run(TOKEN_LOOKUP, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=TOKEN_TIMEOUT)
            out = (p.stdout or "").strip()
            if p.returncode == 0 and out and "\n" not in out:
                tok = out
        except subprocess.TimeoutExpired:
            sys.stderr.write("opsctl: keychain lookup timed out (locked keyring?); trying the token file\n")
        except (OSError, subprocess.SubprocessError):
            pass
    tok = tok or read_token_file(env)
    if tok:
        env["CLAUDE_CODE_OAUTH_TOKEN"] = tok
    return env
