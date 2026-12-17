#!/usr/bin/env python3
"""Component checks for the ui-components stage (stdlib only).

Usage:
  ui_components.py check-source <file...>
      "<file>:<line>: hard-coded <kind> <text>" per color literal (hex, rgb(), hsl(), oklch() ...), per
      px/rem/em/ms/s literal and per arbitrary bracket value (w-[13px]) outside var(--...) and theme(); exit 1, else "ok".
      Comments are ignored. Zero values (0, 0px), unitless numbers and percentages are allowed.
  ui_components.py check-matrix <matrix.json> [--tokens design/tokens.json]
      matrix: {"component": str, "variants": [..], "states": [..], "cells": {"<variant>/<state>": {"tokens": [..]}}}.
      States must include default, hover, focus-visible, active, disabled; every variant x state cell needs one or more
      token names ("<variant>/<state>: missing"); with --tokens each name must be defined there. Exit 1, else "ok".
"""
import json
import re
import sys

REQUIRED_STATES = ("default", "hover", "focus-visible", "active", "disabled")
BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.S)
LINE_COMMENT = re.compile(r"(?:^|(?<=\s))//.*")
FUNC = re.compile(r"(?:var|theme)\((?:[^()]|\([^()]*\))*\)")
BRACKET = re.compile(r"[\w-]+-\[([^\]\n]*)\](?!:)")
COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(")
LENGTH = re.compile(r"(?<![\w.#-])(\d*\.?\d+)(px|rem|em|ms|s)\b")


def _blank(match):
    return re.sub(r"[^\n]", " ", match.group(0))


def _scan(text):
    """Yield (line number, kind, text) for each hard-coded value in text."""
    text = BLOCK_COMMENT.sub(_blank, text)
    for n, line in enumerate(text.splitlines(), 1):
        line = LINE_COMMENT.sub(_blank, line)
        line = FUNC.sub(_blank, line)
        for m in BRACKET.finditer(line):
            if m.group(1).strip():
                yield n, "arbitrary", m.group(0)
        line = BRACKET.sub(lambda m: " " * len(m.group(0)), line)
        for m in COLOR.finditer(line):
            yield n, "color", m.group(0)
        for m in LENGTH.finditer(line):
            if float(m.group(1)) != 0:
                yield n, "length", m.group(0)


def check_source(paths):
    out = []
    for path in paths:
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except OSError as e:
            out.append("%s: cannot read: %s" % (path, e.strerror))
            continue
        out += ["%s:%d: hard-coded %s %s" % (path, n, kind, found) for n, kind, found in _scan(text)]
    return out


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _defined(tokens, name):
    node = tokens
    for part in name.split("."):
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return isinstance(node, dict) and "$value" in node


def check_matrix(path, tokens_path=None):
    try:
        matrix = _load(path)
        tokens = _load(tokens_path) if tokens_path else None
    except (OSError, ValueError) as e:
        return ["%s: cannot load: %s" % (path, e)]
    out = ["states: missing %s" % s for s in REQUIRED_STATES if s not in matrix.get("states", [])]
    cells = matrix.get("cells", {})
    for variant in matrix.get("variants", []):
        for state in matrix.get("states", []):
            key = "%s/%s" % (variant, state)
            names = (cells.get(key) or {}).get("tokens")
            if key not in cells:
                out.append("%s: missing" % key)
            elif not names:
                out.append("%s: no token" % key)
            elif tokens is not None:
                out += ["%s: unknown token %s" % (key, n) for n in names if not _defined(tokens, n)]
    return out


def main(argv):
    if len(argv) >= 2 and argv[0] == "check-source":
        problems = check_source(argv[1:])
    elif len(argv) in (2, 4) and argv[0] == "check-matrix" and (len(argv) == 2 or argv[2] == "--tokens"):
        problems = check_matrix(argv[1], argv[3] if len(argv) == 4 else None)
    else:
        print(__doc__, file=sys.stderr)
        return 2
    print("\n".join(problems) if problems else "ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
