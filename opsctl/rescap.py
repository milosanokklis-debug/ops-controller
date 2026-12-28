"""The counted limits of a job in an AI-managed project (opsctl/managed.py): a PreToolUse hook on its Builder's shell
commands, subagents included, that counts gh commands, CI starts and remote D1 commands per job in
<state dir>/resources/<job>.json. A command over a limit does not run and counts nothing.

A guard rail on the command's text: a loop counts once, and scripts and `gh api` calls can start more than it sees. Exit 2
refuses, also on every error, as in opsctl/searchcap.py, whose record file and lock this uses.
"""
import json
import os
import re
import shlex
import signal
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if __name__ == "__main__":
    sys.path.insert(0, HERE)

LIMITS = {"gh": 300, "ci-runs": 5, "d1-remote": 10}  # per job; first guesses, tune here
NAMES = {"gh": "gh commands", "ci-runs": "CI starts (gh run rerun, gh workflow run)", "d1-remote": "remote D1 commands"}
LOCK_WAIT = 5  # seconds, as in searchcap: a hook that times out lets the command run
COMMAND = "python3 -I %s || exit 2" % shlex.quote(os.path.join(HERE, "opsctl", "rescap.py"))
MATCHER = "Bash|Monitor"  # both run shell commands

_DOUBLE = r'"(?:[^"\\]|\\[\s\S])*"'
_TOKEN = re.compile(r"""(?P<comment>(?<![^\s;&|()])\#[^\n]*)|(?P<redirect>&?[<>]+&?)|(?P<op>[;&|()`\n])
                        |(?P<word>(?:\\[\s\S]|'[^']*'|%s|[^\s;&|()`<>'"\\])+)""" % _DOUBLE, re.X)
_QUOTED = re.compile(r"""'([^']*)'|"((?:[^"\\]|\\[\s\S])*)"|\\([\s\S])""")
_HEREDOC = re.compile(r"""<<-?\s*(['"]?)([\w.-]+)\1""")
# words that stand before the command they run, and what may stand between the two
_BEFORE = re.compile(r"\w+=.*|--|!|\{|if|then|elif|else|while|until|do", re.S)
_WRAPPER = {"env", "timeout", "nice", "nohup", "sudo", "stdbuf", "xargs", "command", "exec", "npx", "bunx", "pnpx", "npm",
            "pnpm", "yarn", "dlx", "time"}
_WRAPPER_ARG = re.compile(r"-(?![vV]$).*|\d\S*|\{\}|[A-Z]+")
_SHELLS = {"sh", "bash", "dash", "zsh"}
_WITH_VALUE = {"-R", "--repo", "-c", "--config", "-e", "--env", "--cwd"}
_MAX_DEPTH = 5


def uses(command):
    """{kind: how often} the shell command uses each limited resource; kinds it does not use are left out."""
    found = {}
    _scan(_without_heredocs(command.replace("\\\n", " ")), found)
    return found


def _without_heredocs(text):
    lines, out, tags = text.split("\n"), [], []
    last = {line.strip(): i for i, line in enumerate(lines)}
    for i, line in enumerate(lines):
        if tags:
            if line.strip() == tags[0]:
                tags.pop(0)
            continue
        out.append(line)
        tags = [tag for _, tag in _HEREDOC.findall(line) if last.get(tag, -1) > i]
    return "\n".join(out)


def _scan(text, found, depth=0, quoted=False):
    """quoted: text is the inside of double quotes, where only `$(...)` and backticks run."""
    if depth > _MAX_DEPTH:
        return
    words, outer, in_backticks = [], [], False

    def end():
        if words and (outer or not quoted):
            _count(words, found, depth)

    for m in _TOKEN.finditer(text):
        token = m[0]
        if m["word"]:
            words.append(token)
            for part in _QUOTED.finditer(token):
                if part[2] and ("$(" in part[2] or "`" in part[2]):
                    _scan(part[2], found, depth + 1, quoted=True)
        elif m["op"]:
            if token == "(" and quoted and not outer and not text.endswith("$", 0, m.start()):
                continue  # plain text
            opens = token == "(" or token == "`" and not in_backticks
            if token == "`":
                in_backticks = opens
            if opens:
                outer.append(words)
                words = []
            else:
                end()
                words = outer.pop() if token in ")`" and outer else []
    while True:
        end()
        if not outer:
            return
        words = outer.pop()


