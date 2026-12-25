#!/usr/bin/env python3
"""Render agents/ui-{tokens,components,layout,state,qa}.md from agents-src/ui-stage.md.tmpl.

Usage: gen_ui_stages.py [--check] [--root DIR]
A `{{#tokens qa}}` ... `{{/}}` block goes only into the stages it names. The `shared:` blocks are filled from
agents/shared/hub-builder.md. --check writes nothing and exits 1 when a committed agent file differs from its rendering.
"""
import argparse
import importlib.util
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
STAGES = ("tokens", "components", "layout", "state", "qa")
BLOCK = re.compile(r"^\{\{#([a-z ]+)\}\}\n(.*?)^\{\{/\}\}\n", re.S | re.M)

_spec = importlib.util.spec_from_file_location("sync_agent_sections", os.path.join(HERE, "sync-agent-sections.py"))
sync = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sync)


def render(template, stage, shared):
    def pick(m):
        names = m.group(1).split()
        unknown = set(names) - set(STAGES)
        if unknown:
            raise ValueError("unknown stage in a template block: %s" % ", ".join(sorted(unknown)))
        return m.group(2) if stage in names else ""

    out = BLOCK.sub(pick, template).replace("{{stage}}", stage)
    if "{{" in out:
        raise ValueError("unrendered placeholder in %s output: %s" % (stage, out[out.index("{{"):][:60]))
    return sync.fill(out, shared)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--root", default=os.path.dirname(HERE))
    args = ap.parse_args(argv)
    with open(os.path.join(args.root, "agents-src", "ui-stage.md.tmpl"), encoding="utf-8") as f:
        template = f.read()
    shared = sync.shared_blocks(args.root)
    stale = []
    for stage in STAGES:
        path = os.path.join(args.root, "agents", "ui-%s.md" % stage)
        text = render(template, stage, shared)
        if args.check:
            with open(path, encoding="utf-8") as f:
                if f.read() != text:
                    stale.append(path)
        else:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
    if stale:
        print("differs from agents-src/ui-stage.md.tmpl (run scripts/gen_ui_stages.py): " + ", ".join(stale), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
