#!/usr/bin/env python3
"""Render agents/qualifier.md and agents/project-qualifier.md from agents-src/qualifier.md.tmpl.

Usage: gen_qualifiers.py [--check] [--root DIR]
--check writes nothing and exits 1 when a committed agent file differs from its rendering.
"""
import argparse
import os
import re
import sys

VARIANTS = {
    "job": {
        "file": "qualifier.md",
        "name": "qualifier",
        "description": "Turns a hub coding job into a handoff ready for approval. Reads the repos, asks the owner short questions through the hub, then stores the handoff, a spoken brief, the Builder tier, a size estimate and one line of reasoning. Started by the opsctl listener, one run per stage.",
    },
    "project": {
        "file": "project-qualifier.md",
        "name": "project-qualifier",
        "description": "Turns a hub project's section or change job into a handoff ready for approval. Reads the project doc and the job's section, checks them against the repos, then sizes and qualifies like the Qualifier under the job's drive (PLAN or AUTO). Started by the opsctl listener for project_role section and change jobs.",
    },
}
BLOCK = re.compile(r"^\{\{#(job|project)\}\}\n(.*?)^\{\{/\1\}\}\n", re.S | re.M)


def render(template, variant):
    out = BLOCK.sub(lambda m: m.group(2) if m.group(1) == variant else "", template)
    for key in ("name", "description"):
        out = out.replace("{{%s}}" % key, VARIANTS[variant][key])
    if "{{" in out:
        raise ValueError("unrendered placeholder in %s output: %s" % (variant, out[out.index("{{"):][:60]))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    args = ap.parse_args(argv)
    with open(os.path.join(args.root, "agents-src", "qualifier.md.tmpl"), encoding="utf-8") as f:
        template = f.read()
    stale = []
    for variant, v in VARIANTS.items():
        path = os.path.join(args.root, "agents", v["file"])
        text = render(template, variant)
        if args.check:
            try:
                with open(path, encoding="utf-8") as f:
                    same = f.read() == text
            except FileNotFoundError:
                same = False
            if not same:
                stale.append(path)
        else:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
    if stale:
        print("differs from agents-src/qualifier.md.tmpl (run scripts/gen_qualifiers.py): " + ", ".join(stale), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
