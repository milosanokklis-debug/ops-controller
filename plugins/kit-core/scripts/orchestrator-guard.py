#!/usr/bin/env python3
"""agent-kit orchestrator guard (PreToolUse).

The orchestrator main session plans and delegates; coder/designer agents change files. This denies
file edits on the orchestrator's own thread: Edit/Write tools, and the common ways Bash writes files
(sed/gsed -i, perl/gperl -i, > and >& redirects, tee, python/node scripts that write files), also inside
sh -c / $SHELL -c / eval strings and in code piped or heredoc'd into a shell. git, gh, tests and
read-only commands are untouched. The push policy (every agent) reads the same strings and stdin-fed
shells and takes git's abbreviated long options (--mirr, --delet) and glob refspecs as what they are.

A deny prints the PreToolUse JSON on stdout and the reason on stderr, and exits 2 (Claude Code reads
stderr on exit 2). A crash of the guard on a guarded tool (GUARDED_TOOLS) blocks the call; on
Read/Grep/Glob it stays a non-blocking error (exit 1). tests/test_orchestrator_guard.py runs it.

It is a pattern match, so it is a guard rail, not a sandbox. Known limits: commands built at run time
(variables, $(...) bodies fed to sh -c, base64 or files fed to a shell, `bash <(...)`, xargs sh -c);
a shell running a script file is not read, and one reading stdin is seen only bare or behind a known
wrapper (STDIN_SHELL: sudo, env, nice, timeout, ...), not as the shell sudo -s, sudo -i or su start; shells
other than sh/bash/zsh/dash/ksh (tcsh, fish) are not read; globs are checked against .env and .env.local only (`*.pe?` is not seen as a .pem), with bash's
dotfile rule (a Grep glob `*env*` is not seen) and, past 64 brace words, as the literal pattern;
stdin that is not valid JSON (or too deeply nested to parse) is let through as before.
"""
import fnmatch
import functools
import json
import os
import subprocess
import re
import shlex
import sys
import tempfile

EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
AGENT_TOOLS = {"Agent", "Task"}
GUARDED_TOOLS = EDIT_TOOLS | AGENT_TOOLS | {"Bash", "Monitor"}
SUPERVISOR_SPAWN = {"orchestrator", "Explore", "kit-code:runner", "runner", "kit-code:verifier", "verifier"}
READ_ONLY_AGENTS = {"runner", "kit-code:runner", "Explore", "kit-code:verifier", "verifier"}
INTERPRETER = re.compile(r"\b(python3?|node|bun|deno|ruby)\b")
SCRIPT_WRITES = re.compile(
    r"""open\([^)]*['"][wax]b?\+?['"]|\.write_(text|bytes)\(|\b(writeFile|appendFile)(Sync)?\(|File\.write\(""")
SHELL_WRITES = [
    # `sed` + spaces + `-i` later in its segment; a segment is matched from its first sed (atomic), and a sed whose
    # spaces cross a newline from its own, so each segment is scanned a bounded number of times
    (re.compile(r"(?:(?:^|(?<=[|;&\n]))(?>[^|;&\n]*?\bg?sed\s+)|\bg?sed[^\S\n]*\n(?>\s*))"
                r"(?:[^|;&\n]*\s)?(?:-[a-zA-Z]*i|--in-place)"), "sed -i"),
    (re.compile(r"(?:(?:^|(?<=[|;&\n]))(?>[^|;&\n]*?\bg?perl\s+)|\bg?perl[^\S\n]*\n(?>\s*))"
                r"(?:[^|;&\n]*\s)?-[a-zA-Z]*i"), "perl -i"),
    (re.compile(r"\btee\s+(?:-a\s+)?(?!/dev/(?:null|stderr|stdout)\b)[^\s|;&]"), "tee to a file"),
    # > or >> to a file, >&file too; not /dev/null|stderr|stdout, >&2, 2>&1, >&-, =>, ->, or a comparison inside quotes
    (re.compile(r"(?<![&<>=-])>>?(?!&\s*(?:\d+|-)(?![^\s;|&)<>`])|\s*/dev/(?:null|stderr|stdout)\b|=)"),
     "a > redirect to a file"),
    # &> and &>> send stdout and stderr to a file
    (re.compile(r"&>>?(?!\s*/dev/(?:null|stderr|stdout)\b)"), "a &> redirect to a file"),
]


def split_heredocs(cmd):
    """Return (command text without heredoc bodies, the heredoc bodies)."""
    lines, kept, bodies, i = cmd.split("\n"), [], [], 0
    while i < len(lines):
        line = lines[i]
        kept.append(line)
        i += 1
        for m in re.finditer(r"(?<!<)<<(?!<)-?\s*(['\"]?)([A-Za-z_]\w*)\1", line):
            body = []
            while i < len(lines) and lines[i].strip() != m.group(2):
                body.append(lines[i])
                i += 1
            i += 1
            bodies.append("\n".join(body))
    return "\n".join(kept), "\n".join(bodies)


_DQ_BODY = re.compile(r'(?:\\.|[^"\\])*')
_QUOTE = re.compile(r"['\"]")


def mask_quotes(s):
    """re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", "''", s) in linear time: a quote that fails to close marks where it
    failed, and a later quote of its kind before that point fails the same way (the regex retries each: n**2)."""
    out, i, n, fail = [], 0, len(s), {"'": -1, '"': -1}
    while i < n:
        m = _QUOTE.search(s, i)
        if not m:
            out.append(s[i:])
            break
        k, q, end = m.start(), m.group(), -1
        out.append(s[i:k])
        if k > fail[q]:
            if q == "'":
                end = s.find("'", k + 1)
                fail[q] = n if end < 0 else fail[q]
            else:
                j = _DQ_BODY.match(s, k + 1).end()
                end, fail[q] = (j, fail[q]) if j < n and s[j] == '"' else (-1, j)
        out.append(q if end < 0 else "''")
        i = k + 1 if end < 0 else end + 1
    return "".join(out)


# a shell that reads its code from stdin (`... | sh`, `sudo -u a bash -s x`, `timeout 5 bash <<EOF`, `. /dev/stdin`): options only, no
# script (but /dev/stdin) or -c operand; after a wrapper any words (options, their values, a duration) may come before
# the shell.
# Redirects are removed first (REDIR), so they may stand anywhere (`2>/dev/null bash <<<x`, `| bash>f`).
# A match starts at | ; & ( a line start, or a lone ! { if then do else elif while until word (_KW); no skipped word
# is one, so the search is linear.
_W = r"[^\s|;&<>()]"
REDIR = re.compile(rf"(?:(?<!\w)(?:\{{\w+\}}|\d+))?(?:&>>?|<<<|<<-?|<>|>>|>[|&]?|<&?)(?!\()[ \t]*(?:\\.?|[^\s|;&<>()\\])*")
_STDIN = r"/+dev/+(?:stdin|fd/+0)|/+proc/+(?:self|\d+|\$\$)/+fd/+0"
_VAL = r"[ \t]+[^\s|;&<>()+-][^\s|;&<>()]*"   # an option's value: never an option itself, so each word parses one way
_KW = r"(?:[!{]|if|then|do|else|elif|while|until)"
_OPT = rf"[-+](?=\w*[oO])\w++{_VAL}|[-+](?=\w*[oO]\w*[oO])\w++(?:{_VAL})+"   # -o, -eo, -Oo: a value per o
STDIN_SHELL = re.compile(rf"(?:^|[|;&(]|(?<![^\s|;&(]){_KW}(?=\s))[ \t]*(?:(?:{_W}*/)?(?:sudo|doas|env|command|exec|nohup|nice"
                         rf"|ionice|setsid|time|timeout|stdbuf|\w+={_W}*)[ \t]+(?:(?!{_KW}\s){_W}+[ \t]+)*?)?"
                         rf"(?:(?:{_W}*/)?(?:(?:ba|z|da|k)?sh|\$\{{?SHELL\}}?)"
                         rf"(?:(?:[ \t]+(?:[-+]{_W}*|{_OPT}|--(?:rcfile|init-file){_VAL}))*"
                         rf"(?:[ \t]+(?:{_STDIN})(?!{_W})(?:[ \t]+{_W}+)*)?"
                         rf"[ \t]*(?:$|[|;&)<>(])|(?:[ \t]+(?:[-+]{_W}+|{_OPT}))*[ \t]+-\w*s\b)"
                         rf"|(?:source|\.)[ \t]+(?:{_STDIN})(?!{_W}))", re.M)


def is_shell(t):
    return os.path.basename(t) in SHELLS or t in ("$SHELL", "${SHELL}")


def code_strings(toks, every_eval=False):
    """Every code a command runs from a string: eval's words (the first eval's, which hold any later one, or each
    eval's) and each shell's -c argument once (`sh -c '"$@"' sh sh -c X` runs X too)."""
    out, evals, shell = [], 0, False
    for j, t in enumerate(toks):
        if os.path.basename(t) == "eval" and j + 1 < len(toks):
            if every_eval or not evals:
                out.append(" ".join(toks[j + 1:]))
            evals += 1
        elif is_shell(t):
            shell = True
        elif shell and j + 1 < len(toks) and re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", t):
            out.append(toks[j + 1])
            shell = False
    return out


def stdin_shell(shell):
    """True when a shell in the command text reads its code from stdin (STDIN_SHELL; a quoted word like "$SHELL" too)."""
    piece = r"\\[\s\S]|\$?'[^']*'|\$?\"(?:[^\"\\]|\\[\s\S])*\""

    def ansi_c(m):   # bash's $'...' escapes: \x62 \u62 \142 are b, \' is ', \n and the like are no name character
        h = m.group(1) or m.group(2) or m.group(3)
        return chr(min(int(h, 16), 0x10FFFF)) if h else chr(int(m.group(4), 8)) if m.group(4) else (
            m.group(5) if m.group(5) in "\\'\"?" else "\0")

    def part(p):
        if p[0] == "\\":
            return p[1:]
        if p.startswith("$'"):
            return re.sub(r"\\(?:x([0-9a-fA-F]{1,2})|u([0-9a-fA-F]{1,4})|U([0-9a-fA-F]{1,8})|([0-7]{1,3})|([\s\S]))",
                          ansi_c, p[2:-1])
        return p[1 + (p[0] == "$"):-1]

    def unquote(m):   # a run of quoted or escaped parts of a name (b''a''sh, "$SHELL", \bash, $'\x62ash'); a lone '' stays
        body = "".join(part(p) for p in re.findall(piece, m.group()))
        near = m.string[max(m.start() - 1, 0):m.start()] + m.string[m.end():m.end() + 1]
        return body if re.fullmatch(r"[\w${}/.-]*", body) and (body or re.search(r"[\w${}/.-]", near)) else m.group()
    shell = re.sub(rf"(?:{piece})+", unquote, shell.replace("\\\n", " "))
    return STDIN_SHELL.search(REDIR.sub(" ", mask_quotes(shell))) is not None


def bash_write(cmd, depth=0):
    shell, _ = split_heredocs(cmd)
    bare = mask_quotes(shell)  # quoted text isn't shell syntax
    text = cmd if stdin_shell(shell) else bare
    for pattern, name in SHELL_WRITES:
        if pattern.search(text):
            return name
    if depth < 4:
        for seg in split_segments(shell):
            seg = seg.strip().lstrip("({!")
            try:
                toks = shlex.split(seg)
            except ValueError:
                toks = seg.split()
            for sub in code_strings(toks):
                what = bash_write(sub, depth + 1)
                if what:
                    return what
    if INTERPRETER.search(cmd) and SCRIPT_WRITES.search(cmd):
        return "a script that writes files"
    return None


def deny(reason):
    """Block the call: exit 2 with the reason on stderr (what Claude Code reads on exit 2); the JSON on stdout stays for
    other readers."""
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                             "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}))
    print(reason, file=sys.stderr)
    sys.exit(2)


