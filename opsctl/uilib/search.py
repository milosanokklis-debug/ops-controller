"""`opsctl ui-lib search`, `show` and `pick`: a few short, different results, and a memory of what was used lately."""
import datetime
import glob
import json
import math
import os
import random
import re

from opsctl import config
from opsctl.uilib import check, store

HUES = (("red", 10, 40), ("orange", 40, 80), ("yellow", 80, 115), ("green", 115, 170), ("teal", 170, 220),
        ("blue", 220, 285), ("purple", 285, 325), ("pink", 325, 370))
NEUTRALS = ("black", "gray", "white")
COLOR_NAMES = tuple(h[0] for h in HUES) + NEUTRALS
NEAR = 0.1
RESULT_CHARS = 390
KEEP = 500


def color_arg(text):
    text = text.lower()
    if text not in COLOR_NAMES and not check.HEX.fullmatch(text):
        raise store.LibraryError("--color: %r is neither #rrggbb nor one of %s" % (text, ", ".join(COLOR_NAMES)), rc=2)
    return text


def color_name(color):
    L, C, h = check.oklch(color)
    if C < 0.04:
        return "white" if L > 0.9 else "black" if L < 0.3 else "gray"
    return next(name for name, lo, hi in HUES if lo <= h < hi or lo <= h + 360 < hi)


def _palette(scheme):
    return [scheme[r] for r in ("primary", "background", "accent")]


def _colors(st, e, mode=None):
    """The entry's main colors, the most telling first: its palette, or the backgrounds measured on its page."""
    if e["kind"] == "colors":
        return [c for m, s in e["schemes"].items() if mode in (None, m) for c in _palette(s)]
    folder = st.media_dir(e)
    outline = store.read_json(os.path.join(folder, "outline.json"), {}) if folder else {}
    return [c for c, _ in outline.get("desktop", {}).get("colors", {}).get("background", [])[:4]]


def _has_color(wanted, colors):
    if wanted in COLOR_NAMES:
        return wanted in map(color_name, colors)
    return any(math.dist(check.lab(wanted), check.lab(c)) <= NEAR for c in colors)


def _filters(st, a):
    """{flag: predicate} of the filters in use."""
    color = a.color and color_arg(a.color)
    rules = {"--use": a.use and (lambda e: a.use in e["uses"]), "--style": a.style and (lambda e: a.style in e["styles"]),
             "--mode": a.mode and (lambda e: e["mode"] in (a.mode, "both")),
             "--color": color and (lambda e: _has_color(color, _colors(st, e, a.mode)))}
    return {flag: rule for flag, rule in rules.items() if rule}


def _matching(entries, rules):
    return [e for e in entries if all(rule(e) for rule in rules)]


def _recency(ids):
    """{id: 0.5 (long ago) to 1 (last)}"""
    return {i: 0.5 + 0.5 * n / len(ids) for n, i in enumerate(ids, 1)}


def _varied(st, found, limit, recent, rng):
    shown, picked = _recency(recent["shown"]), _recency([p["id"] for p in recent["picked"]])
    left = [(e, rng.random() - 3 * shown.get(e["id"], 0) - 4 * picked.get(e["id"], 0), check.host(e["url"]),
             set(e["styles"]), next(map(color_name, _colors(st, e)), None)) for e in found]
    chosen = []

    def score(c):
        _, base, host, styles, hue = c
        alike = [(host == h) + len(styles & s) / len(styles | s) + (hue is not None and hue == u)
                 for _, _, h, s, u in chosen]
        return base - max(alike, default=0)
    while left and len(chosen) < limit:
        best = max(left, key=score)
        left.remove(best)
        chosen.append(best)
    return [c[0] for c in chosen]


def _cut(text, n):
    return text if len(text) <= n else text[:max(0, n - 3)] + "..."


def _result(st, e, mode):
    head = _cut("%s [%s | %s | %s] %s" % (e["id"], ", ".join(e["uses"]), ", ".join(e["styles"]), e["mode"], e["title"]), 170)
    folder = st.media_dir(e)
    if e["kind"] == "colors":
        name = mode if mode in e["schemes"] else sorted(e["schemes"])[-1]
        last = "%s: %s" % (name, " ".join("%s %s" % (r, e["schemes"][name][r]) for r in ("background", "text", "primary", "accent")))
    elif folder:
        last = "images: %s/" % folder
    else:
        last = "link: %s" % _cut(e["url"], 100)
    return "%s\n  borrow: %s\n  %s" % (head, _cut(e["borrow"], RESULT_CHARS - len(head) - len(last) - 16), last)


def _recent_path(st):
    return os.path.join(st.private, "recent.json")


def read_recent(st):
    empty = {"shown": [], "picked": []}
    return dict(empty, **store.read_json(_recent_path(st), empty))


def _remember(st, recent):
    st.make_private()
    store.write_json(_recent_path(st), {k: v[-KEEP:] for k, v in recent.items()})


def search(st, a, say):
    of_kind = [e for e in st.entries() if e["kind"] == a.kind]
    filters = _filters(st, a)
    found = _matching(of_kind, filters.values())
    recent = read_recent(st)
    chosen = _varied(st, found, a.limit, recent, random.Random(a.seed))
    for e in chosen:
        say(_result(st, e, a.mode))
    if len(found) < a.limit:
        without = {flag: len(_matching(of_kind, [r for f, r in filters.items() if f != flag])) for flag in filters}
        best = max(without, key=without.get, default=None)
        if best and without[best] <= len(found):
            best = " ".join(filters)
            without[best] = len(of_kind)
        more = "; drop %s for %d" % (best, without[best]) if best and without[best] > len(found) else ""
        say("%d found%s" % (len(found), more))
    if a.seed is None:
        recent["shown"] += [e["id"] for e in chosen]
        _remember(st, recent)
    return 0


def require_project(project):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._/-]{0,79}", project):
        raise store.LibraryError("--project: give a short plain name", rc=2)


def pick(st, ids, project, say):
    st.named(ids)
    require_project(project)
    recent = read_recent(st)
    recent["picked"] += [{"id": i, "project": project, "on": datetime.date.today().isoformat()} for i in ids]
    _remember(st, recent)
    say("noted: %s for %s" % (", ".join(ids), project))
    return 0


def show(st, entry_id, say):
    e, = st.named([entry_id])
    say(json.dumps(e, indent=1, ensure_ascii=False))
    for i in e.get("catalog", []):
        for path in glob.glob(os.path.join(config.HERE, "skills", "ui-stages", "catalog", "*", i + ".md")):
            say("pattern: %s" % path)
    folder = st.media_dir(e)
    if not folder:
        say("not captured; run: opsctl ui-lib capture %s" % entry_id)
        return 0
    for name in sorted(os.listdir(folder)):
        say(os.path.join(folder, name))
    return 0
