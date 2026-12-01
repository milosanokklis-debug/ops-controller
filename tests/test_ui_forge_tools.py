"""ui-forge's Node tools (skills/ui-forge/tools): gen-import's allow-list, asset-check's tier rules, local-only
shoot and render, and the gates script. Skipped where node (or, for the gates, Chromium) is missing."""
import glob
import json
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "skills", "ui-forge", "tools")
NODE = shutil.which("node")


def node_major():
    if not NODE:
        return 0
    out = subprocess.run([NODE, "--version"], capture_output=True, text=True).stdout.strip()
    return int(out.lstrip("v").split(".")[0] or 0)


def chromium():
    if os.environ.get("CHROME_BIN") and os.path.exists(os.environ["CHROME_BIN"]):
        return True
    base = os.path.expanduser("~/.cache/ms-playwright")
    if glob.glob(os.path.join(base, "chromium-*", "chrome-linux*", "chrome")):
        return True
    return any(os.path.exists(p) for p in ("/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome"))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


@unittest.skipUnless(node_major() >= 18, "needs node 18+")
class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.site = os.path.join(self.tmp.name, "site")
        os.makedirs(os.path.join(self.site, "assets"))
        self.manifest = os.path.join(self.site, "assets", "manifest.json")
        write(self.manifest, json.dumps({"site": "t", "assets": []}) + "\n")
        self.prompt = os.path.join(self.tmp.name, "prompt.txt")
        write(self.prompt, "A slate quarry at dawn, wet stone, low mist. No text, letters or logos.\n")

    def tearDown(self):
        self.tmp.cleanup()

    def tool(self, name, *args, timeout=60):
        p = subprocess.run([NODE, os.path.join(TOOLS, name)] + list(args), capture_output=True, text=True,
                           timeout=timeout, cwd=self.tmp.name)
        return p.returncode, p.stdout + p.stderr


class GenImportTest(Case):
    def gen(self, url, prompt=None):
        with open(self.manifest) as f:
            before = f.read()
        rc, out = self.tool("gen-import.mjs", self.site, "--id", "hero-a", "--url", url, "--model", "m1",
                            "--prompt-file", prompt or self.prompt, timeout=20)
        with open(self.manifest) as f:
            self.assertEqual(f.read(), before, "manifest changed on a refusal")
        self.assertFalse(os.path.exists(os.path.join(self.site, "assets", "gen")), "something was written")
        return rc, out

    def test_AC_3_1_hosts_outside_the_allow_list_are_refused(self):
        for url in ("http://s3-alpha.figma.com/img/a.png",            # not https
                    "https://example.com/a.png",                       # not the generator's host
                    "https://figma.com.example.com/a.png",             # look-alike suffix
                    "https://s3-alpha.figma.com@example.com/a.png",    # userinfo hides the real host
                    "https://u:p@s3-alpha.figma.com/a.png",            # userinfo on an allowed host
                    "https://s3-alpha.figma.com:8443/a.png",           # non-default port
                    "https://127.0.0.1/a.png", "file:///etc/passwd", "not a url"):
            rc, out = self.gen(url)
            self.assertEqual(rc, 3, url + "\n" + out)
            self.assertIn("REFUSED", out, url)

    def test_AC_3_2_prompt_rules_refuse_before_download(self):
        bad = os.path.join(self.tmp.name, "bad.txt")
        write(bad, "A harbour scene in the style of a famous painter.\n")
        rc, out = self.gen("https://s3-alpha.figma.com/img/a.png", prompt=bad)
        self.assertEqual(rc, 3, out)
        self.assertIn("REFUSED", out)
        write(os.path.join(self.site, ".banned-terms"), "Northwind\n")
        write(bad, "A slate quarry for Northwind at dawn.\n")
        rc, out = self.gen("https://s3-alpha.figma.com/img/a.png", prompt=bad)
        self.assertEqual(rc, 3, out)
        self.assertIn("banned term", out)