HANDOFF_NAME = re.compile(r"^(zsl-)?handoff[\w.-]*\.md$")  # /zsl:handoff writes zsl-handoff-YYYYMMDD-slug.md


def may_write(event, folder, name_re):
    """Write allowed only to an absolute path whose real location is directly in `folder` (already resolved) with a matching name."""
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        return False
    raw = tool_input.get("file_path", "")
    if not isinstance(raw, str) or not os.path.isabs(raw):
        return False
    path = os.path.realpath(raw)
    return os.path.dirname(path) == folder and bool(name_re.match(os.path.basename(path)))


RUN_NAME = re.compile(r"^[A-Za-z0-9][\w.-]*\.md$")


def lead_may_write(event):
    """lead may Write only the /zsl:handoff output: <temp dir>/[zsl-]handoff*.md."""
    return may_write(event, os.path.realpath(tempfile.gettempdir()), HANDOFF_NAME)


def handoff_base(root):
    return os.path.join(os.path.realpath(root), "docs", "handoff")


def nested_handoff(event):
    """Parts under docs/handoff of a project repo <R>/projects/<name> (R: session root, its toplevel or main checkout, same kit); or None."""
    root = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd")
    ti = event.get("tool_input") or {}
    raw = ti.get("file_path") or ti.get("notebook_path")
    if not isinstance(root, str) or not os.path.isabs(root) or not isinstance(raw, str) or not os.path.isabs(raw):
        return None
    real = os.path.realpath(raw)
    d = os.path.dirname(real)
    while d != os.path.dirname(d) and not os.path.isdir(d):
        d = os.path.dirname(d)
    top = git_out(d, "rev-parse", "--show-toplevel")
    if not top:
        return None
    top = os.path.realpath(top)
    r = os.path.dirname(os.path.dirname(top))
    if os.path.basename(os.path.dirname(top)) != "projects":
        return None
    cands = {os.path.realpath(root)}
    t = git_out(root, "rev-parse", "--show-toplevel")
    c = git_out(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    cands |= {os.path.realpath(x) for x in (t, os.path.dirname(c) if c else None) if x}
    k = kit_root(top)
    if r not in cands or not k or os.path.realpath(k) != r:
        return None
    base = os.path.join(top, "docs", "handoff") + os.sep
    return real[len(base):].split(os.sep) if real.startswith(base) else None


def supervisor_may_write(event):
    """supervisor may Write only <project root>/docs/handoff/<name>.md or docs/handoff/runs/<name>.md; a symlinked folder fails the realpath match."""
    root = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd")
    if not isinstance(root, str) or not os.path.isabs(root):
        return False
    base = handoff_base(root)
    if may_write(event, base, RUN_NAME) or may_write(event, os.path.join(base, "runs"), RUN_NAME):
        return True
    rel = nested_handoff(event)
    return bool(rel) and (len(rel) == 1 or (len(rel) == 2 and rel[0] == "runs")) and bool(RUN_NAME.match(rel[-1]))


def chip_may_write(event):
    """The chip supervisor may edit only docs/handoff/** (realpath-checked)."""
    root = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd")
    raw = (event.get("tool_input") or {}).get("file_path") or (event.get("tool_input") or {}).get("notebook_path")
    if not isinstance(root, str) or not os.path.isabs(root) or not isinstance(raw, str) or not os.path.isabs(raw):
        return False
    real = os.path.realpath(raw)
    bases = [handoff_base(root)]
    try:
        top = subprocess.run(["git", "-C", str(event.get("cwd") or root), "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=5).stdout.strip()
        if top:
            def common(d):
                c = subprocess.run(["git", "-C", d, "rev-parse", "--git-common-dir"], capture_output=True, text=True, timeout=5).stdout.strip()
                return os.path.realpath(c if os.path.isabs(c) else os.path.join(d, c)) if c else None
            mine = common(root)
            if mine and common(top) == mine:
                bases.append(handoff_base(top))
    except Exception:
        pass
    return any(real.startswith(b + os.sep) for b in bases) or bool(nested_handoff(event))


def chip_bash_ok(seg):
    """git, gh, agent-kit.sh, or [bash] tests/<name>.sh / scripts/verify.sh (repo-relative, ./ or the project root; no ..)."""
    root = re.escape((os.environ.get("CLAUDE_PROJECT_DIR") or "\0").rstrip("/"))
    pre = rf"(?:\./|{root}/)?"
    return bool(re.match(rf"^\s*(?:\S*/)?(?:git|gh|agent-kit\.sh)(?:\s|$)", seg) or
                re.match(rf"^\s*(?:bash\s+)?{pre}(?:projects/\w[\w.-]*/)?(?:tests/[\w][\w.-]*\.sh|scripts/verify\.sh)(?:\s|$)", seg))


CHIP_WRAP = r"(?:(?:(?:\S*/)?(?:env|command|builtin|exec|time|nohup|nice|sudo|xargs|timeout|setsid|stdbuf|ionice)|!|\(|\{|then|do|else)(?:\s+-\S+(?:\s+\d+)?)*(?:\s+\d+[smhd]?(?=\s))?\s+|\w+=\S*\s+)*"
CHIP_VERB = re.compile(rf"^\s*{CHIP_WRAP}(?:\S*/)?(cp|mv|rm|install|ln|truncate|dd|rsync|unlink|eval)(?:\s|$)")
CHIP_SHELL = re.compile(rf"^\s*{CHIP_WRAP}(?:\S*/)?(?:ba|z|da|k)?sh(?=\s*$|\s+-s\b|\s*<<<)")
CHIP_MUT = r"(?:\S*/)?(?:cp|mv|rm|install|ln|truncate|dd|rsync|unlink)\b"
CHIP_OTHER = re.compile(rf"^\s*{CHIP_WRAP}(?:(find)\b.*(?:-delete|-exec(?:dir)?\s+{CHIP_MUT}))")
CHIP_GIT = re.compile(rf"^\s*{CHIP_WRAP}(?:\S*/)?git((?:\s+(?:-[Cc]\s+\S+|--?[\w-]+(?:=\S+)?))*)\s+([\w-]+)(.*)$", re.S)


def chip_git_mutator(x):
    """'git <sub>' when the git command in segment x changes files (tree, index, stash, history), else None."""
    m = CHIP_GIT.match(x)
    if not m:
        return None
    opts, sub, rest = m.group(1), m.group(2), m.group(3)
    hit = sub in ("restore", "apply", "am", "mv", "rm", "config", "checkout-index")
    if re.search(r"(?:^|\s)-c\s+\S*(?:alias\.|core\.(?:pager|editor|sshCommand)|!)", opts, re.I):
        return "git " + sub
    if sub == "checkout":
        words = rest.split()
        args = [w for w in words if not w.startswith("-")]
        if re.search(r"(?:^|\s)--(?:\s|$)", rest) or re.search(r"(?:^|\s)(?:-\w*[fm]\w*|--force)(?:\s|$)", rest):
            hit = True
        elif words[:1] not in (["-b"], ["-B"]):
            hit = len(args) < len(words) or len(args) > 1 or args == ["."]
    elif sub == "switch":
        hit = re.search(r"(?:^|\s)-\w*f\w*(?:\s|$)|--force|--discard-changes", rest) is not None
    elif sub == "read-tree":
        hit = re.search(r"(?:^|\s)-\w*u", rest) is not None
    elif sub == "rebase":
        hit = re.search(r"(?:^|\s)(?:-x|--exec\b)", rest) is not None
    elif sub in ("diff", "log", "format-patch"):
        hit = re.search(r"(?:^|\s)(?:--output\b|-o)", rest) is not None
    elif sub == "reset":
        hit = re.search(r"(?:^|\s)--(?:hard|merge|keep)\b", rest) is not None
    elif sub == "stash":
        first = rest.split()[:1]
        hit = not first or first[0] not in ("list", "show")
    elif sub == "clean":
        hit = re.search(r"(?:^|\s)(?:-\w*n\w*|--dry-run)(?:\s|$)", rest) is None
    return "git " + sub if hit else None


def chip_mutator(cmd, depth=0):
    """Name of a file-mutating command in cmd (at a segment start after wrapper words, or inside bash -c / $( / backticks), else None."""
    shell, _ = split_heredocs(cmd)
    shell = re.sub(r"\\(?=[A-Za-z])", "", shell)
    inner = re.findall(r"\b(?:ba|z|da|k)?sh\s+(?:-\S+\s+)*-\w*c\s+(['\"])(.*?)\1", shell, re.S) if depth < 3 else []
    if depth < 3:
        inner += [("", b) for a, b in re.findall(r"\$\(([^()]*)\)|`([^`]*)`", shell) for b in [a or b]]
    for _, body in inner:
        hit = chip_mutator(body, depth + 1)
        if hit:
            return hit
    shell = re.sub(r"(['\"])(\w+)\1", r"\2", shell)
    bare = mask_quotes(shell)
    bare = re.sub(r"\$\(|`|\(|\)", ";", bare)
    for x in SEGMENT.split(bare):
        m = CHIP_VERB.match(x) or CHIP_OTHER.match(x)
        if m:
            return m.group(1)
        g = chip_git_mutator(x)
        if g:
            return g
        if CHIP_SHELL.match(x):
            return "shell"
    return None


def chip_bash_problem(cmd):
    """Bash for the chip supervisor: read-only, or a git/gh/kit/test command with no redirects."""
    shell, _ = split_heredocs(cmd)
    bare = mask_quotes(shell)
    hit = chip_mutator(cmd)
    if hit:
        return hit
    what = bash_write(cmd)
    if not what:
        return None
    segs = [x for x in SEGMENT.split(re.sub(r"\d*>&\d*-?|&>", "", bare)) if x.strip()]
    if segs and all(chip_bash_ok(x) for x in segs) and ">" not in bare:
        return None
    return what


VERIFIER_GIT_READ = set("status diff log show rev-parse rev-list ls-files ls-tree cat-file blame describe merge-base show-ref "
                        "for-each-ref diff-tree name-rev shortlog version help check-ignore count-objects".split())
VERIFIER_GIT_SKIP = {"--no-pager", "-P", "--paginate", "--no-optional-locks", "--no-replace-objects"}
VERIFIER_BRANCH_OK = {"-a", "-r", "-v", "-vv", "--list", "--show-current", "--contains", "--merged", "--no-merged"}


def verifier_git_ok(sub, args):
    """True when 'git <sub> <args>' only reads (allowlist; anything unknown is not ok)."""
    if sub in VERIFIER_GIT_READ:
        return not (sub in ("diff", "log", "show") and any(a.startswith(("--output", "-o")) for a in args))
    if sub == "checkout":
        return "--detach" in args and not any(a in ("-f", "--force", "-b", "-B", "--") for a in args)
    if sub == "worktree":
        return args[:1] == ["list"]
    if sub == "branch":
        return all(a in VERIFIER_BRANCH_OK or (i and args[i - 1] in ("--contains", "--merged", "--no-merged"))
                   for i, a in enumerate(args))
    if sub == "tag":
        return not args or args[0] in ("-l", "--list")
    if sub == "stash":
        return args[:1] in (["list"], ["show"])
    return False


def verifier_git(cmd):
    """Blunt word rule over the whole text (quotes, bash -c, $( ), backticks included): every 'git' word must be a read-only use, and 'alias' is denied. Prose like 'echo git' false-denies; accepted."""
    text = cmd.replace("\\\n", " ")
    if re.search(r"\balias\b", text):
        return "alias"
    # Variable indirection (G=git; $G commit) is a known accepted limit: a guard rail, and the verifier also works on a detached HEAD in a throwaway worktree.
    for m in re.finditer(r"\bgit\b", text):
        toks = [t.strip("'\"") for t in re.split(r"[;|&\n)`<]", text[m.end():], maxsplit=1)[0].split()]
        i = 0
        while i < len(toks) and toks[i].startswith("-"):
            t = toks[i]
            if t == "-C":
                i += 2
            elif t in VERIFIER_GIT_SKIP or re.match(r"--(git-dir|work-tree|namespace)=", t):
                i += 1
            else:
                return "git " + t
        sub = toks[i] if i < len(toks) else ""
        if not sub:
            return "git"  # no subcommand (delimiter, end of text, xargs git): can't be checked
        if not verifier_git_ok(sub, toks[i + 1:]):
            return "git " + sub
    return None


CONTROLLER_SPAWN = (SUPERVISOR_SPAWN - {"orchestrator", "kit-code:verifier", "verifier"}) | {"kit-core:devops", "devops"}
CONTROLLER_VERBS = {"spawn", "status", "checkin", "send", "stop", "land", "tidy", "talkdown", "nudge", "issues"}

# ---- hard no-gos for the agents that run on their own (supervisors and their subagents, devops, the controller,
# and any session in bypassPermissions): no force-push, no push to main, no reading secret files, no deleting
# branches the kit did not create, no skipping gates.
NOGO_AGENTS = {"controller", "supervisor", "devops", "kit-core:devops"}
MAIN_BRANCHES = {"main", "master"}
SECRET_OK = {".env.example", ".env.sample", ".env.template"}
SEGMENT = re.compile(r"&&|\|\||[;|\n&]")
GATE_SKIP = re.compile(r"(?<![\w-])(--no-verify|SKIP_REVIEW=|SKIP_VERIFY=|VERIFY_CHECKS_FILE[\x22']*\+?=|SKIP_TDD=|core\.hooksPath"
                       r"|REVIEWER=|kit\.reviewer)")


def git_out(cwd, *args, gitdir=None, worktree=None, strict=False):
    """stdout of `git -C cwd ...`, or None. strict=True lets an unusable path (NUL, lone surrogate: ValueError,
    UnicodeError) or a timeout raise, so a caller that must fail closed can tell it from "not a repo"."""
    import subprocess
    pre = (["--git-dir", gitdir] if gitdir else []) + (["--work-tree", worktree] if worktree else [])
    try:
        p = subprocess.run(["git", "-C", cwd, *pre, *args], capture_output=True, text=True, timeout=10)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        if strict:
            raise
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def kit_root(path):
    """The kit checkout D when `path` is in a repo nested at D/projects/<name> (or a worktree of one), else None."""
    if not isinstance(path, str):
        return None
    top = git_out(path, "rev-parse", "--show-toplevel")
    com = git_out(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
    for x in (top, os.path.dirname(com) if com else None):
        if not x or os.path.basename(os.path.dirname(x)) != "projects":
            continue
        d = os.path.dirname(os.path.dirname(x))
        t = git_out(d, "rev-parse", "--show-toplevel")
        if t and os.path.realpath(t) == os.path.realpath(d) and os.path.isfile(os.path.join(d, "agent-kit.sh")):
            return d
    return None


def run_dir(cwd):
    kit = kit_root(cwd)
    c = git_out(kit or cwd, "rev-parse", "--path-format=absolute", "--git-common-dir") if isinstance(cwd, str) else None
    return os.path.join(c, "agent-kit", "runs") if c else None


def session_role(event):
    """'@controller' for the main-checkout session the SessionStart hook marked, a part slug for a supervisor that ran
    `agent-kit.sh claim`, or None. Subagents share their session's id, so they carry its role too."""
    sid, rd = event.get("session_id"), run_dir(event.get("cwd"))
    if not isinstance(sid, str) or re.fullmatch(r"[\w-]+", sid) is None or rd is None:
        return None
    try:
        return open(os.path.join(rd, "sessions", sid)).read().strip() or None
    except OSError:
        return None


BUILDER_SPAWN = {"kit-code:reviewer", "kit-code:simplicity-reviewer", "kit-code:verifier", "kit-code:runner", "Explore"}


def part_record(event, role):
    """The part record <run dir>/<role>.json as a dict, or None."""
    rd = run_dir(event.get("cwd"))
    if not rd or not isinstance(role, str) or role == "@controller" or not re.fullmatch(r"[\w-]+", role):
        return None
    try:
        rec = json.load(open(os.path.join(rd, role + ".json")))
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def is_builder(rec):
    """A record with flow builder; a missing flow key means supervised (old records)."""
    return isinstance(rec, dict) and rec.get("flow") == "builder"


def builder_may_write(event, rec):
    """A builder session may Edit/Write only inside its recorded worktree or project worktree (realpath-checked).
    A recorded root that is not a git toplevel, or is the kit's main checkout, does not count."""
    ti = event.get("tool_input") or {}
    raw = ti.get("file_path") or ti.get("notebook_path")
    if not isinstance(raw, str) or not os.path.isabs(raw):
        return False
    real = os.path.realpath(raw)
    for k in ("worktree", "project_worktree"):
        wt = rec.get(k)
        if not isinstance(wt, str) or not os.path.isabs(wt) or not os.path.isdir(wt):
            continue
        wt = os.path.realpath(wt)
        top = git_out(wt, "rev-parse", "--show-toplevel")
        if not top or os.path.realpath(top) != wt:
            continue
        gd = git_out(wt, "rev-parse", "--path-format=absolute", "--git-dir")
        cd = git_out(wt, "rev-parse", "--path-format=absolute", "--git-common-dir")
        if not gd or not cd or os.path.realpath(gd) == os.path.realpath(cd):
            continue  # the main checkout of a repo, not a linked worktree
        if real.startswith(wt + os.sep):
            return True
    return False


def nested_worktree(cwd, proj, pw):
    """`pw` when it is a linked worktree (its own toplevel) of <kit>/<proj>, the kit being the one `cwd` is in; else None."""
    if not (isinstance(cwd, str) and isinstance(proj, str) and isinstance(pw, str) and os.path.isabs(pw)
            and re.fullmatch(r"projects/[\w.-]+", proj) and ".." not in proj.split("/") and os.path.isdir(pw)):
        return None
    com = git_out(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    kit = kit_root(cwd) or (os.path.dirname(com) if com else None)
    ktop = git_out(kit, "rev-parse", "--show-toplevel") if kit and os.path.isdir(kit) else None
    if not ktop or os.path.realpath(ktop) != os.path.realpath(kit) or not os.path.isfile(os.path.join(kit, "agent-kit.sh")):
        return None  # cwd is not in a kit checkout or one of its worktrees
    sub = os.path.join(kit, proj)
    want = git_out(sub, "rev-parse", "--path-format=absolute", "--git-common-dir") if sub and os.path.isdir(sub) else None
    top = git_out(pw, "rev-parse", "--show-toplevel")
    gd = git_out(pw, "rev-parse", "--path-format=absolute", "--git-dir")
    got = git_out(pw, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not (want and top and gd and got) or os.path.realpath(top) != os.path.realpath(pw):
        return None
    if os.path.realpath(got) != os.path.realpath(want) or os.path.realpath(gd) == os.path.realpath(got):
        return None  # another repo, or the project's main checkout
    return pw


def merge_gate(event, role):
    """Deny text when a supervisor's `gh pr merge` (any form: bash -c, after &&, --auto) lacks VERDICT PASS on HEAD, else None."""
    cmd = event["tool_input"].get("command", "")
    # Blunt on purpose: strip quotes and backslash-newline, then any `gh` word plus a `merge` word or `/merge`.
    # Shell variable indirection (g=gh; $g pr merge) is an accepted limit.
    norm = re.sub(r"\\\n|['\"]", "", cmd)
    if not (re.search(r"\bgh\b", norm) and re.search(r"\bmerge\b|/merge", norm)):
        return None
    # The one merge-related command allowed without a verdict: switching auto-merge off.
    if re.fullmatch(r"gh pr merge [^\s;&|<>$`()'\"\\]+(?: (?:-R|--repo) [^\s;&|<>$`()'\"\\]+)? --disable-auto", cmd.strip()):
        return None
    cwd, rec = event.get("cwd"), None
    rd = run_dir(cwd)
    if rd and role and role != "@controller" and re.fullmatch(r"[\w-]+", role):
        try:
            rec = json.load(open(os.path.join(rd, role + ".json")))
        except (OSError, ValueError):
            rec = None
    repo = cwd
    proj = rec.get("project") if isinstance(rec, dict) else None
    pw = rec.get("project_worktree") if isinstance(rec, dict) and proj else None
    if pw is not None or (is_builder(rec) and isinstance(proj, str) and proj.startswith("projects/")):
        # claim recorded the nested worktree: its HEAD is the PR head, wherever the session's cwd is.
        # A builder's nested record without one is denied (repo None).
        repo = nested_worktree(cwd, proj, pw)
        br = rec.get("branch")
        if repo and isinstance(br, str) and br and git_out(repo, "branch", "--show-current") != br:
            repo = None  # a worktree on another branch is not this part's PR head
    elif isinstance(cwd, str) and isinstance(proj, str) and proj \
            and not os.path.isabs(proj) and ".." not in proj.split("/"):
        top = git_out(cwd, "rev-parse", "--show-toplevel")
        sub = os.path.join(top, proj) if top else None
        sub_top = git_out(sub, "rev-parse", "--show-toplevel") if sub and os.path.isdir(sub) else None
        if sub_top and os.path.realpath(sub_top) == os.path.realpath(sub):
            repo = sub
    wt = rec.get("worktree") if isinstance(rec, dict) and proj and pw is None else None
    if isinstance(wt, str) and os.path.isabs(wt) and isinstance(cwd, str):
        wtop = git_out(wt, "rev-parse", "--show-toplevel") if os.path.isdir(wt) else None
        k = kit_root(wt) if wtop and os.path.realpath(wtop) == os.path.realpath(wt) else None
        c1 = git_out(k, "rev-parse", "--path-format=absolute", "--git-common-dir") if k else None
        c2 = git_out(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
        if c1 and c1 == c2:
            repo = wt
    head = git_out(repo, "rev-parse", "HEAD") if isinstance(repo, str) else None
    if is_builder(rec):
        why = []
        critical = rec.get("build") == "critical" or rec.get("verifier") == "independent"
        light = rec.get("build") == "light" and not critical
        review_ok = ("PASS", "self") if light else ("PASS",)
        if not (head and rec.get("review") in review_ok and rec.get("review_sha") == head):
            why.append("REVIEW PASS for the current HEAD (`agent-kit.sh report <slug> review=PASS review_sha=<HEAD>`"
                       + ("; a light part may report review=self" if light else "") + ")")
        if critical and not (head and rec.get("verdict") == "PASS" and rec.get("verdict_sha") == head):
            why.append("VERDICT PASS for the current HEAD (build critical or verifier independent; "
                       "`agent-kit.sh report <slug> verdict=PASS verdict_sha=<HEAD>`)")
        return ("gh pr merge for a builder part needs " + " and ".join(why) +
                " (record missing a key, FAIL, or another commit).") if why else None
    if head and isinstance(rec, dict) and rec.get("verdict") == "PASS" and rec.get("verdict_sha") == head:
        return None
    return ("gh pr merge needs VERDICT PASS for the current HEAD (record missing, no verdict, FAIL, or another commit). "
            "Run the verifier over the whole branch, then `agent-kit.sh report <slug> verdict=PASS verdict_sha=<HEAD>`.")


def kit_branches(cwd):
    """Branches the kit created: sup-* plus every branch a part record names."""
    names, rd = set(), run_dir(cwd)
    if rd and os.path.isdir(rd):
        for n in os.listdir(rd):
            if n.endswith(".json"):
                try:
                    r = json.load(open(os.path.join(rd, n)))
                except (OSError, ValueError):
                    continue
                if isinstance(r, dict) and isinstance(r.get("branch"), str):
                    names.add(r["branch"])
    return names


def is_secret(path):
    """A secret file name (.env, .env.*, *.pem, *.key), a brace form of one (.e{nv,x}), or a glob that matches .env or
    .env.local (`.e*`, `.en?`; as in bash, only a pattern with a literal leading dot reaches a dotfile). Over 64 brace
    words: names_secret, which runs first on every Bash token, already fails closed."""
    for alt in (_brace_alternatives(str(path)) or []) + [str(path)]:
        base = os.path.basename(alt.rstrip("/"))
        if base in SECRET_OK:
            continue
        if re.fullmatch(r"\.env(\..+)?|.+\.(pem|key)", base) or (
                base.startswith(".") and re.search(r"[*?[]", base) and (
                    len(base) > 64 or   # a longer glob fails closed: fnmatch is n**2 on `[`, no .env glob needs it
                    any(fnmatch.fnmatchcase(n, base) for n in (".env", ".env.local")))):
            return True
    return False


# ---- the owner's one secrets file, $HOME/.config/ops/secrets.env: off limits to every agent but Devops (agent_type
# devops or kit-core:devops, never the session role: subagents share it). Devops may only feed it to a secret store
# or a file outside any git work tree (devops_secret_shape); a PreToolUse hook never sees output, so the Read and Grep
# tools and plain printers stay denied for Devops too. A pattern match: a guard rail, not a sandbox.
DEVOPS_AGENTS = {"devops", "kit-core:devops"}
TREE_READERS = {"rg", "ag", "ack", "tar", "zip", "rsync", "scp"}   # read every file under their path arguments
SEARCHERS = {"grep", "egrep", "fgrep", "rg", "ag", "ack"}           # search the cwd when given no path
GREP_R = re.compile(r"-[a-zA-Z]*[rR][a-zA-Z]*|--recursive|--dereference-recursive|--directories=recurse")
RECURSIVE_FLAG = {"grep": GREP_R, "egrep": GREP_R, "fgrep": GREP_R,
                  "cp": re.compile(r"-[a-zA-Z]*[rRa][a-zA-Z]*|--recursive|--archive"),
                  "find": re.compile(r"-(?:exec|execdir|ok|okdir)")}


def secrets_file():
    return os.path.realpath(os.path.join(os.path.expanduser("~"), ".config", "ops", "secrets.env"))


def _expand(tok):
    """A token as the shell would see it: leading ~ and $HOME-style variables expanded (from the hook's env)."""
    return os.path.expandvars(os.path.expanduser(tok))


def _abs(tok, cwd):
    return os.path.normpath(os.path.join(cwd if isinstance(cwd, str) else "/", _expand(tok)))


def _spellings(sec):
    """Explicit spellings of the file that count wherever they appear (an interpreter string, a heredoc, a quoted arg)."""
    tail = "/.config/ops/secrets.env"
    return (sec, "~" + tail, "$HOME" + tail, "${HOME}" + tail)


@functools.lru_cache(maxsize=None)   # a long command repeats its words; each check costs lstat calls (realpath)
def names_secret(tok, cwd, sec):
    """True when a token (or the value of an --opt=value / NAME=value token) names the secrets file or its folder:
    by real path, symlink, glob, or a computed name inside that folder (~/.config/ops/$X)."""
    ops = os.path.dirname(sec)
    alts = _brace_alternatives(tok)
    if alts is None:
        return True   # too many alternatives to check: fail closed
    if alts != [tok]:
        return any(names_secret(x, cwd, sec) for x in alts)
    for t in {tok, tok.split("=", 1)[-1]}:
        if not t:
            continue
        if any(x in t for x in _spellings(sec)):
            return True
        e = _expand(t)
        dyn = re.search(r"[$`]", e)
        for base in (cwd, "/"):   # an unusable cwd (NUL, lone surrogate) leaves the absolute spellings to check
            try:
                if dyn:   # computed: the literal folder before the first $ or `
                    pre = e[:dyn.start()]
                    if pre and os.path.realpath(_abs(pre if pre.endswith("/") else os.path.dirname(pre) or ".", base)) == ops:
                        return True
                    break
                p = _abs(t, base)
                if re.search(r"[*?\[]", t):
                    if fnmatch.fnmatchcase(sec, os.path.join(os.path.realpath(os.path.dirname(p)), os.path.basename(p))):
                        return True
                elif os.path.realpath(p) in (sec, ops):
                    return True
                break
            except (ValueError, OSError):
                if base == "/":
                    return True   # the token itself is an unusable path: it cannot be checked, fail closed
    return False


def _brace_alternatives(tok, limit=64):
    """The words a bash brace expression ({a,b}) stands for, innermost first; None past `limit` words. A stack, not
    recursion: thousands of groups must not overflow the call stack."""
    todo, out = [tok], []
    while todo:
        w = todo.pop()
        m = next((g for g in re.finditer(r"\{([^{}]*)\}", w) if "," in g.group(1)), None)   # linear: {[^{}]*,[^{}]*} is n**2 on `{,,,`
        if not m:
            out.append(w)
            continue
        if len(todo) + len(out) + m.group(1).count(",") + 1 > limit:   # before building them: n words of n chars
            return None
        todo += [w[:m.start()] + alt + w[m.end():] for alt in reversed(m.group(1).split(","))]
    return out


def _ancestor(path, sec):
    try:
        p = os.path.realpath(path)
    except (ValueError, OSError):
        return True
    return sec.startswith(p.rstrip(os.sep) + os.sep)


def _in_ops(d, sec):
    try:
        return isinstance(d, str) and os.path.realpath(d) == os.path.dirname(sec)
    except (ValueError, OSError):
        return False


def _tree_read(toks, cwd, sec):
    """True when the command reads a whole folder that holds the secrets file."""
    b = os.path.basename(toks[0])
    flag = RECURSIVE_FLAG.get(b)
    if b not in TREE_READERS and not (flag and any(flag.fullmatch(t) for t in toks[1:])):
        return False
    paths = [t for t in toks[1:] if not t.startswith("-")]
    if any(_ancestor(_abs(t, cwd), sec) for t in paths):
        return True
    return b in SEARCHERS and isinstance(cwd, str) and _ancestor(cwd, sec)


@functools.lru_cache(maxsize=None)   # each eval's words are a suffix of the last: without it `eval eval ...` is n**4
def secret_touch(cmd, cwd, sec, depth=0):
    """True when the Bash command names the secrets file or its folder, runs inside that folder, or reads a folder
    above it recursively. Prose that only mentions ops/secrets.env (a commit message, a repo path) does not count."""
    if any(x in cmd for x in _spellings(sec)):
        return True
    shell, _ = split_heredocs(cmd)
    box = cwd
    for seg in split_segments(shell):
        seg = seg.strip().lstrip("({!").rstrip(")}").strip()
        try:
            toks = shlex.split(seg)
        except ValueError:
            toks = seg.split()
        toks = [t for t in (re.sub(r"^\d?[<>]+&?", "", t) for t in toks) if t]
        if not toks:
            continue
        if _in_ops(box, sec):
            return True   # anything run inside the folder ($(ls), xargs, ${f}ets.env) can reach the file
        if toks[0] in ("cd", "pushd") and len(toks) > 1:
            d = [t for t in toks[1:] if not t.startswith("-")]
            if d:
                box = _abs(d[0], box)
            continue
        subs = code_strings(toks, every_eval=True) if depth < 4 else []
        if len(subs) > 32:
            return True   # more code strings than can be checked before the hook times out: fail closed
        if any(secret_touch(sub, box, sec, depth + 1) for sub in subs):
            return True
        if any(names_secret(t, box, sec) for t in toks) or _tree_read(toks, box, sec):
            return True
    return False


SECRET_FILTERS = {"cat", "grep", "egrep", "cut", "tr", "head", "tail"}   # read and transform, write nothing
SECRET_META = {"ls", "stat", "test", "["}   # never show the content (chmod only to 600/400, below)
STDERR_OK = re.compile(r"2>(?:/dev/null|&1)")


def _pipeline(cmd):
    """The stages of a one-line `a | b | c` command, or None when it has any other operator, a newline, a heredoc,
    a substitution or a subshell (all outside quotes)."""
    stages, cur, q, i = [], [], None, 0
    while i < len(cmd):
        c = cmd[i]
        if q:
            if c == "\\" and q == '"' and i + 1 < len(cmd):
                cur.append(c)
                i += 1
            elif c == q:
                q = None
            elif q == '"' and c in "$`":
                return None
        elif c in "'\"":
            q = c
        elif c == "\\" or c in ";&\n\r()`<" or (c == "$" and cmd[i + 1:i + 2] == "("):
            if not (c == "&" and cmd[i - 1:i] == ">"):   # >&N is checked per stage
                return None
        elif c == ">" and not re.search(r"(?:^|\s)\d?>?$", cmd[:i]):
            return None   # a redirect glued to a word (x>&2, 'K'>/dev/stderr) hides from the per-token scan
        elif c == "|":
            if cmd[i + 1:i + 2] in ("|", "&"):
                return None
            stages.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(c)
        i += 1
    if q:
        return None
    stages.append("".join(cur))
    return stages


def _link_hops(p, limit=40):
    """The path, every symlink target on the way (parent links resolved), and the final real path. realpath alone
    is not enough: /dev/stderr resolves to the hook's own fd 2, which differs from the command's."""
    hops = [p]
    for _ in range(limit):
        q = os.path.join(os.path.realpath(os.path.dirname(p)), os.path.basename(p))
        hops.append(q)
        if not os.path.islink(q):
            break
        p = os.path.normpath(os.path.join(os.path.dirname(q), os.readlink(q)))
        hops.append(p)
    return hops + [os.path.realpath(p)]


def _outside_repos(path, cwd, sec):
    """True when a write target is a plain path outside every git work tree (and not a device or the file itself)."""
    if re.search(r"[$`*?\[\x00]", path):
        return False
    p = os.path.realpath(_abs(path, cwd))   # a symlink (even a dangling one) is judged by where it points
    if p == sec or any(h.startswith(("/dev/", "/proc/", "/sys/")) for h in _link_hops(_abs(path, cwd))):
        return False
    d = p
    while not os.path.isdir(d) and d != os.path.dirname(d):
        d = os.path.dirname(d)
    return git_out(d, "rev-parse", "--show-toplevel") is None and git_out(d, "rev-parse", "--git-dir") is None


def _sink(toks):
    """True for a secret store that reads the value from stdin (or gh secret set -f <file>)."""
    t = toks[1:] if toks and toks[0] in ("npx", "bunx") else toks
    if t[:1] and re.fullmatch(r"wrangler(@[\w.-]+)?", t[0]) and t[1:3] == ["secret", "put"]:
        return True
    if t[:3] == ["gh", "secret", "set"]:
        return not any(a in ("-b", "--body", "--no-store") or a.startswith(("--body=", "-b")) for a in t[3:])
    return t[:3] == ["docker", "secret", "create"] and t[-1:] == ["-"]


def devops_secret_shape(cmd, cwd, sec):
    """Why a Devops command that names the secrets file is not one of the allowed shapes, or None when it is.
    Allowed: `<filters> | <secret store>`; `<filters> > <file outside any repo>`; `cp|install FILE <outside>`;
    names only (`cut -d= -f1`); metadata (ls, stat, test, chmod). Filters: cat grep cut tr head tail."""
    stages = _pipeline(cmd.strip())
    if stages is None:
        return "a chained, multi-line or substituted command; use one plain pipeline"
    parsed = []
    for st in stages:
        try:
            toks = shlex.split(st)
        except ValueError:
            return "an unparseable command"
        toks = [t for t in toks if not STDERR_OK.fullmatch(t)]
        out = None
        for k, t in enumerate(toks):
            m = re.fullmatch(r"(\d*)(>>?)(.*)", t)
            if m:
                if m.group(1) not in ("", "1") or out is not None:
                    return "a redirect other than one stdout redirect and 2>/dev/null"
                out = m.group(3) or (toks[k + 1] if k + 1 < len(toks) else "")
                if not out or out.startswith("&"):
                    return "stdout sent to another stream (>&2 reaches the transcript)"
                toks = toks[:k] + toks[k + (1 if m.group(3) else 2):]
                break
        if not toks or ASSIGN.fullmatch(toks[0]):
            return "an environment assignment or empty stage"
        parsed.append((toks, out))
    last, out = parsed[-1]
    for toks, o in parsed[:-1]:
        if toks[0] not in SECRET_FILTERS or o is not None:   # bare names only: /tmp/cat or ./grep could be anything
            return f"{toks[0]} in a pipeline; only {', '.join(sorted(SECRET_FILTERS))} may come before the sink"
    b = last[0]
    if len(parsed) == 1 and out is None and (b in SECRET_META or b == "chmod" and last[1:2] in (["600"], ["0600"], ["400"], ["0400"])):
        return None
    if len(parsed) == 1 and b in ("cp", "install") and out is None:
        args = _copy_args(last)
        if args and len(args) == 2 and _outside_repos(args[-1], cwd, sec):
            return None
        return f"{b} into a git work tree or to an unchecked place; copy only to a plain path outside every repo"
    if _sink(last):
        return None if out is None or _outside_repos(out, cwd, sec) else "a sink whose output goes into a repo"
    if b not in SECRET_FILTERS:
        return f"{last[0]} at the end of the pipeline; end with a secret store or a redirect outside every repo"
    if out is not None:
        return None if _outside_repos(out, cwd, sec) else f"a write to {out}, inside a git work tree or a device"
    if len(parsed) == 1 and b == "grep" and _grep_count(last):
        return None   # a count or an exit code, never a line
    return "a command that prints the values to the transcript"


def _copy_args(toks):
    """The paths of `cp [-p] SRC DEST` or `install [-p] [-m MODE] SRC DEST`, or None for any other option
    (-t names the target first, -r copies a tree, -o/-g change owners)."""
    args, it = [], iter(toks[1:])
    for t in it:
        if t in ("-p", "--preserve"):
            continue
        if toks[0] == "install" and t == "-m":
            next(it, None)
        elif toks[0] == "install" and (t.startswith("--mode=") or re.fullmatch(r"-m\d+", t)):
            continue
        elif t.startswith("-"):
            return None
        else:
            args.append(t)
    return args


def _grep_count(toks):
    """True for a grep that prints only a count or nothing (-c / -q), with no option that adds lines or files."""
    flags = set()
    for t in toks[1:]:
        if t in ("--count", "--quiet", "--silent"):
            flags.add("c")
        elif re.fullmatch(r"-[cqEFxwis]+", t):
            flags |= set(t[1:])
        elif t.startswith("-"):
            return False
    return bool(flags & {"c", "q"})


def secrets_problem(event, agent):
    """Deny text for a tool call that touches the owner's secrets file, or None."""
    sec = secrets_file()
    tool, ti, cwd = event.get("tool_name"), event.get("tool_input") or {}, event.get("cwd")
    devops = event.get("agent_type") in DEVOPS_AGENTS
    only = ("The owner's secrets file (~/.config/ops/secrets.env) is for the devops agent only "
            f"(blocked: {tool} by {agent or 'this session'}). If the work needs a secret, stop and report it as a blocker.")
    recipe = ("Devops uses ~/.config/ops/secrets.env only by piping it into a secret store (`grep '^K=' FILE | cut -d= -f2- | "
              "wrangler secret put K`, `gh secret set -f FILE`) or into a file outside any git work tree; never "
              "printed, never written into a repo (blocked: {}).")
    if tool == "Bash":
        cmd = ti.get("command", "")
        if not isinstance(cmd, str) or not secret_touch(cmd, cwd, sec):
            return None
        if not devops:
            return only
        try:
            why = devops_secret_shape(cmd, cwd, sec)
        except Exception as e:   # fail closed: a command the shape check cannot read is not allowed near the file
            why = f"a command the guard could not check ({type(e).__name__})"
        return recipe.format(why) if why else None
    paths = [ti.get(k) for k in ("file_path", "path", "notebook_path") if isinstance(ti.get(k), str)]
    if tool == "Grep" and not paths and isinstance(cwd, str):
        paths = [cwd]
    for p in paths:
        try:
            real = os.path.realpath(_abs(p, cwd))
        except (ValueError, OSError):
            continue
        if real == sec:
            if tool in EDIT_TOOLS:
                return f"No agent edits the owner's secrets file (blocked: {tool}); only the owner changes it."
            if not devops:
                return only
            if tool == "Glob":
                continue   # names only
            return recipe.format(f"the {tool} tool on the file")
        if tool == "Grep" and _ancestor(real, sec):
            return recipe.format("a Grep over its folder") if devops else only
        if tool == "Glob" and not devops and real == os.path.dirname(sec):
            return only
    return None


def _join_dir(base, d):
    """The directory a `git -C d` or `cd d` lands in, relative to base (unchanged when unknown)."""
    if not isinstance(base, str):
        return d
    return os.path.normpath(os.path.join(base, os.path.expanduser(d)))


# ---- project CI: a repo nested at <kit>/projects/<name> pushes only with the kit's CI committed (agent-kit.sh ci).
# Checked in the tree being pushed, not the work tree, so untracked CI files do not count. Offline: git only.
CI_FILES = (".githooks/pre-commit", ".githooks/pre-push", "scripts/verify.sh", "scripts/independent-review.sh",
            ".github/workflows/greenlight.yml")
CI_JOBS = ("gitleaks", "verify")


def project_ci_problem(cwd, revs):
    """Why a push from cwd lacks the project CI, or None. revs: the local revisions being pushed."""
    if not isinstance(cwd, str) or kit_root(cwd) is None:
        return None
    fix = "run ./agent-kit.sh ci <project> from the kit root and commit the files it writes"
    if git_out(cwd, "config", "--get", "core.hooksPath") != ".githooks":
        return f"a push from a kit project whose git hooks are off (core.hooksPath is not .githooks; {fix})"
    for rev in revs or ["HEAD"]:
        if git_out(cwd, "rev-parse", "--verify", "--quiet", rev + "^{commit}") is None:
            rev = "HEAD"
        for f in CI_FILES:
            if git_out(cwd, "cat-file", "-e", f"{rev}:{f}") is None:
                return f"a push of {rev} from a kit project without its CI ({f} is not committed; {fix})"
        wf = git_out(cwd, "show", f"{rev}:.github/workflows/greenlight.yml") or ""
        for j in CI_JOBS:
            if not re.search(rf"(?m)^  {j}:[ \t]*(#.*)?$", wf):
                return f"a push of {rev} from a kit project whose greenlight.yml has no {j!r} job ({fix})"
    return None


# ---- the one main push agents may make: the first push of main from a kit project (<kit>/projects/<name>) to a
# GitHub remote with no refs at all. The whole command must be `[cd <dir> && ]git [-C <dir>] push <args>`
# with literal names, so the guard sees the directory the push really runs in. Everything else fails closed.
FIRST_PUSH_OPTS = {"-u", "--set-upstream"}
FIRST_PUSH_REFS = {"main", "main:main", "HEAD:main"}
FIRST_PUSH_TIMEOUT = 10
FIRST_PUSH_REMOTE_KEYS = {"url", "fetch"}   # any other remote.<name>.* key (pushurl, uploadpack, ...) denies
FIRST_PUSH_SHAPE = re.compile(r"(?:cd[ \t]+(?P<cd>[\w./+@-]+)[ \t]*&&[ \t]*)?git(?:[ \t]+-C[ \t]+(?P<c>[\w./+@-]+))?[ \t]+push(?:[ \t]+[\w./:@+-]+)*")
# the effective fetch and push URL (after insteadOf): GitHub over https or ssh only
FIRST_PUSH_URL = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+|(?:ssh://git@github\.com/|git@github\.com:)[\w.-]+/[\w.-]+")
# session env that changes the transport or config: while any is set the exception is off, since the guard's checks
# and the push would both see it and cannot be told apart from a split view
FIRST_PUSH_BAD_ENV = re.compile(r"GIT_SSH|GIT_SSH_COMMAND|GIT_SSH_VARIANT|GIT_ASKPASS|GIT_CONFIG(_.*)?")
# config that changes the transport, so ls-remote and the push could reach different places, or pushes more
FIRST_PUSH_BAD_KEYS = ("core.sshcommand", "core.gitproxy", "ssh.", "submodule.", "url.")


def first_push_shape(shell):
    """True when the whole command is `[cd <dir> && ]git [-C <dir>] push <args>` with plain dirs (no `..`, no `-`)."""
    m = FIRST_PUSH_SHAPE.fullmatch(shell.strip(" \t"))   # one line only: a newline or CR is another command
    return m is not None and all(d is None or (not d.startswith("-") and ".." not in d.split("/")) for d in (m["cd"], m["c"]))


def _ls_remote(top, remote, *patterns):
    """`git ls-remote <remote> <patterns>` as {ref: sha}, or None on any error or after the timeout. Runs in its own
    process group with stdin closed and no terminal prompts; on timeout the whole group is killed so no helper holds
    the hook."""
    import signal
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    p = subprocess.Popen(["git", "-C", top, "ls-remote", remote, *patterns], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True, env=env, start_new_session=True)
    try:
        out, _ = p.communicate(timeout=FIRST_PUSH_TIMEOUT)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        return None
    if p.returncode != 0:
        return None
    return {ref: sha for sha, ref in (ln.split("\t", 1) for ln in out.splitlines() if "\t" in ln)}


def remote_is_empty(top, remote):
    """True only when `git ls-remote <remote>` exits 0 and lists nothing within the timeout."""
    return _ls_remote(top, remote) == {}


def first_push_ok(args, cwd, current):
    """True only for the first push of main from a kit project to an empty remote; any doubt or error is False.
    args: the push arguments; current(): the checked-out branch."""
    try:
        return _first_push_ok(args, cwd, current)
    except Exception:
        return False


def _first_push_ok(args, cwd, current):
    if any(FIRST_PUSH_BAD_ENV.fullmatch(k) for k in os.environ):
        return False
    if not isinstance(cwd, str) or any(a.startswith("-") and a not in FIRST_PUSH_OPTS for a in args):
        return False
    pos = [a for a in args if not a.startswith("-")]
    ref = pos[1] if len(pos) > 1 else None
    if len(pos) > 2 or (ref is not None and ref not in FIRST_PUSH_REFS):
        return False
    if ref in (None, "HEAD:main") and current() != "main":
        return False
    top, kit = git_out(cwd, "rev-parse", "--show-toplevel", strict=True), kit_root(cwd)
    if not top or not kit or os.path.dirname(os.path.realpath(top)) != os.path.realpath(os.path.join(kit, "projects")):
        return False
    common = git_out(top, "rev-parse", "--path-format=absolute", "--git-common-dir", strict=True)
    if not common or os.path.realpath(common) != os.path.realpath(os.path.join(top, ".git")):
        return False   # a worktree (of the kit or of another repo) placed under projects/ is not a project

    def cfg(*a):
        return git_out(top, "config", *a, strict=True)
    if ref is None:   # a bare push: where it goes and what it pushes come from config
        if cfg("push.default") not in (None, "simple", "current") or cfg("branch.main.merge") not in (None, "refs/heads/main"):
            return False
    remote = pos[0] if pos else (cfg("branch.main.pushRemote") or cfg("remote.pushDefault") or cfg("branch.main.remote")
                                 or "origin")
    if remote not in (git_out(top, "remote", strict=True) or "").split():
        return False
    urls = [git_out(top, "remote", "get-url", *push, "--all", remote, strict=True) for push in ((), ("--push",))]
    if any(u is None or len(u.splitlines()) != 1 for u in urls) or urls[0] != urls[1] \
            or not FIRST_PUSH_URL.fullmatch(urls[0]):
        return False
    listing = cfg("--list")
    if listing is None:
        return False
    keys = [ln.split("=", 1)[0] for ln in listing.splitlines()]
    if any(k.startswith(f"remote.{remote}.") and k[len(remote) + 8:].lower() not in FIRST_PUSH_REMOTE_KEYS for k in keys):
        return False
    low = [k.lower() for k in keys]
    if any(k.startswith(FIRST_PUSH_BAD_KEYS) and not k.endswith(".insteadof") or k.endswith(".proxy")
           or k.startswith("protocol.") and k.endswith("allow") for k in low):
        return False
    if cfg("--type=bool", "push.followTags") not in (None, "false") or cfg("push.recurseSubmodules") not in (None, "no") \
            or cfg("--get-all", "push.pushOption") is not None:
        return False
    return remote_is_empty(top, remote)


DEVOPS_DELETE_OPTS = {"-d", "--delete", "-q", "--quiet", "-v", "--verbose", "-n", "--dry-run"}


def devops_delete_problem(cwd, branch, remote, gitdir=None, worktree=None):
    """Why Devops may not delete `branch` (on `remote`, or locally when remote is None), or None: never main/master,
    and a tag deleted/<branch>/<date> must point at the branch tip (on the remote for a remote delete). The guard runs
    before the command, so tagging and deleting in one command is denied."""
    if branch in MAIN_BRANCHES:
        return f"deleting {branch} (main changes only through merged PRs)"
    hint = (f"tag it first, in its own command: git tag deleted/{branch}/<YYYY-MM-DD> {branch}"
            + (f" && git push {remote} deleted/{branch}/<YYYY-MM-DD>" if remote else ""))
    if not re.fullmatch(r"[\w][\w./-]*", branch) or ".." in branch or (remote and not re.fullmatch(r"[\w][\w.-]*", remote)):
        return f"deleting {branch!r}: use a literal branch and remote name"
    if not isinstance(cwd, str):
        return f"deleting branch {branch!r} before its tag deleted/{branch}/<date> ({hint})"
    try:
        if remote is None:
            tip = git_out(cwd, "rev-parse", "--verify", "-q", f"refs/heads/{branch}^{{commit}}", gitdir=gitdir, worktree=worktree)
            refs = git_out(cwd, "for-each-ref", "--format=%(objectname) %(*objectname)", f"refs/tags/deleted/{branch}/",
                           gitdir=gitdir, worktree=worktree) or ""
            tags = set(refs.split())
        else:
            if gitdir or worktree:
                return f"deleting remote branch {branch!r} with --git-dir/--work-tree (run it from the repo)"
            url = git_out(cwd, "remote", "get-url", "--push", remote)   # where the delete really goes
            got = _ls_remote(cwd, url, f"refs/heads/{branch}", f"refs/tags/deleted/{branch}/*") if url else None
            got = got or {}
            tip = got.get(f"refs/heads/{branch}")
            tags = {sha for ref, sha in got.items() if ref.startswith(f"refs/tags/deleted/{branch}/")}
    except (ValueError, OSError):
        tip, tags = None, set()
    if tip and tip in tags:
        return None
    where = f"on {remote} " if remote else ""
    return f"deleting branch {branch!r} before a tag deleted/{branch}/<date> {where}points at its tip ({hint})"


def _git_long(a, *full):
    """True when option `a` is one of the long options `full` (with or without =value) or an abbreviation of one:
    git takes any unique prefix (--mirr is --mirror). An ambiguous prefix counts too; git rejects it anyway."""
    name = a.split("=", 1)[0]
    return len(name) > 2 and name.startswith("--") and any(f.startswith(name) or name.startswith(f) for f in full)


def push_problem(toks, cwd, gitdir=None, worktree=None, branch=None, plain=False, devops=False):
    """branch: the branch an earlier `git checkout -b` in the same command will leave checked out, "?" when an earlier
    checkout/switch makes it unknowable, None to ask git. plain: the whole command is a plain push
    (first_push_shape), the only form the first-push exception (first_push_ok) considers."""
    i = toks.index("push")
    args = toks[i + 1:]
    opts = [a for a in args if a.startswith("-")]
    pos = [a for a in args if not a.startswith("-")]
    if any(_git_long(a, "--force", "--mirror")
           or (re.fullmatch(r"-[a-zA-Z]*f[a-zA-Z]*", a) is not None) for a in opts):
        return "a force-push"
    if any(_git_long(a, "--all", "--branches") for a in opts):
        return "a push of every local branch (that includes main)"
    if any(_git_long(a, "--prune") for a in opts):
        return "a push with --prune (it deletes remote branches the command does not name)"
    refs = pos[1:]
    if any(r.startswith("+") for r in refs):
        return "a force-push (+refspec)"
    if any("*" in r for r in refs):
        return "a push with a glob refspec (it can reach main or many branches; use literal names)"
    deleting = any(re.fullmatch(r"-[a-np-zA-Z]*d[a-zA-Z]*", a) for a in opts) or any(_git_long(a, "--delete") for a in opts)
    if devops and (deleting or any(r.startswith(":") for r in refs)) and any(o not in DEVOPS_DELETE_OPTS for o in opts):
        return "an option on a Devops branch delete (only -d/--delete, -q, -v, -n); name the remote first, literally"
    literal = "use a literal branch name"
    if any(re.search(r"[$`]", t) for t in pos):
        return f"a push whose remote or branch is computed by the shell ({literal})"

    def current():
        if branch == "?":
            return "?"
        if branch:
            return branch
        return git_out(cwd, "branch", "--show-current", gitdir=gitdir, worktree=worktree, strict=True) if isinstance(cwd, str) else None

    def resolve(name):
        """The branch a symbolic target (@, HEAD, HEAD~0) names, or None when it cannot be told."""
        m = re.fullmatch(r"(@|HEAD)(?:[~^]0)*", name)
        if m:
            cur = current()
            if cur == "?":
                return "?"
            if cur:
                return cur
            out = git_out(cwd, "rev-parse", "--abbrev-ref", "HEAD", gitdir=gitdir, worktree=worktree, strict=True) if isinstance(cwd, str) else None
            return out if out and out != "HEAD" else None
        return None

    def first_push():
        return plain and branch is None and gitdir is None and worktree is None and first_push_ok(args, cwd, current)

    for r in refs:
        src, _, dst = r.rpartition(":") if ":" in r else ("", "", r)
        dst = re.sub(r"^refs/heads/", "", dst)
        if deleting or (":" in r and src == ""):
            if devops:   # Devops may delete any branch but main once its deleted/<branch>/<date> tag is on that remote
                why = devops_delete_problem(cwd, dst, pos[0], gitdir, worktree)
                if why:
                    return why
            elif dst not in kit_branches(cwd) and not dst.startswith("sup-"):
                return f"deleting remote branch {dst!r}, which the kit did not create"
        elif dst in MAIN_BRANCHES:
            if not first_push():
                return f"a direct push to {dst}"
        elif dst.startswith(("HEAD", "@")) or re.search(r"[~^@]", dst):
            got = resolve(dst)
            if got is None:
                return f"a push to {dst!r}, which cannot be resolved ({literal})"
            if got == "?":
                return f"a push of {dst} after a checkout/switch earlier in the command ({literal})"
            if got in MAIN_BRANCHES:
                return f"a push of {dst}, which is {got}"
    if not refs and not deleting:
        cur = current()
        if cur == "?":
            return "a bare push after a checkout/switch earlier in the command (use a literal branch name)"
        if cur in MAIN_BRANCHES and not first_push():
            return f"a push from {cur} (main changes only through merged PRs)"
    if deleting or gitdir or worktree:
        return None
    revs = []
    for r in refs:
        src = r.rpartition(":")[0] if ":" in r else r
        if src and not re.search(r"[~^@]", src) and not src.startswith("HEAD"):
            revs.append(src)
    return project_ci_problem(cwd, revs)


SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}


def split_segments(shell):
    """Split on && || ; | & and newlines, but not inside quotes (so `sh -c 'cd d && git push'` stays one command)."""
    out, cur, q, i = [], [], None, 0
    while i < len(shell):
        c = shell[i]
        if q:
            cur.append(c)
            if c == "\\" and q == '"' and i + 1 < len(shell):
                i += 1
                cur.append(shell[i])
            elif c == q:
                q = None
        elif c in "'\"":
            q = c
            cur.append(c)
        elif c == "\\" and i + 1 < len(shell):
            cur.append(c + shell[i + 1])
            i += 1
        elif c in ";|&\n":
            out.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    out.append("".join(cur))
    return out


def _is_git(t):
    return t == "git" or t.endswith("/git")


def _git_args(g, cwd, gitdir, worktree):
    """Skip git's global options. Returns (subcommand args, -C dir, git dir, work tree, -c settings)."""
    confs = []
    while g and g[0].startswith("-"):
        o = g[0]
        if o in ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path") and len(g) > 1:
            if o == "-C":
                cwd = _join_dir(cwd, g[1])
            elif o == "-c":
                confs.append(g[1])
            elif o == "--git-dir":
                gitdir = g[1]
            elif o == "--work-tree":
                worktree = g[1]
            g = g[2:]
            continue
        if o.startswith("--git-dir="):
            gitdir = o.split("=", 1)[1]
        elif o.startswith("--work-tree="):
            worktree = o.split("=", 1)[1]
        g = g[1:]
    return g, cwd, gitdir, worktree, confs


KNOWN_GIT = set("""add am annotate apply archive bisect blame branch bundle cat-file check-ignore checkout cherry cherry-pick clean clone
commit config count-objects describe diff difftool fetch for-each-ref format-patch fsck gc grep help init log ls-files ls-remote
ls-tree maintenance merge merge-base mergetool mv name-rev notes pull push range-diff read-tree rebase reflog remote repack replace
request-pull reset restore rev-list rev-parse revert rm shortlog show show-branch show-ref sparse-checkout stash status submodule
switch symbolic-ref tag update-index update-ref var verify-commit version whatchanged worktree write-tree""".split())
# Commands that only read or print their arguments: `grep -rn git push plugins` is a search, not a push. Everything
# else (timeout, stdbuf, setsid, any future wrapper) still counts when `git push` follows it.
INERT = {"grep", "egrep", "fgrep", "rg", "ag", "ack", "echo", "printf", "cat", "less", "more", "head", "tail", "wc",
         "sed", "awk", "man", "which", "type", "whereis", "ls", "diff", "cmp", "sort", "uniq"}
PUSH_WORD = re.compile(r"(?<![\w-])push(?![\w-])")
BRACES = re.compile(r"\{[^{}]*(?:,|\.\.)[^{}]*\}")
DYN = re.compile(r"[$`]")
ASSIGN = re.compile(r"([A-Za-z_]\w*)=(.*)", re.S)
TOOL = []      # tool_name of the call being checked


def _walk(cmd, cwd, push_only, depth=0, state=None):
    """state: "branch" (set by an earlier `git checkout/switch` in the same chain: a name, or "?" when unknowable),
    "env" (GIT_DIR / GIT_WORK_TREE set earlier in the chain), "dyn" (an earlier command word or cd dir was computed),
    "left" (characters the nested walks below may still read: each level holds the next, so walking it per level
    multiplies the work; past the budget the guard fails closed before the hook times out)."""
    state = {} if state is None else state
    state.setdefault("env", {})
    state.setdefault("left", len(cmd) + 100_000)
    if depth:
        state["left"] -= len(cmd)
        if state["left"] < 0:
            return "a command with more nested shell code (sh -c, eval, piped to a shell) than can be checked; run a script file"
    shell, bodies = split_heredocs(cmd)
    if not push_only and GATE_SKIP.search(shell):
        return "skipping a gate (--no-verify, SKIP_REVIEW/SKIP_VERIFY/SKIP_TDD, REVIEWER=, kit.reviewer, VERIFY_CHECKS_FILE=, core.hooksPath)"
    box = [cwd]
    if depth == 0:
        state["shape"] = first_push_shape(shell)
    for seg in split_segments(shell):
        try:
            what = _seg(seg, box, push_only, depth, state)
        except Exception as e:   # fail closed on a push, stay out of the way of everything else
            if not PUSH_WORD.search(seg):
                continue
            return f"an error while checking this push ({type(e).__name__}); use a literal branch name in a plain repo path"
        if what:
            return what
    if depth < 4 and stdin_shell(shell):
        # a shell reading stdin runs the heredoc bodies and the words piped to it (`echo git push -f x | sh`)
        words = [_words(seg) for seg in split_segments(shell)]
        parts = [p for w in words for t in w for p in t.split("<<<")]   # each here-string of a chain (`bash<<<a<<<b`)
        for code in [bodies] + [" ".join(w[1:]) for w in words] + [p for p in parts if re.search(r"[\s;&|]", p)]:
            what = _walk(code, box[0], push_only, depth + 1, state)
            if what:
                return what
    return None


def _words(seg):
    seg = seg.strip()
    while seg[:1] in ("(", "{", "!"):
        seg = seg[1:].strip()
    if "(" not in seg and "{" not in seg:
        seg = seg.rstrip(") }").rstrip()
    try:
        return shlex.split(seg)
    except ValueError:
        return seg.split()


def _seg(seg, box, push_only, depth, state):
    cwd = box[0]
    toks = _words(seg)
    if not push_only:
        for t in toks:
            if is_secret(re.sub(r"^[<>]+|^\d?>&?", "", t)):
                return f"touching a secret file ({os.path.basename(t)})"
    if not toks:
        return None
    # assignments across the chain: GIT_DIR=x, export GIT_DIR=x, declare -x GIT_WORK_TREE=x, unset GIT_DIR
    decl = toks[0] in ("export", "declare", "typeset", "readonly", "local", "unset")
    if decl or all(ASSIGN.fullmatch(t) for t in toks):
        for t in toks[1:] if decl else toks:
            m = ASSIGN.fullmatch(t)
            if toks[0] == "unset":
                state["env"].pop(t, None)
            elif m and m.group(1) in ("GIT_DIR", "GIT_WORK_TREE"):
                state["env"][m.group(1)] = m.group(2)
        return None
    has_push = "push" in toks
    first = next((t for t in toks if not ASSIGN.fullmatch(t)), None)
    if toks[0] in ("cd", "pushd") and len(toks) > 1:
        d = [t for t in toks[1:] if not t.startswith("-")]
        if d and DYN.search(d[0]):
            state["dyn"] = True
        elif d:
            box[0] = _join_dir(cwd, d[0])
        return None
    if has_push:
        pi = toks.index("push")
        if state.get("dyn") or any(DYN.search(t) for t in toks[:pi] if not ASSIGN.fullmatch(t) or t.split("=", 1)[0] in ("GIT_DIR", "GIT_WORK_TREE")):
            return "a push whose command or directory is computed by the shell (use a literal command and path)"
    elif first is not None and DYN.search(first):
        state["dyn"] = True
        if not is_shell(first):   # $SHELL -c '...': its code string is still read below
            return None
    # code run from a string: sh -c '...', $SHELL -c '...', eval '...' (behind any wrapper)
    for sub in code_strings(toks) if depth < 4 else []:
        what = _walk(sub, cwd, push_only, depth + 1, state)
        if what:
            return what
    # a git command anywhere in the segment, behind any wrapper: the first `git` token
    gi = next((i for i, t in enumerate(toks) if _is_git(t)), None)
    if first is not None and os.path.basename(first) in INERT and not DYN.search(seg):
        gi = None
    if gi is None:
        if toks[:3] == ["gh", "repo", "delete"] and not push_only:
            return "deleting a repository"
        return None
    before = toks[:gi]
    envs = dict(state["env"])
    envs.update(dict(m.groups() for m in (ASSIGN.fullmatch(t) for t in before) if m))
    g, gdir, gitdir, worktree, confs = _git_args(toks[gi + 1:], cwd, envs.get("GIT_DIR"), envs.get("GIT_WORK_TREE"))
    for c in confs:
        m = re.fullmatch(r"alias\.[^=]+=(.*)", c, re.I | re.S)
        if m and (PUSH_WORD.search(m.group(1)) or m.group(1).startswith("!")):
            return "a git alias that runs push (use a literal push)"
    if not g:
        return None
    if g[0] == "push":
        if any(os.path.basename(t) == "xargs" for t in before):
            return "a git push fed by xargs (its targets cannot be seen; use a literal branch name)"
        if any(BRACES.search(t) for t in g[1:]):
            return "a push with brace expansion in its arguments (use literal names)"
        pre = toks[1:len(toks) - len(g)]   # git's global options; only `-C dir` keeps a push plain
        plain = depth == 0 and gi == 0 and toks[0] == "git" and state.get("shape") and not state["env"] and not confs \
            and len(pre) % 2 == 0 and all(pre[k] == "-C" for k in range(0, len(pre), 2))
        return push_problem(["push"] + g[1:], gdir, gitdir, worktree, state.get("branch"), plain, state.get("devops", False))
    if g[0] == "config":
        for i, a in enumerate(g[1:-1], 1):
            if a.lower().startswith("alias.") and PUSH_WORD.search(g[i + 1]):
                return "defining a git alias that runs push"
    elif g[0] in ("checkout", "switch"):
        args = g[1:]
        new = next((args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-b", "-B", "-c", "-C", "--create", "--force-create")), None)
        names = [a for a in args if not a.startswith("-")]
        if new is not None and new not in MAIN_BRANCHES and not DYN.search(new):
            state["branch"] = new
        elif new is None and "--" not in args and len(names) == 1 and names[0] not in MAIN_BRANCHES and not DYN.search(names[0]) \
                and git_out(gdir, "rev-parse", "--verify", "--quiet", "refs/heads/" + names[0], gitdir=gitdir, worktree=worktree) is not None:
            state["branch"] = names[0]
        elif names or new is not None or "--" in args:
            state["branch"] = "?"
    elif not push_only and state.get("devops") and g[0] == "update-ref" and any(a in ("-d", "--delete", "--stdin") for a in g[1:]):
        if "--stdin" in g[1:]:
            return "git update-ref --stdin (its deletes cannot be seen; use git branch -d after the tag)"
        for ref in (a for a in g[1:] if not a.startswith("-")):   # -m <reason> puts a word before the ref
            if ref.startswith("refs/heads/") or ref in MAIN_BRANCHES or ref == "HEAD":
                why = devops_delete_problem(gdir, ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref, None, gitdir, worktree)
                if why:
                    return why
    elif g[0] not in KNOWN_GIT:
        al = git_out(gdir, "config", "--get", "alias." + g[0], gitdir=gitdir, worktree=worktree)
        if al and (al.startswith("!") or PUSH_WORD.search(al)):
            return f"the git alias {g[0]!r}, which runs push (use a literal push)"
    elif not push_only and g[0] == "branch" and any(a in ("-d", "-D", "--delete") or re.fullmatch(r"-[a-zA-Z]*[dD][a-zA-Z]*", a) for a in g[1:]):
        mine = kit_branches(cwd)
        flags = [a for a in g[1:] if a.startswith("-")]
        forced = "--force" in flags or any(re.fullmatch(r"-[a-zA-Z]*D[a-zA-Z]*", a) for a in flags) or (
            any(re.fullmatch(r"-[a-zA-Z]*f[a-zA-Z]*", a) for a in flags) and
            any(a == "--delete" or re.fullmatch(r"-[a-zA-Z]*d[a-zA-Z]*", a) for a in flags))
        for b in (a for a in g[1:] if not a.startswith("-")):
            if state.get("devops") and not ((b.startswith("sup-") or b in mine) and not forced and b not in MAIN_BRANCHES):
                # a kit branch deleted with -d (git refuses it unless merged) needs no tag, as for every agent
                why = devops_delete_problem(gdir, b, None, gitdir, worktree)
                if why:
                    return why
            elif not b.startswith("sup-") and (b not in mine or forced):
                return f"deleting branch {b!r}, which the kit did not create" if b not in mine else f"force-deleting branch {b!r} (use -d)"
    return None


def nogo_bash(cmd, cwd, push_only=False, devops=False):
    return _walk(cmd, cwd, push_only, state={"devops": devops})


def push_bash_problem(cmd, cwd, devops=False):
    """The push rules, for every agent: no force-push, no push to main, no deleting branches the kit did not create
    (Devops: any branch but main, after its tag), no push from a kit project (<kit>/projects/<name>) without its CI."""
    return _walk(cmd, cwd, True, state={"devops": devops})


def nogo_problem(event):
    tool, ti = event.get("tool_name"), event.get("tool_input") or {}
    if tool == "Bash":
        return nogo_bash(ti.get("command", ""), event.get("cwd"), devops=event.get("agent_type") in DEVOPS_AGENTS)
    for k in ("file_path", "path", "notebook_path"):
        v = ti.get(k)
        if isinstance(v, str) and is_secret(v):
            return f"reading or writing a secret file ({os.path.basename(v)})"
    if tool == "Grep" and isinstance(ti.get("glob"), str) and is_secret(ti["glob"]):
        return "searching secret files"
    return None


def controller_may_write(event):
    """controller may Write only <project root>/docs/handoff/<name>.md (not runs/)."""
    root = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd")
    if not isinstance(root, str) or not os.path.isabs(root):
        return False
    return may_write(event, os.path.join(os.path.realpath(root), "docs", "handoff"), RUN_NAME)


def controller_bash_problem(cmd):
    """Return why cmd isn't a plain `agent-kit.sh <verb> ...` call, or None."""
    # quoted text is not shell syntax, except $ and ` inside double quotes (they still expand there)
    bare = re.sub(r"'[^']*'", "''", cmd)
    bare = re.sub(r'"((?:\\.|[^"\\])*)"', lambda m: '"' + re.sub(r"[^$`]", "", m.group(1)) + '"', bare)
    if re.search(r"[;&|><$\\()`\n]", bare):
        return "shell operator or substitution"
    try:
        toks = shlex.split(cmd)
    except ValueError:
        return "unparseable command"
    if len(toks) < 2 or os.path.basename(toks[0]) != "agent-kit.sh" or toks[1] not in CONTROLLER_VERBS:
        return "not agent-kit.sh " + "|".join(sorted(CONTROLLER_VERBS))
    kit = kit_script()
    if kit and os.path.realpath(os.path.expanduser(toks[0])) != os.path.realpath(kit):
        return f"not the kit's own agent-kit.sh ({kit})"
    return None


def kit_script():
    """The kit's agent-kit.sh, as agent-kit.sh recorded it in ~/.local/state/agent-kit/kit-dir, or None."""
    d = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "agent-kit", "kit-dir")
    try:
        return os.path.join(open(d).read().strip(), "agent-kit.sh")
    except OSError:
        return None


WAIT_AGENTS = {"orchestrator", "supervisor", "lead", "Explore"}
WAIT_REASON = ("Don't wait or poll. Run the check once under `timeout` (<=300s), or with run_in_background "
               "and end your turn; you are notified when it finishes. For CI, report the run id and its "
               "current status instead of watching it.")
SLEEP = re.compile(r"\bsleep\s+(\d+(?:\.\d+)?)([smhd]?)\b")
UNIT = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}
DURATION = re.compile(r"(\d+(?:\.\d+)?)([smhd]?)")
TIMEOUT_FLAGS = {"--foreground", "--preserve-status", "-v", "--verbose"}
TIMEOUT_VALUE_OPTS = {"-k", "-s", "--kill-after", "--signal"}
LOOP = re.compile(r"\b(while|until)\b|\bfor\b[^;\n]*;\s*do\b")
SHELL_C = re.compile(r"\b(?:ba|z|da)?sh\s+(?:-\w+\s+)*-c\b|\beval\b")
CI_WATCH = re.compile(r"\bgh\s+(?:run\s+watch\b|pr\s+checks\b[^;&|\n]*\s--watch(?![=\w-]))")
# no newline before `watch`: re.M's ^ starts at each line, and \s* over a run of newlines is n**2
WATCH = re.compile(r"(?:^|[;&|])[^\S\n]*watch\s", re.M)


def timeout_seconds(cmd):
    """Seconds of the DURATION operand if cmd starts with `timeout [options] DURATION command`; None if unsure."""
    try:
        toks = shlex.split(cmd)
    except ValueError:
        return None
    if len(toks) < 3 or toks[0] != "timeout":
        return None
    i = 1
    while i < len(toks) and toks[i].startswith("-"):
        t = toks[i]
        if t == "--":
            i += 1
            break
        if t in TIMEOUT_FLAGS:
            i += 1
        elif t in TIMEOUT_VALUE_OPTS:
            i += 2
        elif t.startswith(("--kill-after=", "--signal=")) or (re.match(r"-[ks]\S", t) and not t.startswith("--")):
            i += 1
        else:
            return None
    if i + 1 >= len(toks):  # need a duration and a command
        return None
    m = DURATION.fullmatch(toks[i])
    return float(m.group(1)) * UNIT[m.group(2)] if m else None


def wait_problem(event):
    """Return what makes this call a wait/poll, or None."""
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    t = tool_input.get("timeout")  # Monitor (and any other tool) is checked for timeout only, intentionally
    if isinstance(t, (int, float)) and t > 300000:
        return "a timeout over 300000 ms"
    cmd = tool_input.get("command")
    if event.get("tool_name") != "Bash" or not isinstance(cmd, str):
        return None
    shell, _ = split_heredocs(cmd)
    bare = mask_quotes(shell)  # quoted text isn't shell syntax
    if re.search(r"(?:agent-kit\.sh|wake\.py)['\"]?\s+await\b", shell) and tool_input.get("run_in_background") is not True:
        return "agent-kit.sh await in the foreground; run it with run_in_background"
    chained = re.search(r"[;|\n]|&", re.sub(r"\d*>&\d*-?|&>", "", bare).strip())
    subst = re.search(r"\$\(|`|[<>]\(", re.sub(r"'[^']*'", "''", shell))  # command and process substitution run code outside the timeout
    secs = None if chained or subst else timeout_seconds(shell)
    if secs is not None and 0 < secs <= 300:  # GNU timeout 0 means no limit
        return None
    # a quoted script (bash -c '...') is shell syntax too; otherwise quoted text is just text
    text = shell if SHELL_C.search(bare) else bare
    sleeps = SLEEP.findall(text)
    if re.search(r"\bsleep\s+infinity\b", text):
        return "sleep infinity"
    if sleeps and LOOP.search(text):
        return "a sleep inside a loop"
    if sum(float(n) * UNIT[u] for n, u in sleeps) > 30:
        return "sleep over 30 s"
    if CI_WATCH.search(bare):
        return "a CI watcher"
    if WATCH.search(bare):
        return "watch"
    return None


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    if not isinstance(event, dict):
        return
    if not isinstance(event.get("tool_input"), dict):
        event["tool_input"] = {}
    if not isinstance(event["tool_input"].get("command", ""), str):
        event["tool_input"]["command"] = ""
    if not isinstance(event.get("agent_type"), str):
        event["agent_type"] = ""
    TOOL.append(event.get("tool_name"))
    if "tool_name" in event and not isinstance(event["tool_name"], str):
        deny("The guard could not read this tool call (tool_name is not a string); blocked.")
    if os.environ.get("ORCH_GUARD_TEST_CRASH") == "1" and event.get("tool_name") in GUARDED_TOOLS:   # test-only: it can only block
        raise RuntimeError("ORCH_GUARD_TEST_CRASH")
    for k in ("file_path", "path", "notebook_path"):
        v = event["tool_input"].get(k)
        if isinstance(v, str) and "\x00" in v:
            deny(f"A path with a NUL byte ({k}) cannot be checked; blocked.")
    # Gate on agent_type alone: the rules apply to the main session and to subagents of that type.
    # ASSUMPTION (unverified): a subagent spawned as "orchestrator" reports agent_type == "orchestrator".
    # Kit subagents (coder, runner, ...) have other types and are unaffected.
    agent = event.get("agent_type")
    role = session_role(event)
    if role == "@controller" and agent == "":
        agent = "controller"   # the plain main-checkout session is the controller (no agent setting: see supervise-hook.py)
    if event.get("tool_name") == "Bash":
        what = push_bash_problem(event["tool_input"].get("command", ""), event.get("cwd"), event.get("agent_type") in DEVOPS_AGENTS)
        if what:
            deny(f"Push policy for every agent (blocked: {what}). Force-push, pushes to main, deleting branches "
                 "the kit did not create and pushes from a kit project without its CI are blocked; only the owner can "
                 "override this.")
    what = secrets_problem(event, agent)
    if what:
        deny(what)
    if agent in NOGO_AGENTS or event.get("permission_mode") in ("bypassPermissions", "dontAsk") or role:
        what = nogo_problem(event)
        if what:
            deny(f"Hard no-go for agents that run on their own (blocked: {what}). If the work truly needs it, "
                 "stop and report it as a blocker; only the owner can do this.")
    if event.get("tool_name") not in GUARDED_TOOLS:
        return  # Read/Grep/Glob are hooked only for the no-gos above
    if isinstance(agent, str) and (agent in WAIT_AGENTS or agent.startswith("kit-")) \
            and os.environ.get("AGENT_KIT_ALLOW_WAITS") != "1":
        what = wait_problem(event)
        if what:
            deny(f"{WAIT_REASON} (blocked: {what})")
            return
    if event.get("tool_name") == "Bash" and ((role and role != "@controller") or agent == "supervisor"):
        why = merge_gate(event, role)
        if why:
            deny(why)
            return
    if agent in READ_ONLY_AGENTS:
        # runner/Explore are read-only; this holds with or without agent_id (subagent or main thread)
        tool = event.get("tool_name", "")
        what = tool if tool in EDIT_TOOLS else None
        if tool == "Bash":
            cmd = (event.get("tool_input") or {}).get("command", "")
            what = bash_write(cmd) or (verifier_git(cmd) if "verifier" in agent else None)
        if what:
            who = "Explore" if agent == "Explore" else ("verifier" if "verifier" in agent else "runner")
            deny(f"{who} is read-only (blocked: {what}); return STATUS: blocked and let the orchestrator "
                 "send the change to kit-code:coder.")
        return
    # agent_type is documented as present inside subagents, so an empty agent_type with a part-slug role is the chip
    # supervisor (the main thread of a claimed plain session). ASSUMPTION, not logged.
    if agent == "" and role and role != "@controller":
        tool = event.get("tool_name", "")
        rec = part_record(event, role)
        if is_builder(rec):
            # builder session: code in its own worktree; the no-gos and the merge gate above already ran
            if tool in EDIT_TOOLS and not builder_may_write(event, rec):
                deny(f"The builder edits only files inside its own worktree or project worktree (blocked: {tool}).")
            elif tool in AGENT_TOOLS:
                sub = (event.get("tool_input") or {}).get("subagent_type")
                if sub not in BUILDER_SPAWN:
                    deny("The builder may spawn only " + ", ".join(sorted(BUILDER_SPAWN)) +
                         f" (blocked: {sub or 'no subagent_type'}).")
            return
        if tool in EDIT_TOOLS and not chip_may_write(event):
            deny(f"The supervisor edits only docs/handoff/** (blocked: {tool}). Code changes go to a fresh orchestrator subagent.")
        elif tool == "Bash":
            problem = chip_bash_problem(event["tool_input"].get("command", ""))
            if problem:
                deny("The supervisor may run only read-only commands, git, gh, agent-kit.sh and tests; "
                     f"file changes go to an orchestrator (blocked: {problem}).")
        elif tool in AGENT_TOOLS:
            sub = (event.get("tool_input") or {}).get("subagent_type")
            if sub not in SUPERVISOR_SPAWN:
                deny(f"The supervisor may spawn only orchestrator, Explore, kit-code:runner or kit-code:verifier (blocked: {sub or 'no subagent_type'}).")
        return
    if agent == "supervisor":
        if event.get("tool_name") in AGENT_TOOLS:
            # ASSUMPTION (unverified until a live test): the spawn tool is named "Agent" (older builds: "Task")
            # and tool_input.subagent_type holds the requested agent type.
            ti = event.get("tool_input")
            sub = ti.get("subagent_type") if isinstance(ti, dict) else None
            if sub not in SUPERVISOR_SPAWN:
                deny(f"supervisor may spawn only orchestrator, Explore, kit-code:runner or kit-code:verifier (blocked: "
                     f"{'no subagent_type' if not sub else repr(sub)}). "
                     "Code changes go to a fresh orchestrator subagent, which spawns the coder.")
            return
        if event.get("tool_name") != "Write" or not supervisor_may_write(event):
            deny("supervisor can write only a handoff doc or its run file: docs/handoff/<name>.md or docs/handoff/runs/<name>.md under the project "
                 f"(absolute path, directly in one of those folders; blocked: {event.get('tool_name')}). "
                 "Changes to files go to a fresh orchestrator subagent.")
        return
    if agent == "controller":
        tool, ti = event.get("tool_name"), event["tool_input"]
        if tool in AGENT_TOOLS:
            sub = ti.get("subagent_type")
            if not isinstance(sub, str) or sub not in CONTROLLER_SPAWN:
                deny("controller may spawn only kit-core:devops, Explore or kit-code:runner "
                     f"(blocked: {'no subagent_type' if not sub else repr(sub)}).")
        elif tool == "Bash":
            what = controller_bash_problem(ti.get("command", ""))
            if what:
                deny(f"controller may run only `agent-kit.sh {'|'.join(sorted(CONTROLLER_VERBS))} ...` with no shell "
                     f"operators (blocked: {what}). Other shell work goes to kit-core:devops.")
        elif tool != "Write" or not controller_may_write(event):
            deny("controller can write only a handoff doc: docs/handoff/<name>.md under the project "
                 f"(absolute path, directly in that folder; blocked: {tool}).")
        return
    if agent == "lead":
        # The hook matcher covers Edit|Write|MultiEdit|NotebookEdit|Bash|Agent|Task; every other tool is
        # not hooked, so lead's `tools:` frontmatter is what limits it. Here lead may Write only the handoff file.
        if event.get("tool_name") in AGENT_TOOLS:
            return  # spawns are bounded by lead's Agent(...) allowlist
        if event.get("tool_name") != "Write" or not lead_may_write(event):
            deny("lead can write only the handoff file: [zsl-]handoff*.md directly in the temp directory "
                 "(/zsl:handoff output, absolute path), nothing else "
                 f"(blocked: {event.get('tool_name')}). Send the change back to the orchestrator: claude --agent orchestrator")
        return
    if agent != "orchestrator":
        return
    tool = event.get("tool_name", "")
    what = tool if tool in EDIT_TOOLS else None
    if tool == "Bash":
        what = bash_write((event.get("tool_input") or {}).get("command", ""))
    if not what:
        return
    reason = (f"The orchestrator doesn't change files itself (blocked: {what}). Delegate the change to "
              "kit-code:coder (code, tests, config, docs) or kit-design:designer (anything users see). "
              "If the user wants to work hands-on, they can restart with: claude --agent solo")
    deny(reason)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        if TOOL and TOOL[-1] in GUARDED_TOOLS:
            deny(f"The guard failed while checking this {TOOL[-1]} call ({type(e).__name__}); blocked. "
                 "If it repeats, stop and report it as a blocker.")
        raise
