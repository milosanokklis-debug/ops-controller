"""`opsctl ui-lib check`: the format, duplicates and images of the UI reference library (FORMAT.md is the reference)."""
import datetime
import glob
import importlib.util
import math
import os
import re
import urllib.parse

from opsctl import config
from opsctl.uilib import store

USES = ("dashboard", "app", "homepage", "landing", "pricing", "docs", "portfolio", "shop", "blog", "settings", "sign-in",
        "other")
STYLES = ("minimal", "editorial", "swiss", "brutalist", "playful", "bold", "elegant", "luxury", "retro", "futuristic",
          "organic", "technical", "corporate", "handmade", "dense", "airy", "bento", "typographic", "photographic",
          "illustrated", "3d", "motion-rich", "monochrome", "colorful", "pastel", "neon", "gradient", "glass", "warm",
          "cool")
MODES = ("light", "dark", "both")
DENSITIES = ("airy", "balanced", "dense")
ROLES = ("background", "surface", "text", "muted", "primary", "on_primary", "border", "accent")
CONTRASTS = {"text": ("text", "background"), "muted": ("muted", "background"), "on_primary": ("on_primary", "primary")}
PALETTE_DISTANCE = 0.03
IMAGE_NAMES = {"webp": "WebP", "png": "PNG", "jpg": "JPEG"}
ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
HEX = re.compile(r"#[0-9a-f]{6}")


