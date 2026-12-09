#!/usr/bin/env python3
"""check-diff.py <base>

Lists what the change since <base> adds that needs a decision (dev-loop self-clean step), run in a git work tree.
The change is the merge-base of <base> and HEAD against the work tree, plus untracked files that git does not ignore.
  comment <file>:<line> <text>        an added comment (Python, shell, YAML, TOML, JS/TS and other C-like files)
  suppression <file>:<line> <text>    an added lint or type suppression (listed instead of a comment)
  dependency <file>: <name>           a dependency new in package.json, requirements*.txt or pyproject.toml
  test-removed <file>[:<line>] <text> a deleted test file, or a removed assertion or test definition in a test file
                                      (under test/, tests/ or __tests__/, or named test_*, *_test.*, *.test.*, *.spec.*)
Prints `ok` when there is none. Exit 0 clean, 1 findings, 2 usage errors. Standard library only.
"""
import json, os, re, subprocess, sys

USAGE = "usage: check-diff.py <base>"
HASH = {".py", ".sh", ".bash", ".zsh", ".rb", ".pl", ".yml", ".yaml", ".toml", ".cfg", ".ini", ".r"}
HASH_NAMES = {"Makefile", "Dockerfile", "Gemfile", "Rakefile"}
SLASH = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".go", ".rs", ".java", ".kt", ".swift",
         ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".scss", ".css", ".php"}
SUPPRESS = re.compile(r"noqa|type:\s*ignore|pylint:\s*disable|pyright:\s*ignore|mypy:\s*ignore|pragma:\s*no\s*cover|"
                      r"eslint-disable|@ts-(?:ignore|expect-error|nocheck)|shellcheck\s+disable|nolint|"
                      r"#\[allow\(|@SuppressWarnings|prettier-ignore|biome-ignore|rubocop:disable", re.I)
