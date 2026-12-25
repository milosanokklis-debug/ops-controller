#!/usr/bin/env python3
"""Design tokens for the ui-tokens stage: build tokens.json (W3C DTCG) and Tailwind v4 tokens.css from a brief, and check them.

Usage:
  ui_tokens.py build <brief.json> <outdir>   write <outdir>/tokens.json and <outdir>/tokens.css
  ui_tokens.py check <tokens.json>           problems one per line and exit 1, else "ok"

Brief keys (all optional): name, brand_hue 0-360, modes [light, dark], base_font_size px, type_ratio,
spacing_unit px, radius px, motion "full"|"subtle", and from a written direction:
  palette  {"light": {...}, "dark": {...}}, one or both: the eight #rrggbb roles of a library color scheme (background,
           surface, text, muted, primary, on_primary, border, accent). It replaces brand_hue, and modes defaults to its own.
  fonts    {"sans": [families], "display": [families]}; display is optional.
"""
import json
import math
import os
import re
import sys

DEFAULTS = {"name": "ui", "brand_hue": 250, "modes": ["light", "dark"], "base_font_size": 16, "type_ratio": 1.25,
            "spacing_unit": 4, "radius": 8, "motion": "full", "palette": None, "fonts": {"sans": ["Inter", "ui-sans-serif", "system-ui", "sans-serif"]}}
PALETTE_ROLES = {"background": "background", "foreground": "text", "surface": "surface", "muted-foreground": "muted",
                 "primary": "primary", "primary-foreground": "on_primary", "border": "border", "accent": "accent"}
STEPS = (50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950)
LIGHTNESS = (0.98, 0.95, 0.90, 0.82, 0.72, 0.62, 0.52, 0.42, 0.32, 0.22, 0.15)
MIN_CONTRAST = 4.5
TEXT_SIZES = (("xs", -2), ("sm", -1), ("base", 0), ("lg", 1), ("xl", 2), ("2xl", 3), ("3xl", 4))
DURATIONS = {"full": (150, 250, 400), "subtle": (100, 150, 200)}
ALIAS = re.compile(r"\{([^{}]+)\}")
OKLCH = re.compile(r"oklch\(\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*\)")
HEX = re.compile(r"#([0-9a-fA-F]{6})")
FAMILY = re.compile(r"[A-Za-z0-9-][A-Za-z0-9 ._-]*")
CSS_IDENTS = re.compile(r"-?[A-Za-z][\w-]*(?: -?[A-Za-z][\w-]*)*")


def _linear_srgb(L, C, h):
    a, b = C * math.cos(math.radians(h)), C * math.sin(math.radians(h))
    l, m, s = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3, (L - 0.1055613458 * a - 0.0638541728 * b) ** 3, \
              (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)


def _in_gamut(rgb):
    return all(-1e-6 <= c <= 1 + 1e-6 for c in rgb)


def clamp_chroma(L, C, h):
    """The largest chroma at or below C that stays inside sRGB at this lightness and hue."""
    if _in_gamut(_linear_srgb(L, C, h)):
        return C
    lo, hi = 0.0, C
    for _ in range(30):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if _in_gamut(_linear_srgb(L, mid, h)) else (lo, mid)
    return lo