def _ui_tokens():
    spec = importlib.util.spec_from_file_location("ui_tokens", os.path.join(config.HERE, "scripts", "ui_tokens.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_TOKENS = _ui_tokens()


def oklch(color):
    return _TOKENS._parse_color(color)


def contrast(scheme):
    return {k: round(_TOKENS.contrast(oklch(scheme[a]), oklch(scheme[b])), 1) for k, (a, b) in CONTRASTS.items()}


def _text(v, lo=1, hi=300):
    ok = isinstance(v, str) and v.isprintable() and v == v.strip() and lo <= len(v) <= hi
    return None if ok else "must be one line of %d to %d characters" % (lo, hi)


def _https(v):
    ok = isinstance(v, str) and re.fullmatch(r"https://[a-z0-9.-]+\.[a-z0-9-]+(?:[/?#][!-~]*)?", v) and len(v) <= 300
    return None if ok else "%r is not a public https:// URL (lower case host, no user or port)" % (v,)


def _choice(options):
    return lambda v: None if v in options else "%r is not one of %s" % (v, ", ".join(options))


def _tags(options):
    def rule(v):
        if not isinstance(v, list) or not v or len(set(map(str, v))) != len(v):
            return "must be a list with no repeats and at least one tag"
        bad = [repr(x) for x in v if x not in options]
        return "unknown %s (FORMAT.md has the list)" % ", ".join(bad) if bad else None
    return rule


def _texts(v):
    ok = isinstance(v, list) and 1 <= len(v) <= 20 and all(_text(x, hi=80) is None for x in v)
    return None if ok else "must be a list of 1 to 20 short texts"


def _found_on(v):
    if not isinstance(v, dict) or set(v) != {"name", "url", "award"}:
        return "must hold exactly name, url and award (null when there is none)"
    return _text(v["name"], hi=80) or _https(v["url"]) or (v["award"] is not None and _text(v["award"], hi=80)) or None


def _date(v):
    try:
        day = datetime.date.fromisoformat(v)
    except (TypeError, ValueError):
        day = None
    if day is None or day.isoformat() != v:
        return "%r is not a YYYY-MM-DD date" % (v,)
    return "%s is in the future" % v if day > datetime.date.today() else None


def _catalog(v):
    if not isinstance(v, list) or not v:
        return "must be a list of catalog ids; leave it out when there is none"
    base = os.path.join(config.HERE, "skills", "ui-stages", "catalog", "*")
    bad = [repr(x) for x in v if not (isinstance(x, str) and ID.fullmatch(x) and glob.glob(os.path.join(base, x + ".md")))]
    return "no such catalog entry: %s" % ", ".join(bad) if bad else None


def _schemes(v):
    if not isinstance(v, dict) or not v or set(v) - {"light", "dark"}:
        return "must hold light, dark or both"
    for mode, s in v.items():
        if not isinstance(s, dict) or set(s) != set(ROLES):
            return "%s must hold exactly the roles %s" % (mode, ", ".join(ROLES))
        bad = [r for r in ROLES if not (isinstance(s[r], str) and HEX.fullmatch(s[r]))]
        if bad:
            return "%s: %s must be #rrggbb in lower case" % (mode, ", ".join(bad))
    return None


_NOTE = lambda v: _text(v, 40, 300)
_BEHAVIOUR = {"how": _text, "phone": _text, "a11y": _text, "reduced_motion": _text}


def _slug(v):
    ok = isinstance(v, str) and ID.fullmatch(v) and len(v) <= 60
    return None if ok else "%r must be lower case letters, digits and single dashes, at most 60" % (v,)


COMMON = {"id": _slug, "kind": _choice(store.KINDS), "title": lambda v: _text(v, hi=80), "url": _https, "uses": _tags(USES),
          "styles": _tags(STYLES), "mode": _choice(MODES), "found_on": _found_on, "read_on": _date, "why": _NOTE,
          "borrow": _NOTE}
BY_KIND = {
    "layouts": {"sections": _texts, "grid": _text, "type_scale": _text, "density": _choice(DENSITIES)},
    "navigation": dict(_BEHAVIOUR, pattern=_slug),
    "animations": _BEHAVIOUR,
    "colors": {"schemes": _schemes, "contrast": lambda v: None if isinstance(v, dict) else "must be an object",
               "measured": lambda v: None if isinstance(v, bool) else "must be true or false"},
    "libraries": {"license": lambda v: _text(v, hi=80), "framework": _texts, "best_at": _text},
}
OPTIONAL = {"catalog": _catalog}


def format_problems(e):
    """What is wrong with one entry by itself, each line naming it."""
    name = store.label(e)
    if e.get("kind") not in store.KINDS:
        return ["%s: kind: %s" % (name, _choice(store.KINDS)(e.get("kind")))]
    need = dict(COMMON, **BY_KIND[e["kind"]])
    out = ["%s: missing field %s" % (name, k) for k in need if k not in e]
    out += ["%s: unknown field %r" % (name, k) for k in e if k not in need and k not in OPTIONAL]
    for k, rule in dict(need, **OPTIONAL).items():
        why = rule(e[k]) if k in e else None
        if why:
            out.append("%s: %s: %s" % (name, k, why))
    if e["kind"] == "colors" and not out:
        modes = set(e["schemes"])
        if {"light": {"light"}, "dark": {"dark"}, "both": {"light", "dark"}}[e["mode"]] != modes:
            out.append("%s: mode: %s does not match the schemes %s" % (name, e["mode"], ", ".join(sorted(modes))))
        right = {m: contrast(s) for m, s in e["schemes"].items()}
        if e["contrast"] != right:
            out.append("%s: contrast: should be %s" % (name, right))
    return out


def host(url):
    return urllib.parse.urlsplit(url).hostname.removeprefix("www.")


def lab(color):
    L, C, h = oklch(color)
    return L, C * math.cos(math.radians(h)), C * math.sin(math.radians(h))


def _distance(a, b):
    return sum(math.dist(x, y) for x, y in zip(a, b)) / len(ROLES)


def duplicate_problems(entries):
    """Repeated ids, same-kind URLs, layout hosts, navigation patterns and near-identical palettes among well-formed
    entries; the owner's own sites may repeat a pattern."""
    out, seen, palettes = [], {}, []
    for e in entries:
        path = "".join(e["url"].split("/", 3)[3:]).rstrip("/")
        keys = [("id", e["id"]), ("url", (e["kind"], host(e["url"]), path))]
        if e["kind"] == "layouts":
            keys.append(("host", host(e["url"])))
        if e["kind"] == "navigation" and "own" not in e:
            keys.append(("pattern", e["pattern"]))
        for what, key in keys:
            if (what, key) in seen:
                out.append("%s: same %s as %s" % (e["id"], what, seen[what, key]))
            seen.setdefault((what, key), e["id"])
        for mode, scheme in e.get("schemes", {}).items():
            labs = [lab(scheme[r]) for r in ROLES]
            out += ["%s: %s palette is nearly the same as %s" % (e["id"], mode, i) for i, m, other in palettes
                    if m == mode and _distance(labs, other) < PALETTE_DISTANCE]
            palettes.append((e["id"], mode, labs))
    return out


def media_problems(st, entries):
    """Dead images of the entries that need one, and capture folders that belong to no entry."""
    out = []
    for e in entries:
        if e["kind"] not in store.IMAGE_KINDS:
            continue
        folder, own = st.media_dir(e) or "", "own" in e
        kinds = tuple(IMAGE_NAMES) if own else ("webp",)
        for name in store.IMAGES[:2] if own else store.IMAGES:
            paths = [os.path.join(folder, "%s.%s" % (name, k)) for k in kinds]
            why = _image_problem(next(filter(os.path.isfile, paths), paths[0]), kinds)
            if why:
                out.append("%s: %s.webp is %s" % (e["id"], name, why))
    ids = {e["id"] for e in entries}
    for root in st.roots():
        captures = os.path.join(root, "captures")
        for name in sorted(os.listdir(captures)) if os.path.isdir(captures) else ():
            if name not in ids:
                out.append("%s: %s has no entry" % (name, os.path.join(captures, name)))
    return out


def image_kind(path):
    """The image type its first bytes say, or None."""
    with open(path, "rb") as f:
        head = f.read(12)
    if head[:4] == b"RIFF" and head[8:] == b"WEBP":
        return "webp"
    return "png" if head[:8] == b"\x89PNG\r\n\x1a\n" else "jpg" if head[:3] == b"\xff\xd8\xff" else None


def _image_problem(path, kinds):
    if not os.path.isfile(path):
        return "missing"
    if not os.path.getsize(path):
        return "empty"
    return None if image_kind(path) in kinds else "not a %s image" % " or ".join(IMAGE_NAMES[k] for k in kinds)


def counts(entries):
    lines = []
    for kind in store.KINDS:
        of = [e for e in entries if e["kind"] == kind]
        per = ["%s %d" % (u, sum(u in e["uses"] for e in of)) for u in USES if any(u in e["uses"] for e in of)]
        lines.append("%s: %d%s" % (kind, len(of), " (%s)" % ", ".join(per) if per else ""))
    return lines


def run(st, media=False):
    """(lines to print, rc)"""
    entries, problems = store.read_library(st.library)
    good = []
    own = [(e, {k: v for k, v in e.items() if k != "own"}) for e in st.own_entries()]
    for e, fields in [(e, e) for e in entries] + own:
        bad = format_problems(fields)
        problems += bad
        if not bad:
            good.append(e)
    problems += duplicate_problems(good)
    if media:
        problems += media_problems(st, good)
    return (problems or ["ok"]) + counts(good), 1 if problems else 0
