#!/usr/bin/env python3
"""Validate the ui-stages catalogs: one folder per stage, an index.md and one <id>.md per entry.

Usage: check_ui_catalog.py [root]   (default: skills/ui-stages/catalog, which also enforces MINIMUMS)
Prints one problem per line and exits 1 when there is any, else prints "ok".
"""
import datetime
import os
import re
import sys

STAGES = ("tokens", "components", "layout", "state", "qa")
FIELDS = ("id", "title", "source", "license", "copied", "read_on")
HEADINGS = ("## When to use", "## Example", "## Adapt to another stack", "## Anti-patterns", "## Check")
COPY_LICENSES = ("MIT", "Apache-2.0")
INDEX_MAX = 160
MINIMUMS = {"tokens": 30, "components": 40, "layout": 25, "state": 25, "qa": 40}
ID = re.compile(r"[a-z0-9-]+")
INDEX_LINE = re.compile(r"- \[([a-z0-9-]+)\]\(([a-z0-9-]+)\.md\): \S.*")
FRONTMATTER = re.compile(r"---\n(.*?)\n---\n(.*)", re.S)


def _entry(path, rel, stem):
    with open(path, encoding="utf-8") as f:
        m = FRONTMATTER.match(f.read())
    if not m:
        return ["%s: no frontmatter between --- lines" % rel]
    meta = dict(line.split(":", 1) for line in m.group(1).splitlines() if ":" in line)
    meta = {k.strip(): v.strip() for k, v in meta.items()}
    out = ["%s: missing field %s" % (rel, k) for k in FIELDS if not meta.get(k)]
    if meta.get("id") and (meta["id"] != stem or not ID.fullmatch(meta["id"])):
        out.append("%s: id %r must equal the file name %r and match [a-z0-9-]+" % (rel, meta["id"], stem))
    if meta.get("source") and not re.fullmatch(r"https://\S+", meta["source"]):
        out.append("%s: source %r is not an https:// URL" % (rel, meta["source"]))
    if meta.get("copied") and meta["copied"] not in ("true", "false"):
        out.append("%s: copied %r must be true or false" % (rel, meta["copied"]))
    if meta.get("copied") == "true" and meta.get("license") not in COPY_LICENSES:
        out.append("%s: copied code needs license %s, not %r" % (rel, " or ".join(COPY_LICENSES), meta.get("license")))
    if meta.get("read_on"):
        try:
            day = datetime.date.fromisoformat(meta["read_on"])
        except ValueError:
            day = None
        if day is None or day.isoformat() != meta["read_on"]:
            out.append("%s: read_on %r is not a valid YYYY-MM-DD date" % (rel, meta["read_on"]))
        elif day > datetime.date.today():
            out.append("%s: read_on %s is in the future" % (rel, day))
    body = m.group(2).splitlines()
    out += ["%s: missing heading %r" % (rel, h) for h in HEADINGS if h not in body]
    return out


def _stage(folder, stage, minimum=0):
    names = [f for f in os.listdir(folder) if f.endswith(".md") and f != "index.md"]
    out = ["%s/%s: not a file" % (stage, f) for f in names if not os.path.isfile(os.path.join(folder, f))]
    entries = sorted(f[:-3] for f in names if os.path.isfile(os.path.join(folder, f)))
    for stem in entries:
        out += _entry(os.path.join(folder, stem + ".md"), "%s/%s.md" % (stage, stem), stem)
    if len(entries) < minimum:
        out.append("%s: %d entries, needs at least %d" % (stage, len(entries), minimum))
    index = os.path.join(folder, "index.md")
    if not os.path.isfile(index):
        return out + ["%s/index.md: missing" % stage]
    seen = []
    with open(index, encoding="utf-8") as f:
        for n, line in enumerate(f.read().splitlines(), 1):
            if not line.startswith("- "):
                continue
            where = "%s/index.md:%d" % (stage, n)
            m = INDEX_LINE.fullmatch(line)
            if not m or m.group(1) != m.group(2):
                out.append("%s: not of the form '- [<id>](<id>.md): <summary>'" % where)
                continue
            if len(line) > INDEX_MAX:
                out.append("%s: line is %d characters, over %d" % (where, len(line), INDEX_MAX))
            if m.group(1) not in entries:
                out.append("%s: line for %s.md has no file" % (where, m.group(1)))
            seen.append(m.group(1))
    for stem in entries:
        if seen.count(stem) != 1:
            out.append("%s/%s.md: has %d index lines in %s/index.md, needs exactly 1" % (stage, stem, seen.count(stem), stage))
    return out


def validate(catalog_root, minimums=None):
    """Problems in the catalog under catalog_root, one string each naming the file; [] when it is valid.

    minimums maps a stage to its least entry count.
    """
    minimums = minimums or {}
    out = []
    for name in sorted(os.listdir(catalog_root)):
        folder = os.path.join(catalog_root, name)
        if not os.path.isdir(folder):
            continue
        if name not in STAGES:
            out.append("%s: unknown stage folder (stages: %s)" % (name, ", ".join(STAGES)))
            continue
        out += _stage(folder, name, minimums.get(name, 0))
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    root = argv[0] if argv else os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                             "skills", "ui-stages", "catalog")
    minimums = {} if argv else MINIMUMS
    if not os.path.isdir(root):
        print("%s: not a folder" % root, file=sys.stderr)
        return 2
    problems = validate(root, minimums)
    print("\n".join(problems) if problems else "ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