def _plain(word):
    return _QUOTED.sub(lambda m: m[1] or m[2] or m[3] or "", word)


def _count(words, found, depth):
    """Count the simple command `words`."""
    words = [_plain(w) for w in words]
    i, wrapped = 0, False
    while i < len(words) and (_BEFORE.fullmatch(words[i]) or words[i] in _WRAPPER
                              or wrapped and (_WRAPPER_ARG.fullmatch(words[i]) or _option_value(words, i))):
        wrapped = wrapped or words[i] in _WRAPPER
        i += 1
    if i == len(words):
        return
    name, rest = os.path.basename(words[i]), words[i + 1:]
    if name == "gh":
        found["gh"] = found.get("gh", 0) + 1
        if _verbs(rest) in (["run", "rerun"], ["workflow", "run"]) and not {"-h", "--help"} & set(rest):
            found["ci-runs"] = found.get("ci-runs", 0) + 1
    elif re.fullmatch(r"wrangler(@\S*)?", name):
        if _verbs(rest) in (["d1", "execute"], ["d1", "export"], ["d1", "migrations"]) and {"--remote", "--remote=true"} & set(rest):
            found["d1-remote"] = found.get("d1-remote", 0) + 1
    elif name in _SHELLS:
        script = next((k for k, w in enumerate(rest) if re.fullmatch(r"-\w*c", w)), len(rest))
        _scan(" ".join(rest[script + 1:script + 2]), found, depth + 1)
    elif name == "eval":
        _scan(" ".join(rest), found, depth + 1)
    elif name == "opsctl" and "--" in rest:  # opsctl job proof run ... -- <command>
        _count([shlex.quote(w) for w in rest[rest.index("--"):]], found, depth)


def _option_value(words, i):
    """words[i] is the value of a wrapper's option (`env -u NAME gh`), not the command it runs."""
    name = os.path.basename(words[i]).partition("@")[0]
    return bool(re.fullmatch(r"-[A-Za-z]|--[\w-]+", words[i - 1])) and name not in _SHELLS | {"gh", "wrangler", "eval", "opsctl"}


def _verbs(args):
    """The first two words that are no option and no option's value."""
    out, skip = [], False
    for a in args:
        if not skip and not a.startswith("-"):
            out.append(a)
        skip = a in _WITH_VALUE
        if len(out) == 2:
            break
    return out


def _record(state_dir, jid):
    from opsctl import searchcap  # here: it takes a while to import, and most commands count nothing
    return searchcap.record(state_dir, jid, "resources", {"count": {}, "limit": {}})


def take(state_dir, jid, wanted):
    """None when a command using `wanted` may run, which counts it; else (kind, used, limit) of the limit it would pass."""
    with _record(state_dir, jid) as rec:
        for kind, n in wanted.items():
            used, limit = rec["count"].get(kind, 0), rec["limit"].get(kind, LIMITS[kind])
            if used + n > limit:
                return kind, used, limit
        for kind, n in wanted.items():
            rec["count"][kind] = rec["count"].get(kind, 0) + n
    return None


def set_limit(state_dir, jid, kind, limit):
    with _record(state_dir, jid) as rec:
        rec["limit"][kind] = limit


def main(env, stdin, err):
    signal.alarm(LOCK_WAIT)
    try:
        given = json.load(stdin)["tool_input"]
        if "ws" in given and "command" not in given:  # Monitor on a WebSocket runs no command
            return 0
        wanted = uses(given["command"])
        over = take(env["OPSCTL_STATE_DIR"], env["OPSCTL_JOB_ID"], wanted) if wanted else None
    except Exception as e:  # noqa: BLE001 (any other exit code would let the command run)
        err.write("Command refused: its use of GitHub and the database could not be counted (%s: %s).\n" % (type(e).__name__, e))
        return 2
    if not over:
        return 0
    kind, used, limit = over
    err.write("Command refused, nothing ran: this job has used %d of %d %s, and this command needs %d (%s). Go on without it. "
              "If you cannot, ask the project's PM for a higher limit with `opsctl job ask` and end your turn; only the PM "
              "can raise it.\n" % (used, limit, NAMES[kind], wanted[kind], kind))
    return 2


if __name__ == "__main__":
    sys.exit(main(os.environ, sys.stdin, sys.stderr))