def luminance(L, C, h):
    r, g, b = (min(1.0, max(0.0, c)) for c in _linear_srgb(L, C, h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _parse_color(value):
    m = OKLCH.fullmatch(value.strip())
    if m:
        return tuple(float(x) for x in m.groups())
    m = HEX.fullmatch(value.strip())
    if m:
        lin = [(c / 255 / 12.92 if c / 255 <= 0.04045 else ((c / 255 + 0.055) / 1.055) ** 2.4)
               for c in bytes.fromhex(m.group(1))]
        l, mm, s = (0.4122214708 * lin[0] + 0.5363325363 * lin[1] + 0.0514459929 * lin[2],
                    0.2119034982 * lin[0] + 0.6806995451 * lin[1] + 0.1073969566 * lin[2],
                    0.0883024619 * lin[0] + 0.2817188376 * lin[1] + 0.6299787005 * lin[2])
        l, mm, s = l ** (1 / 3), mm ** (1 / 3), s ** (1 / 3)
        a, b = 1.9779984951 * l - 2.4285922050 * mm + 0.4505937099 * s, 0.0259040371 * l + 0.7827717662 * mm - 0.8086757660 * s
        return (0.2104542553 * l + 0.7936177850 * mm - 0.0040720468 * s, math.hypot(a, b),
                math.degrees(math.atan2(b, a)) % 360)
    return None


def contrast(fg, bg):
    hi, lo = sorted((luminance(*fg), luminance(*bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _num(x):
    return ("%.4f" % x).rstrip("0").rstrip(".")


def _oklch(L, C, h):
    return "oklch(%s %s %s)" % (_num(L), _num(C), _num(h))


def _ramp(hue, chroma):
    return {str(step): _oklch(L, clamp_chroma(L, chroma, hue), hue) for step, L in zip(STEPS, LIGHTNESS)}


def _closest(ramp, from_end, against):
    """The ramp step nearest the `against` end of the ramp that still reaches MIN_CONTRAST on it."""
    for step in from_end:
        if contrast(_parse_color(ramp[step]), against) >= MIN_CONTRAST:
            return step
    raise ValueError("no ramp step reaches %s:1 on %s" % (MIN_CONTRAST, _oklch(*against)))


def _tok(value, type_):
    return {"$value": value, "$type": type_}


def _rem(px):
    return "%srem" % _num(round(px / 16, 4))


def _modes(palette, mode):
    n, p = palette["neutral"], palette["primary"]
    light = mode == "light"
    background, surface = ("50", "100") if light else ("950", "900")
    near_bg = [str(s) for s in (STEPS if light else STEPS[::-1])]
    bg, sf = _parse_color(n[background]), _parse_color(n[surface])
    fg = next(s for s in reversed(near_bg) if min(contrast(_parse_color(n[s]), c) for c in (bg, sf)) >= MIN_CONTRAST)
    muted = _closest(n, near_bg, bg)
    primary = _closest(p, near_bg, bg)
    ref = lambda ramp, step: "{palette.%s.%s}" % (ramp, step)
    return {"background": ref("neutral", background), "foreground": ref("neutral", fg), "surface": ref("neutral", surface),
            "muted-foreground": ref("neutral", muted), "primary": ref("primary", primary),
            "primary-foreground": ref("neutral", background), "border": ref("neutral", "200" if light else "800")}


def build_tokens(brief):
    chosen = brief["palette"]
    chroma, hue = _parse_color(next(iter(chosen.values()))["primary"])[1:] if chosen else (0.19, brief["brand_hue"])
    palette = {"neutral": _ramp(hue, min(0.012, chroma)), "primary": _ramp(hue, chroma)}
    data = {"palette": {r: {s: _tok(v, "color") for s, v in ramp.items()} for r, ramp in palette.items()}}
    pairs = []
    data["color"] = {}
    for mode in brief["modes"]:
        sem = {k: chosen[mode][role] for k, role in PALETTE_ROLES.items()} if chosen else _modes(palette, mode)
        data["color"][mode] = {k: _tok(v, "color") for k, v in sem.items()}
        for fg, bg in (("foreground", "background"), ("foreground", "surface"), ("primary-foreground", "primary"),
                       ("muted-foreground", "background")):
            pairs.append({"foreground": "color.%s.%s" % (mode, fg), "background": "color.%s.%s" % (mode, bg)})
    data["font"] = {**{name: _tok(families, "fontFamily") for name, families in brief["fonts"].items()},
                    "weight": {"normal": _tok(400, "fontWeight"), "bold": _tok(700, "fontWeight")}}
    base = brief["base_font_size"]
    data["text"] = {name: _tok(_rem(base * brief["type_ratio"] ** n), "dimension") for name, n in TEXT_SIZES}
    data["spacing"] = {"base": _tok(_rem(brief["spacing_unit"]), "dimension")}
    r = brief["radius"]
    data["radius"] = {name: _tok(_rem(r * k), "dimension") for name, k in (("sm", 0.5), ("md", 1), ("lg", 1.5), ("xl", 2))}
    data["shadow"] = {name: _tok({"color": "oklch(0 0 0 / %s)" % a, "offsetX": "0px", "offsetY": "%dpx" % y,
                                  "blur": "%dpx" % b, "spread": "0px"}, "shadow")
                      for name, a, y, b in (("sm", 0.08, 1, 2), ("md", 0.12, 4, 8), ("lg", 0.16, 12, 24))}
    data["duration"] = {name: _tok("%dms" % ms, "duration") for name, ms in zip(("fast", "base", "slow"), DURATIONS[brief["motion"]])}
    data["ease"] = {"out": _tok([0.16, 1, 0.3, 1], "cubicBezier"), "in-out": _tok([0.65, 0, 0.35, 1], "cubicBezier")}
    data["$extensions"] = {"ui-tokens": {"name": brief["name"], "pairs": pairs}}
    return data


def _shadow_css(v):
    return "%s %s %s %s %s" % (v["offsetX"], v["offsetY"], v["blur"], v["spread"], v["color"])


def build_css(data):
    def val(tok):
        v = tok["$value"]
        if tok["$type"] == "shadow":
            return _shadow_css(v)
        if tok["$type"] == "cubicBezier":
            return "cubic-bezier(%s)" % ", ".join(_num(x) for x in v)
        if tok["$type"] == "fontFamily":
            return ", ".join(f if CSS_IDENTS.fullmatch(f) else '"%s"' % f for f in v)
        return v

    def flat(group, prefix):
        return ["  --%s-%s: %s;" % (prefix, k, val(t)) for k, t in data[group].items()]

    flat_colors = lambda ramp: ["  --color-%s-%s: %s;" % (ramp, s, t["$value"]) for s, t in data["palette"][ramp].items()]
    theme = (["@theme {"] + flat_colors("neutral") + flat_colors("primary") + flat("text", "text")
             + ["  --font-%s: %s;" % (k, val(t)) for k, t in data["font"].items() if k != "weight"]
             + ["  --spacing: %s;" % data["spacing"]["base"]["$value"]]
             + flat("radius", "radius") + flat("shadow", "shadow") + flat("duration", "duration") + flat("ease", "ease") + ["}"])
    resolve = lambda v: "var(--color-%s)" % v[len("{palette."):-1].replace(".", "-") if ALIAS.fullmatch(v) else v
    names = list(next(iter(data["color"].values())))
    blocks = []
    for mode, tokens in data["color"].items():
        sel = ":root" if mode == "light" else ".dark,\n[data-theme=dark]"
        blocks.append("%s {\n%s\n}" % (sel, "\n".join("  --%s: %s;" % (k, resolve(t["$value"])) for k, t in tokens.items())))
    inline = "@theme inline {\n%s\n}" % "\n".join("  --color-%s: var(--%s);" % (k, k) for k in names)
    reduce = "@media (prefers-reduced-motion: reduce) {\n  :root {\n%s\n  }\n}" % "\n".join(
        "    --duration-%s: 0ms;" % k for k in data["duration"])
    return "\n\n".join(["/* generated by scripts/ui_tokens.py from design/tokens.json: do not edit */", "\n".join(theme)] + blocks + [inline, reduce]) + "\n"


def _is_palette(palette):
    return isinstance(palette, dict) and palette and set(palette) <= {"light", "dark"} and all(
        isinstance(scheme, dict) and set(scheme) == set(PALETTE_ROLES.values())
        and all(isinstance(c, str) and HEX.fullmatch(c) for c in scheme.values()) for scheme in palette.values())


def _are_fonts(fonts):
    return isinstance(fonts, dict) and "sans" in fonts and set(fonts) <= {"sans", "display"} and all(
        isinstance(families, list) and families and all(isinstance(f, str) and FAMILY.fullmatch(f) for f in families)
        for families in fonts.values())


def load_brief(path):
    with open(path, encoding="utf-8") as f:
        given = json.load(f)
    brief = {**DEFAULTS, **given}
    has_palette = _is_palette(brief["palette"])
    if has_palette and "modes" not in given:
        brief["modes"] = list(brief["palette"])
    num = lambda k: isinstance(brief[k], (int, float)) and not isinstance(brief[k], bool)
    bad = [k for k, ok in (("brand_hue", num("brand_hue") and 0 <= brief["brand_hue"] <= 360),
                           ("modes", isinstance(brief["modes"], list) and brief["modes"] and set(brief["modes"]) <= set(brief["palette"] if has_palette else ("light", "dark"))),
                           ("palette", has_palette or "palette" not in given),
                           ("fonts", _are_fonts(brief["fonts"])),
                           ("base_font_size", num("base_font_size") and 10 <= brief["base_font_size"] <= 32),
                           ("type_ratio", num("type_ratio") and 1 < brief["type_ratio"] <= 2),
                           ("spacing_unit", num("spacing_unit") and 1 <= brief["spacing_unit"] <= 16),
                           ("radius", num("radius") and 0 <= brief["radius"] <= 32),
                           ("motion", brief["motion"] in DURATIONS)) if not ok]
    if bad:
        raise ValueError("brief %s: invalid %s" % (path, ", ".join("%s=%r" % (k, brief[k]) for k in bad)))
    return brief


def build(brief_path, outdir):
    brief = load_brief(brief_path)
    data = build_tokens(brief)
    problems = check_tokens(data)
    if problems:
        raise ValueError("brief %s: %s" % (brief_path, "; ".join(problems)))
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "tokens.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    with open(os.path.join(outdir, "tokens.css"), "w", encoding="utf-8") as f:
        f.write(build_css(data))


def _tokens(node, path=()):
    if "$value" in node or "$type" in node:
        yield ".".join(path), node
        return
    for k, v in node.items():
        if not k.startswith("$") and isinstance(v, dict):
            yield from _tokens(v, path + (k,))


def _aliases(value):
    if isinstance(value, str):
        return ALIAS.findall(value)
    if isinstance(value, dict):
        return [a for v in value.values() for a in _aliases(v)]
    if isinstance(value, list):
        return [a for v in value for a in _aliases(v)]
    return []


def _resolve(path, found, seen=()):
    """The literal value behind an alias chain, or a problem string."""
    if path in seen:
        return None, "alias cycle %s" % " -> ".join(seen + (path,))
    value = found[path].get("$value")
    m = ALIAS.fullmatch(value) if isinstance(value, str) else None
    if not m:
        return value, None
    if m.group(1) not in found:
        return None, "alias {%s} does not exist" % m.group(1)
    return _resolve(m.group(1), found, seen + (path,))


def check_tokens(data):
    found = dict(_tokens(data))
    out = []
    for path, tok in found.items():
        for key in ("$value", "$type"):
            if key not in tok:
                out.append("%s: missing %s" % (path, key))
        for a in _aliases(tok.get("$value")):
            if a not in found:
                out.append("%s: alias {%s} does not exist" % (path, a))
        if "$value" in tok:
            _, problem = _resolve(path, found)
            if problem and "cycle" in problem:
                out.append("%s: %s" % (path, problem))
    pairs = data.get("$extensions", {}).get("ui-tokens", {}).get("pairs") or []
    if not pairs:
        out.append("$extensions.ui-tokens.pairs: no contrast pairs listed")
    for pair in pairs:
        colors = []
        for role in ("foreground", "background"):
            value, problem = _resolve(pair[role], found) if pair.get(role) in found else (None, "is not a token")
            color = _parse_color(value) if isinstance(value, str) else None
            if color is None:
                out.append("%s: pair %s %s" % (pair.get(role), role, problem or "is not an oklch() or #rrggbb color"))
            colors.append(color)
        if all(colors):
            ratio = contrast(*colors)
            if ratio < MIN_CONTRAST:
                out.append("%s on %s: contrast %.2f:1, needs %s:1" % (pair["foreground"], pair["background"], ratio, MIN_CONTRAST))
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        if len(argv) == 3 and argv[0] == "build":
            build(argv[1], argv[2])
            print("ok")
            return 0
        if len(argv) == 2 and argv[0] == "check":
            with open(argv[1], encoding="utf-8") as f:
                problems = check_tokens(json.load(f))
            print("\n".join(problems) if problems else "ok")
            return 1 if problems else 0
    except (OSError, ValueError, TypeError, AttributeError) as e:
        print(e, file=sys.stderr)
        return 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
