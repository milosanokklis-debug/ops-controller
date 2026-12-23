"""`opsctl ui-lib check-direction`: is a written direction built from real, different and fresh entries?
The format is in skills/ui-stages/direction.md."""
import datetime
import re

from opsctl.uilib import check, search, store

FIELDS = ("Brief", "Page type", "Signature", "Search cost")
KIND_OF = {"layout": "layouts", "navigation": "navigation", "colors": "colors", "components": "libraries",
           "motion": "animations"}
UNIQUE = ("layout", "navigation", "colors")
REUSE_DAYS = 90


def _fields(text):
    return {name: value.strip() for name, value in re.findall(r"(?m)^(%s):(.*)$" % "|".join(FIELDS), text)}


def _rows(text):
    """[[part, id, take, why]] of the table, without its two head lines; a broken row keeps its odd length."""
    rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in text.splitlines()
            if line.lstrip().startswith("|")]
    return [r for r in rows if r[0] != "part" and set(r[0]) - set("-: ")]


def _field_problems(fields):
    out = ["%s: missing or empty" % name for name in FIELDS if not fields.get(name)]
    page = fields.get("Page type")
    if page and page not in check.USES:
        out.append("Page type: %r is not one of %s" % (page, ", ".join(check.USES)))
    return out


def _row_problems(row, by_id):
    if len(row) != 4:
        return ["%s: a row needs 4 cells (part, id, take, why), not %d" % (row[0], len(row))]
    part, entry_id, take, why = row
    if part not in KIND_OF:
        return ["%s: not one of %s" % (part, ", ".join(KIND_OF))]
    out = []
    none = entry_id == "none" and part not in UNIQUE
    if not none:
        if entry_id not in by_id:
            out.append("%s: no such entry: %s" % (part, entry_id))
        elif by_id[entry_id]["kind"] != KIND_OF[part]:
            out.append("%s: %s is of kind %s, not %s" % (part, entry_id, by_id[entry_id]["kind"], KIND_OF[part]))
        if not take:
            out.append("%s: take is empty" % part)
    if not why:
        out.append("%s: why is empty" % part)
    return out


def _reuse(st, project):
    """{id: (project, day)} of what other projects picked in the last REUSE_DAYS."""
    since = (datetime.date.today() - datetime.timedelta(days=REUSE_DAYS)).isoformat()
    return {p["id"]: (p["project"], p["on"]) for p in search.read_recent(st)["picked"]
            if p["on"] >= since and p["project"].casefold() != project.casefold()}


def problems(st, text, project):
    rows = [[c.strip("`") for c in r[:2]] + r[2:] for r in _rows(text)]
    by_id = {e["id"]: e for e in st.entries()}
    out = _field_problems(_fields(text))
    for part in KIND_OF:
        n = sum(r[0] == part for r in rows)
        if not n:
            out.append("%s: no row in the table" % part)
        elif n > 1 and part in UNIQUE:
            out.append("%s: needs one row, not %d" % (part, n))
    for row in rows:
        out += _row_problems(row, by_id)
    chosen = {r[0]: by_id[r[1]] for r in rows if r[0] in UNIQUE and len(r) > 1 and r[1] in by_id}
    parts_of = {}
    for part, e in chosen.items():
        parts_of.setdefault(check.host(e["url"]), []).append(part)
    out += ["%s: all from %s; take each from another site" % (" and ".join(parts), host)
            for host, parts in parts_of.items() if len(parts) > 1]
    used = _reuse(st, project)
    out += ["%s: %s was picked for %s on %s; choose another" % (part, e["id"], *used[e["id"]])
            for part, e in chosen.items() if e["id"] in used]
    return out


def run(st, path, project, say):
    search.require_project(project)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as e:
        raise store.LibraryError("%s: %s" % (path, e), rc=2)
    found = problems(st, text, project)
    say("\n".join(found) or "ok")
    return 1 if found else 0