STRING = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`')
REQ_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
TEST_DIRS = {"test", "tests", "__tests__"}
TEST_NAME = re.compile(r"test_.*|.*_test\..*|.*\.(?:test|spec)\..*")
TEST_LINE = re.compile(r"\bassert|\bexpect\(|\bdef test_|\bit\(|\btest\(")


def usage(msg):
    sys.stderr.write("check-diff: %s\n%s\n" % (msg, USAGE))
    sys.exit(2)


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, encoding="utf-8", errors="replace")


def comment_kind(path, line, lineno):
    """'comment', 'suppression' or None for one added line."""
    name = os.path.basename(path)
    ext = os.path.splitext(name)[1].lower()
    hash_style = ext in HASH or name in HASH_NAMES
    if not hash_style and ext not in SLASH:
        return None
    if lineno == 1 and line.startswith("#!"):
        return None
    if SUPPRESS.search(line):
        return "suppression"
    code = STRING.sub('""', line)
    if hash_style:
        found = re.search(r"(?:^|\s)#", code) is not None and not re.match(r"\s*#\s*-\*-", code)
    else:
        s = code.lstrip()
        found = "//" in code or "/*" in code or s in ("*", "*/") or s.startswith("* ")
    if not found:
        return None
    return "comment"


def is_test(path):
    parts = path.split("/")
    return bool(TEST_DIRS.intersection(parts[:-1])) or TEST_NAME.fullmatch(parts[-1]) is not None


def diff_lines(base):
    """(sign, path, line number, text) between base and the work tree: '+' added (untracked files too), '-' removed,
    'deleted' once per deleted file."""
    r = git("-c", "core.quotePath=false", "diff", "-U0", "--no-color", "--no-ext-diff", "--src-prefix=a/",
            "--dst-prefix=b/", base)
    if r.returncode != 0:
        usage("git diff failed: %s" % r.stderr.strip())
    old, path, n, o, header = None, None, 0, 0, False
    for ln in r.stdout.split("\n"):
        if ln.startswith("diff --git "):
            header, old, path = True, None, None
        elif header and ln.startswith("--- "):
            old = ln[6:].rstrip("\t") if ln.startswith("--- a/") else None
        elif header and ln.startswith("+++ "):
            if ln.startswith("+++ b/"):
                path = ln[6:].rstrip("\t")
            elif ln.rstrip("\t") == "+++ /dev/null":
                path = None
                if old:
                    yield "deleted", old, 0, ""
            else:
                usage("cannot parse diff header: %s" % ln)
        elif ln.startswith("@@"):
            header = False
            m = re.match(r"@@ -(\d+)\S* \+(\d+)", ln)
            o, n = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
        elif not header and ln.startswith("+") and path:
            yield "+", path, n, ln[1:]
            n += 1
        elif not header and ln.startswith("-") and path and old:
            yield "-", old, o, ln[1:]
            o += 1
    untracked = git("-c", "core.quotePath=false", "ls-files", "-z", "--others", "--exclude-standard")
    for path in filter(None, untracked.stdout.split("\0")):
        try:
            with open(path, errors="replace") as f:
                for n, text in enumerate(f.read().split("\n"), 1):
                    yield "+", path, n, text
        except OSError:
            continue


def at_base(base, path):
    r = git("show", "%s:%s" % (base, path))
    return r.stdout if r.returncode == 0 else ""


def at_tree(top, path):
    try:
        with open(os.path.join(top, path)) as f:
            return f.read()
    except OSError:
        return ""


def npm_deps(text):
    try:
        d = json.loads(text) if text.strip() else {}
    except ValueError:
        return set()
    keys = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
    return {k for sec in keys if isinstance(d.get(sec), dict) for k in d[sec]}


def req_deps(text):
    out = set()
    for ln in text.splitlines():
        ln = ln.split("#", 1)[0]
        if ln.strip().startswith("-"):
            continue
        m = REQ_NAME.match(ln)
        if m:
            out.add(m.group(1).lower())
    return out


def pyproject_deps(text):
    try:
        import tomllib
    except ImportError:  # shortcut: Python < 3.11 has no TOML parser, so pyproject.toml is skipped; upgrade when 3.11 is the floor
        return set()
    try:
        d = tomllib.loads(text) if text.strip() else {}
    except tomllib.TOMLDecodeError:
        return set()
    proj = d.get("project", {})
    specs = list(proj.get("dependencies", []))
    for group in proj.get("optional-dependencies", {}).values():
        specs += group
    for group in d.get("dependency-groups", {}).values():
        specs += [s for s in group if isinstance(s, str)]
    names = {m.group(1).lower() for m in (REQ_NAME.match(s) for s in specs) if m}
    return names


def dep_reader(path):
    name = os.path.basename(path)
    if name == "package.json":
        return npm_deps
    if name == "pyproject.toml":
        return pyproject_deps
    if re.fullmatch(r"requirements.*\.txt", name):
        return req_deps
    return None


def main(argv):
    if len(argv) != 1 or argv[0].startswith("-"):
        usage("need exactly one base")
    if git("rev-parse", "--verify", "-q", argv[0] + "^{commit}").returncode != 0:
        usage("bad base: %s" % argv[0])
    top = git("rev-parse", "--show-toplevel").stdout.strip()
    mb = git("merge-base", argv[0], "HEAD")
    if mb.returncode != 0:
        usage("no merge-base of %s and HEAD" % argv[0])
    base = mb.stdout.strip()
    os.chdir(top)

    found, changed = [], set()
    for sign, path, n, text in diff_lines(base):
        if sign == "deleted":
            if is_test(path):
                found.append("test-removed %s (file deleted)" % path)
            continue
        if sign == "-":
            if is_test(path) and TEST_LINE.search(text):
                found.append("test-removed %s:%d %s" % (path, n, text.strip()[:100]))
            continue
        changed.add(path)
        kind = comment_kind(path, text, n)
        if kind:
            found.append("%s %s:%d %s" % (kind, path, n, text.strip()[:100]))
    for path in sorted(changed):
        read = dep_reader(path)
        if read:
            for name in sorted(read(at_tree(top, path)) - read(at_base(base, path))):
                found.append("dependency %s: %s" % (path, name))

    if not found:
        print("ok")
        return 0
    print("\n".join(found))
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