class AssetCheckTest(Case):
    def setUp(self):
        super().setUp()
        write(os.path.join(self.site, "index.html"), "<!doctype html><html lang=en><title>t</title><h1>Quarry</h1>"
                                                     "<img src=assets/img/a.svg alt=''></html>\n")
        write(os.path.join(self.site, "assets", "img", "a.svg"), "<svg xmlns='http://www.w3.org/2000/svg'/>\n")
        write(os.path.join(self.site, "assets-src", "a.mjs"), "// generator\n")
        write(os.path.join(self.site, "assets", "gen", "hero.png"), "png")
        write(os.path.join(self.site, "assets", "fonts", "f", "F.woff2"), "font")
        write(os.path.join(self.site, "assets", "fonts", "f", "LICENCE.txt"), "OFL\n")
        self.entries = {
            "a": {"id": "a", "path": "assets/img/a.svg", "kind": "svg", "tier": 0,
                  "tool": {"name": "node", "script": "assets-src/a.mjs"}, "used_in": ["index.html"],
                  "licence": {"output": "original work, owned by project", "upstream": "none"}},
            "hero": {"id": "hero", "path": "assets/gen/hero.png", "kind": "image", "tier": 2,
                     "tool": {"name": "Figma generate_image", "import": "gen-import.mjs"}, "used_in": [],
                     "model": {"name": "m1", "licence": "Figma AI terms"},
                     "generation": {"prompt": "A slate quarry at dawn."},
                     "licence": {"output": "AI-generated (hosted)", "upstream": "Figma AI terms",
                                 "indemnity": "none (free plan)"}},
            "font": {"id": "font", "path": "assets/fonts/f/F.woff2", "kind": "font", "tier": "third-party",
                     "tool": {"name": "copy"}, "used_in": [],
                     "licence": {"output": "unmodified copy", "upstream": "OFL-1.1",
                                 "licence_file": "assets/fonts/f/LICENCE.txt"}},
        }

    def check(self, **changes):
        es = json.loads(json.dumps(self.entries))
        for k, v in changes.items():
            es[k] = v(es[k])
        write(self.manifest, json.dumps({"site": "t", "assets": list(es.values())}))
        rc, out = self.tool("asset-check.mjs", self.site)
        return rc, out

    def test_AC_3_3_valid_tiers_pass(self):
        rc, out = self.check()
        self.assertEqual(rc, 0, out)

    def test_AC_3_3_tier_rules(self):
        def tier(t):
            return lambda e: dict(e, tier=t)

        def drop(path):
            def f(e):
                *head, last = path
                d = e
                for k in head:
                    d = d[k]
                d.pop(last)
                return e
            return f
        cases = [
            ({"a": tier(1)}, "tier 1"),
            ({"a": tier(3)}, "tier"),
            ({"hero": drop(["licence", "indemnity"])}, "indemnity"),
            ({"hero": drop(["model", "name"])}, "model.name"),
            ({"hero": drop(["generation", "prompt"])}, "generation.prompt"),
            ({"a": lambda e: dict(e, tier="third-party", licence=dict(e["licence"], licence_file="assets/fonts/f/LICENCE.txt"))},
             "third-party"),
            ({"font": drop(["licence", "licence_file"])}, "licence_file"),
        ]
        for change, word in cases:
            rc, out = self.check(**change)
            self.assertEqual(rc, 3, "%s\n%s" % (change, out))
            self.assertIn(word, out, change)

    def test_AC_3_4_account_identifiers_are_refused(self):
        for key in ("figma_file", "fileKey", "figma_node", "sessionId"):
            rc, out = self.check(hero=lambda e, k=key: dict(e, tool=dict(e["tool"], **{k: "abc123"})))
            self.assertEqual(rc, 3, key + "\n" + out)
            self.assertIn("account identifier", out, key)


class LocalOnlyTest(Case):
    def test_AC_3_5_shoot_and_render_refuse_remote_targets(self):
        out_dir = os.path.join(self.tmp.name, "shots")
        for url in ("https://example.com/", "http://example.com/a.html"):
            rc, out = self.tool("shoot.mjs", url, out_dir, timeout=20)
            self.assertEqual(rc, 2, out)
            rc, out = self.tool("render.mjs", url, os.path.join(self.tmp.name, "x.png"), timeout=20)
            self.assertEqual(rc, 2, out)
        self.assertFalse(os.path.exists(out_dir))


@unittest.skipUnless(node_major() >= 22 and chromium(), "needs node 22+ and Chromium")
class GatesTest(Case):
    def test_AC_3_6_gates_shoot_every_page(self):
        page = "<!doctype html><html lang=en><head><title>%s</title></head><body><h1>%s</h1></body></html>\n"
        write(os.path.join(self.site, "index.html"), page % ("Home", "Home"))
        write(os.path.join(self.site, "about.html"), page % ("About", "About"))
        p = subprocess.run(["bash", os.path.join(TOOLS, "gates.sh"), self.site, "r1"], capture_output=True,
                           text=True, timeout=300)
        out = os.path.join(self.site, "shots", "r1")
        self.assertTrue(os.path.exists(os.path.join(out, "gates.txt")), p.stdout + p.stderr)
        with open(os.path.join(out, "gates.txt")) as f:
            gates = f.read()
        self.assertIn("exit=0 (index)", gates, gates)
        self.assertIn("exit=0 (about)", gates, gates)
        self.assertTrue(os.path.exists(os.path.join(out, "index", "1440-1.png")), gates)
        self.assertTrue(os.path.exists(os.path.join(out, "about", "390-1.png")), gates)
        self.assertIn("## asset-check", gates)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
