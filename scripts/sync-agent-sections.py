#!/usr/bin/env python3
"""Copy the shared hub-builder blocks of agents/shared/hub-builder.md into the agents that carry them.

Usage: sync-agent-sections.py [--check]
Each block sits between `<!-- shared:<name>:start -->` and `<!-- shared:<name>:end -->`. Without --check the text
between the markers in each agent is rewritten from the canonical file. With --check nothing is written. Both print
`<agent>: <block> drifted|missing` per problem and exit 1 when any remains.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CANON = os.path.join("agents", "shared", "hub-builder.md")
AGENTS = ("builder.md", "ui-builder.md", "ui-forge.md")


def _pattern(name):
    return re.compile(r"(<!-- shared:%s:start -->\n)(.*?)(<!-- shared:%s:end -->)" % (name, name), re.S)


def _read(path):
    with open(path) as f:
        return f.read()


def _blocks(root):
    text = _read(os.path.join(root, CANON))
    return {m.group(1): m.group(2) for m in re.finditer(r"<!-- shared:([a-z-]+):start -->\n(.*?)<!-- shared:\1:end -->",
                                                         text, re.S)}


def _run(root, write):
    problems = []
    blocks = _blocks(root)
    for agent in AGENTS:
        path = os.path.join(root, "agents", agent)
        text = new = _read(path)
        for name, want in blocks.items():
            found = _pattern(name).findall(text)
            if len(found) != 1:
                problems.append("%s: %s missing" % (agent, name))
            elif found[0][1] != want:
                if write:
                    new = _pattern(name).sub(lambda m: m.group(1) + want + m.group(3), new)
                else:
                    problems.append("%s: %s drifted" % (agent, name))
        if new != text:
            with open(path, "w") as f:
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
