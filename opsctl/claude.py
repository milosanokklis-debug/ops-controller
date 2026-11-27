"""What every claude child shares: the command shape, repo names, and the Claude token that only claude children
get. Prompts always go to claude on stdin, never in argv, so a prompt that starts with "-" can't be read as a flag
and no text ever passes through a shell.
"""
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


def parse_repo(s):
    """owner/name (lowercase) from owner/name or a github https/ssh URL."""
    m = _REPO_RE.match((s or "").strip())
    if not m or any(set(g) <= {"."} for g in m.groups()):
        raise RepoError("not a GitHub repo: %r" % s)
    return ("%s/%s" % m.groups()).lower()


TOKEN_LOOKUP = ["secret-tool", "lookup", "service", "claude-code", "account", "oauth-token"]
TOKEN_TIMEOUT = 5  # a locked keyring with nobody to unlock it makes secret-tool hang


def take_token(environ):
    """Remove CLAUDE_CODE_OAUTH_TOKEN from environ (opsctl's own env, which the hub CLI, gh and git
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
