#!/usr/bin/env python3
"""Copy the shared hub-builder blocks of agents/shared/hub-builder.md into the agents and the hub doc that carry them.

Usage: sync-agent-sections.py [--check]
Each block sits between `<!-- shared:<name>:start -->` and `<!-- shared:<name>:end -->`. Without --check the text
between the markers in each file is rewritten from the canonical file. With --check nothing is written. Both print
`<file>: <block> drifted|missing` per problem and exit 1 when any remains.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CANON = os.path.join("agents", "shared", "hub-builder.md")
AGENTS = ("builder.md", "agent-maker.md", "agent-researcher.md", "ui-tokens.md", "ui-components.md", "ui-layout.md", "ui-state.md", "ui-qa.md")
PAGE = "../docs/hub/builder.md"  # `opsctl docs builder`


def _pattern(name):
    return re.compile(r"(<!-- shared:(%s):start -->\n)(.*?)(<!-- shared:\2:end -->)" % name, re.S)


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def shared_blocks(root):
    return {m.group(2): m.group(3) for m in _pattern("[a-z-]+").finditer(_read(os.path.join(root, CANON)))}


def fill(text, blocks):
    for name, want in blocks.items():
        text = _pattern(name).sub(lambda m: m.group(1) + want + m.group(4), text)
    return text


def _run(root, write):
    problems = []
    blocks = shared_blocks(root)
    for agent in AGENTS + (PAGE,):
        path = os.path.join(root, "agents", agent)
        text = new = _read(path)
        for name, want in blocks.items():
            found = _pattern(name).findall(text)
            if len(found) != 1:
                problems.append("%s: %s missing" % (agent, name))
            elif found[0][2] != want:
                if write:
                    new = fill(new, {name: want})
                else:
                    problems.append("%s: %s drifted" % (agent, name))
        if new != text:
            with open(path, "w", encoding="utf-8") as f:
                f.write(new)
    return problems


def check(root=ROOT):
    return _run(root, write=False)


def sync(root=ROOT):
    return _run(root, write=True)


def main(argv):
    if argv not in ([], ["--check"]):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    problems = check() if argv else sync()
    for p in problems:
        print(p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
