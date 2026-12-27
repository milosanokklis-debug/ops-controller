#!/usr/bin/env python3
"""Count words and lines of the instructions: agents, role tasks, skills, CLAUDE.md/AGENTS.md, handoff template, hub docs.

Usage: instruction_size.py [--root DIR] [--json] [--max-words PATH=N ...]
--max-words exits 1 and names each file over its cap (PATH is relative to the root). The task of a role in
opsctl/roles.json counts as role:<name>.
"""
import argparse
import glob
import json
import os
import sys

SKIP = {".git", "node_modules", "graphify-out"}
GROUPS = {
    "agents": ["agents/*.md"],
    "agents-shared": ["agents/shared/*.md"],
    "skills": ["skills/*/SKILL.md", "plugins/*/skills/*/SKILL.md"],
    "handoff-template": ["docs/handoff-template.md"],
    "hub-docs": ["docs/hub/*.md", "docs/api.md"],
}


def count(text):
    return {"words": len(text.split()), "lines": len(text.splitlines())}


def count_file(path):
    with open(path, encoding="utf-8") as f:
        return count(f.read())


def role_tasks(root):
    path = os.path.join(root, "opsctl", "roles.json")
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return {"role:" + name: count(entry["task"]) for name, entry in sorted(json.load(f).items())}


def claude_files(root):
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP]
        for n in names:
            if n in ("CLAUDE.md", "AGENTS.md"):
                yield os.path.join(dirpath, n)


def measure(root):
    groups = {}
    for name, patterns in GROUPS.items():
        paths = {p for pat in patterns for p in glob.glob(os.path.join(root, pat))}
        groups[name] = sorted(paths)
    groups["claude-md"] = sorted(claude_files(root))
    counted = {name: {os.path.relpath(p, root): count_file(p) for p in paths} for name, paths in groups.items()}
    counted["roles"] = role_tasks(root)
    files, summary = {}, {}
    for name, by_path in counted.items():
        files.update(by_path)
        stats = by_path.values()
        summary[name] = {
            "files": len(stats),
            "words": sum(s["words"] for s in stats),
            "lines": sum(s["lines"] for s in stats),
        }
    return {"files": files, "groups": summary}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=".")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--max-words", action="append", default=[], metavar="PATH=N")
    args = ap.parse_args()
    result = measure(args.root)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        for path, s in sorted(result["files"].items()):
            print("%7d words %5d lines  %s" % (s["words"], s["lines"], path))
        for name, s in result["groups"].items():
            print("%-18s %3d files %7d words %6d lines" % (name, s["files"], s["words"], s["lines"]))
    over = False
    for spec in args.max_words:
        path, _, cap = spec.rpartition("=")
        words = result["files"].get(path, {}).get("words")
        if words is None:
            print("no such instruction file: %s" % path, file=sys.stderr)
            over = True
        elif words > int(cap):
            print("%s: %d words, cap %s" % (path, words, cap), file=sys.stderr)
            over = True
    return 1 if over else 0


if __name__ == "__main__":
    sys.exit(main())
