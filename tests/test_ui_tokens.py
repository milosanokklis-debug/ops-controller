"""scripts/ui_tokens.py: build tokens.json + tokens.css from a brief, and check them."""
import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "ui_tokens.py")
BRIEF = os.path.join(ROOT, "tests", "fixtures", "ui_tokens", "brief.json")
ALIAS = re.compile(r"\{([^{}]+)\}")


def run(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)


def build(outdir, brief=BRIEF):
    r = run("build", brief, outdir)
    assert r.returncode == 0, r.stdout + r.stderr
    with open(os.path.join(outdir, "tokens.json")) as f:
        return json.load(f)


def tokens(node, path=()):
    if "$value" in node or "$type" in node:
        yield ".".join(path), node
        return
    for k, v in node.items():
        if not k.startswith("$"):
            yield from tokens(v, path + (k,))


def aliases(value):
    if isinstance(value, str):
        return ALIAS.findall(value)
    if isinstance(value, dict):
        return [a for v in value.values() for a in aliases(v)]
    if isinstance(value, list):
        return [a for v in value for a in aliases(v)]
    return []


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = build(self.tmp.name)

    def test_every_token_has_value_and_type_and_aliases_resolve(self):
        found = dict(tokens(self.data))
        self.assertGreater(len(found), 40)
        for path, tok in found.items():
            self.assertIn("$value", tok, path)
            self.assertIn("$type", tok, path)
            for a in aliases(tok["$value"]):
                self.assertIn(a, found, "%s -> {%s}" % (path, a))
                self.assertNotEqual(a, path)

    def test_css_has_theme_and_dark_blocks(self):
        with open(os.path.join(self.tmp.name, "tokens.css")) as f:
            css = f.read()
        self.assertIn("@theme", css)
        for prefix in ("--color-", "--text-", "--spacing:", "--radius-", "--shadow-", "--duration-", "--ease-"):
            self.assertIn(prefix, css)
        self.assertRegex(css, r"\.dark|\[data-theme=dark\]")
        self.assertIn("prefers-reduced-motion", css)

    def test_same_output_on_a_second_run(self):
        with tempfile.TemporaryDirectory() as second:
            build(second)
            for name in ("tokens.json", "tokens.css"):
                with open(os.path.join(self.tmp.name, name)) as a, open(os.path.join(second, name)) as b:
                    self.assertEqual(a.read(), b.read(), name)

    def test_brief_drives_the_values(self):
        with tempfile.TemporaryDirectory() as d:
            brief = os.path.join(d, "brief.json")
            with open(BRIEF) as f:
                b = json.load(f)
            b.update(spacing_unit=8, radius=4)
            with open(brief, "w") as f:
                json.dump(b, f)
            data = build(os.path.join(d, "out"), brief)
        self.assertEqual(data["spacing"]["base"]["$value"], "0.5rem")
        self.assertEqual(data["radius"]["md"]["$value"], "0.25rem")

    def test_bad_brief_is_refused_naming_the_field(self):
        with tempfile.TemporaryDirectory() as d:
            brief = os.path.join(d, "brief.json")
            with open(brief, "w") as f:
                json.dump({"brand_hue": 900}, f)
            r = run("build", brief, d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("brand_hue", r.stdout + r.stderr)

    def test_non_object_brief_is_refused_not_a_crash(self):
        with tempfile.TemporaryDirectory() as d:
            brief = os.path.join(d, "brief.json")
            with open(brief, "w") as f:
                f.write("[]")
            r = run("build", brief, d)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)


