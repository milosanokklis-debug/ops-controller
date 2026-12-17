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
