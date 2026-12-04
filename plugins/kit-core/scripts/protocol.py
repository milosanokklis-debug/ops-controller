#!/usr/bin/env python3
"""Message-line and report grammar for controller/supervisor traffic. See docs/protocol.md."""
import json
import re
import sys

UP = {"Q", "BLOCKED", "PR", "CI", "MERGED", "DONE", "ESCALATE"}
DOWN = {"A", "DECISION", "SCOPE+", "STOP", "RESTART"}
KEYS = {"phase", "pr", "ver", "files", "ref", "tier", "branch", "sha", "check", "after", "reason"}
REPORT_KEYS = "STATUS CHANGED VERIFIED FINDINGS OPEN COMMIT BRANCH REVIEW RED GREEN TESTS-LOCKED TDD".split()
REPEAT = {"CHANGED", "FINDINGS", "OPEN"}
SLUG = re.compile(r"[a-z0-9][a-z0-9-]*\Z")
PREFIX = re.compile(r"- \d{4}-\d\d-\d\dT[\d:.]+Z ")
FIELD = re.compile(r"([a-z]+)=(\S*)\Z")
URL = re.compile(r"https://\S+\Z")
STATUS_ONLY = re.compile(r"still waiting|waiting on|no change|no update|status:", re.I)


class ProtocolError(ValueError):
    pass


def _text(s):
    s = s.strip()
    if not s:
        raise ProtocolError("missing text")
    if len(s) > 200:
        raise ProtocolError("text over 200 chars")
    if re.search(r"\. \S", s):
        raise ProtocolError("sentence break in text")
    if STATUS_ONLY.search(s):
        raise ProtocolError("status-only text; use report")
    return s


def parse_line(line):
    line = line.removesuffix("\n")
    if "\r" in line or "\n" in line:
        raise ProtocolError("line contains a line break")
    line = PREFIX.sub("", line, count=1)
    if len(line) > 300:
        raise ProtocolError("line over 300 chars")
    toks = line.split(" ")
    if len(toks) < 3:
        raise ProtocolError("want '<dir> <slug> <TYPE> ...'")
    d, slug, typ, rest = toks[0], toks[1], toks[2], toks[3:]
    if d not in ("sup", "ctl"):
        raise ProtocolError("dir must be sup or ctl")
    if not SLUG.match(slug):
        raise ProtocolError("bad slug")
    if typ not in UP | DOWN:
        raise ProtocolError("unknown type " + typ)
    if (d == "sup") != (typ in UP):
        raise ProtocolError("type %s not allowed from %s" % (typ, d))
    fields = {}
    while rest and FIELD.match(rest[-1]):
        k, v = FIELD.match(rest.pop()).groups()
        if k not in KEYS:
            raise ProtocolError("unknown field key " + k)
        if not v:
            raise ProtocolError("empty value for " + k)
        if k in fields:
            raise ProtocolError("duplicate field key " + k)
        if k == "tier" and v not in ("opus", "sonnet"):
            raise ProtocolError("tier must be opus|sonnet")
        fields[k] = v
    out = {"dir": d, "slug": slug, "type": typ, "fields": fields}
    body = " ".join(rest)
    if typ in ("DONE", "RESTART"):
        if rest:
            raise ProtocolError(typ + " takes no text")
        if typ == "RESTART" and "tier" not in fields:
            raise ProtocolError("RESTART needs tier=opus|sonnet")
    elif typ == "STOP":
        if body:
            out["text"] = _text(body)
    elif typ == "PR":
        if len(rest) != 1 or not URL.match(rest[0]):
            raise ProtocolError("PR wants one https url")
        out["url"] = rest[0]
    elif typ == "CI":
        if rest == ["green"]:
            out["state"] = "green"
        elif len(rest) == 2 and rest[0] == "failing":
            out["state"], out["check"] = "failing", rest[1]
        else:
            raise ProtocolError("CI wants 'green' or 'failing <check>'")
    elif typ == "MERGED":
        if len(rest) != 2 or not URL.match(rest[0]) or not re.fullmatch(r"[0-9a-f]{7,40}", rest[1]):
            raise ProtocolError("MERGED wants <https url> <sha 7-40 hex>")
        out["url"], out["sha"] = rest
    elif typ in ("Q", "A"):
        if not rest or not re.fullmatch(r"[0-9]+", rest[0]):
            raise ProtocolError(typ + " wants a number first")
        out["n"] = int(rest[0])
        body = " ".join(rest[1:])
        if typ == "Q":
            q, sep, a = body.partition(" => ")
            if not sep:
                raise ProtocolError("Q wants '<question> => <answer>'")
            _text(q), _text(a)
        out["text"] = _text(body)
    else:
        out["text"] = _text(body)
    return out


def lines_of(path):
    try:
        return (sys.stdin.read() if path in (None, "-") else open(path).read()).splitlines()
    except OSError as e:
        print("error: %s" % e, file=sys.stderr)
        sys.exit(2)


def cmd_check(args, parse=False):
    want = None
    if args[:1] == ["--dir"]:
        if len(args) < 2 or args[1] not in ("sup", "ctl"):
            return usage()
        want, args = args[1], args[2:]
    if len(args) > 1:
        return usage()
    bad = 0
    for n, line in enumerate(lines_of(args[0] if args else None), 1):
        if not line.strip():
            continue
        try:
            out = parse_line(line)
            if want and out["dir"] != want:
                raise ProtocolError("dir must be " + want)
            if parse:
                full = dict.fromkeys("dir slug type n text url sha state check".split())
                full.update(out)
                print(json.dumps(full))
        except ProtocolError as e:
            print("line %d: %s" % (n, e), file=sys.stderr)
            bad = 1
    return bad


def cmd_report(args):
    if len(args) > 1:
        return usage()
    lines = lines_of(args[0] if args else None)
    errs = []
    if not lines:
        errs.append((1, "empty report"))
    if len(lines) > 20:
        errs.append((21, "report over 20 lines"))
    seen = set()
    for n, line in enumerate(lines, 1):
        m = re.match(r"([A-Z-]+): \S", line)
        if len(line) > 200:
            errs.append((n, "line over 200 chars"))
        elif not m or m.group(1) not in REPORT_KEYS:
            errs.append((n, "not a 'KEY: value' line with a known key"))
        else:
            k = m.group(1)
            if k in seen and k not in REPEAT:
                errs.append((n, "repeated key " + k))
            seen.add(k)
            if (n == 1) != (k == "STATUS"):
                errs.append((n, "STATUS must be first, and only once"))
            elif k == "STATUS" and line[8:] not in ("done", "blocked", "needs-decision"):
                errs.append((n, "bad STATUS value"))
    for n, e in errs:
        print("line %d: %s" % (n, e), file=sys.stderr)
    return 1 if errs else 0


def cmd_make(args):
    if len(args) < 3:
        return usage()
    line = " ".join(args)
    try:
        parse_line(line)
    except ProtocolError as e:
        print("line 1: %s" % e, file=sys.stderr)
        return 1
    print(line)
    return 0


def usage():
    print("usage: protocol.py check [--dir sup|ctl] [FILE|-] | report [FILE|-] | "
          "make <dir> <slug> <TYPE> [args...] | parse [FILE|-]", file=sys.stderr)
    return 2


def main(argv):
    cmds = {"check": cmd_check, "parse": lambda a: cmd_check(a, True), "report": cmd_report, "make": cmd_make}
    if not argv or argv[0] not in cmds:
        return usage()
    return cmds[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