class DirectionTest(unittest.TestCase):
    """The color scheme and typefaces of a written direction, given as `palette` and `fonts`."""
    LIGHT = {"background": "#fffaf0", "surface": "#f3ead8", "text": "#1d1a14", "muted": "#5f5847", "primary": "#0b5d3b",
             "on_primary": "#ffffff", "border": "#d9cdb4", "accent": "#d9480f"}
    DARK = {"background": "#12140f", "surface": "#1c2018", "text": "#f2efe6", "muted": "#a9a898", "primary": "#8fd6a8",
            "on_primary": "#0b1f14", "border": "#33382c", "accent": "#ff9d5c"}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = os.path.join(tmp.name, "out")
        self.brief = os.path.join(tmp.name, "brief.json")

    def run_build(self, **brief):
        with open(self.brief, "w") as f:
            json.dump(brief, f)
        return run("build", self.brief, self.out)

    def built(self, **brief):
        r = self.run_build(**brief)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.out, "tokens.json")) as f, open(os.path.join(self.out, "tokens.css")) as g:
            return json.load(f), g.read()

    def test_a_two_mode_palette_and_a_display_font_reach_the_tokens(self):
        data, css = self.built(palette={"light": self.LIGHT, "dark": self.DARK},
                               fonts={"sans": ["Source Sans 3", "sans-serif"], "display": ["Fraunces", "serif"]})
        for mode, scheme in (("light", self.LIGHT), ("dark", self.DARK)):
            got = {k: t["$value"] for k, t in data["color"][mode].items()}
            self.assertEqual(got, {"background": scheme["background"], "surface": scheme["surface"],
                                   "foreground": scheme["text"], "muted-foreground": scheme["muted"],
                                   "primary": scheme["primary"], "primary-foreground": scheme["on_primary"],
                                   "border": scheme["border"], "accent": scheme["accent"]})
            for name, value in got.items():
                self.assertIn("  --%s: %s;" % (name, value), css)
        self.assertIn("  --color-accent: var(--accent);", css)
        self.assertEqual(data["font"]["display"], {"$value": ["Fraunces", "serif"], "$type": "fontFamily"})
        self.assertIn('  --font-sans: "Source Sans 3", sans-serif;', css)
        self.assertIn("  --font-display: Fraunces, serif;", css)
        r = run("check", os.path.join(self.out, "tokens.json"))
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"))

    def test_the_ramps_follow_the_palette(self):
        data, _ = self.built(palette={"light": dict(self.LIGHT, primary="#111111")})
        for ramp in data["palette"].values():
            for step in ramp.values():
                self.assertLess(float(step["$value"].split()[1]), 0.01, "a black primary gives no colored ramp")

    def test_a_palette_with_one_mode_builds_that_mode(self):
        data, css = self.built(palette={"dark": self.DARK})
        self.assertEqual(list(data["color"]), ["dark"])
        self.assertNotIn(":root {\n  --background", css)

    def test_a_low_contrast_palette_is_refused_naming_the_pair(self):
        r = self.run_build(palette={"light": dict(self.LIGHT, muted="#b8b09c")})
        self.assertEqual(r.returncode, 1)
        self.assertIn("color.light.muted-foreground on color.light.background", r.stderr)
        self.assertFalse(os.path.exists(self.out))

    def test_a_bad_palette_or_font_is_refused_naming_the_key(self):
        for key, value in (("palette", {}), ("palette", {"dim": self.DARK}), ("palette", {"light": {"background": "#fff"}}),
                           ("palette", {"light": dict(self.LIGHT, accent="red")}), ("palette", []), ("fonts", {"display": ["A"]}),
                           ("fonts", {"sans": []}), ("fonts", {"sans": "Inter"}), ("fonts", {"sans": ["a; } body {"]})):
            r = self.run_build(**{key: value})
            self.assertEqual(r.returncode, 1, value)
            self.assertIn("invalid %s=" % key, r.stderr)
        r = self.run_build(palette={"light": self.LIGHT}, modes=["light", "dark"])
        self.assertEqual(r.returncode, 1)
        self.assertIn("invalid modes=", r.stderr)

    def test_a_brief_without_the_keys_gives_the_same_output_as_before(self):
        with open(BRIEF) as f:
            self.built(**json.load(f))
        for name in ("tokens.json", "tokens.css"):
            with open(os.path.join(self.out, name)) as new, open(os.path.join(os.path.dirname(BRIEF), name)) as old:
                self.assertEqual(new.read(), old.read(), name)


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = build(self.tmp.name)

    def check(self, data):
        path = os.path.join(self.tmp.name, "edited.json")
        with open(path, "w") as f:
            json.dump(data, f)
        return run("check", path)

    def test_built_tokens_pass(self):
        r = run("check", os.path.join(self.tmp.name, "tokens.json"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_contrast_pairs_cover_light_and_dark(self):
        pairs = self.data["$extensions"]["ui-tokens"]["pairs"]
        names = {p["foreground"] for p in pairs}
        for mode in ("light", "dark"):
            for want in ("foreground", "muted-foreground", "primary-foreground"):
                self.assertIn("color.%s.%s" % (mode, want), names)

    def test_dangling_alias_is_named(self):
        d = copy.deepcopy(self.data)
        d["color"]["light"]["border"]["$value"] = "{palette.nope.1}"
        r = self.check(d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("color.light.border", r.stdout)

    def test_alias_cycle_is_named(self):
        d = copy.deepcopy(self.data)
        d["color"]["light"]["border"]["$value"] = "{color.light.surface}"
        d["color"]["light"]["surface"]["$value"] = "{color.light.border}"
        r = self.check(d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("cycle", r.stdout)
        self.assertIn("color.light.border", r.stdout)

    def test_missing_type_is_named(self):
        d = copy.deepcopy(self.data)
        del d["radius"]["md"]["$type"]
        r = self.check(d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("radius.md", r.stdout)

    def test_hex_pair_ratio_matches_the_known_wcag_value(self):
        d = copy.deepcopy(self.data)
        d["color"]["light"]["foreground"]["$value"] = "#777777"
        d["color"]["light"]["background"]["$value"] = "#ffffff"
        r = self.check(d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("4.48:1", r.stdout)

    def test_low_contrast_pair_is_named(self):
        d = copy.deepcopy(self.data)
        d["color"]["dark"]["muted-foreground"]["$value"] = "oklch(0.45 0 0)"
        r = self.check(d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("color.dark.muted-foreground", r.stdout)
        self.assertIn("4.5", r.stdout)


if __name__ == "__main__":
    unittest.main()
