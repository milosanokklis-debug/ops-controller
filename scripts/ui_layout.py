#!/usr/bin/env python3
"""Route checks for the ui-layout stage (stdlib only).

Usage:
  ui_layout.py check-routes <routes.md>
      routes.md holds the table "| route | layout | loading | error | nav | mobile |" (route group names in
      parentheses are allowed). Prints "<route>: missing <column>" for each empty cell, exit 1, else "ok".
"""
import sys

COLUMNS = ("route", "layout", "loading", "error", "nav", "mobile")


def _rows(text):
    """Yield the cell lists of the table whose header is COLUMNS; [] when there is none."""
    inside = False
    for line in text.splitlines():
        if not line.startswith("|"):
            inside = False
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if tuple(c.lower() for c in cells) == COLUMNS:
            inside = True
        elif inside and not set(line) <= set("|-: "):
            yield cells


def check_routes(path):
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        return ["%s: cannot read: %s" % (path, e.strerror)]
    rows = list(_rows(text))
    if not rows:
        return ["%s: no route table with columns %s" % (path, " | ".join(COLUMNS))]
    out = []
    for cells in rows:
        cells += [""] * (len(COLUMNS) - len(cells))
        out += ["%s: missing %s" % (cells[0] or "(unnamed row)", name) for name, cell in zip(COLUMNS[1:], cells[1:]) if not cell]
    return out


def main(argv):
    if len(argv) != 2 or argv[0] != "check-routes":
        print(__doc__, file=sys.stderr)
        return 2
    problems = check_routes(argv[1])
    print("\n".join(problems) if problems else "ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
