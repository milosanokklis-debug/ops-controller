"""ui-forge's Node tools (skills/ui-forge/tools): gen-import's allow-list, asset-check's tier rules, local-only
shoot and render, and the gates script. Skipped where node (or, for the gates, Chromium) is missing."""
import glob
import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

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


def procs_naming(text):
    """The pids of the processes whose command line holds text."""
    out = subprocess.run(["ps", "-A", "-ww", "-o", "pid=,command="], capture_output=True, text=True, check=True).stdout
    return [int(line.split()[0]) for line in out.splitlines() if text in line]


def wait_for(ok, secs=10):
    end = time.monotonic() + secs
    while not ok() and time.monotonic() < end:
        time.sleep(0.1)
    return ok()


def run_tree(argv, timeout, **kw):
    """Run a tool or gates.sh in its own session; on timeout kill that whole process group, then raise."""
    p = subprocess.Popen(argv, start_new_session=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **kw)
    try:
        out, err = p.communicate(timeout=timeout)
    except BaseException:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        raise
    return subprocess.CompletedProcess(argv, p.returncode, out, err)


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
        p = run_tree([NODE, os.path.join(TOOLS, name)] + list(args), timeout, cwd=self.tmp.name)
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


class GenFrameTest(Case):
    def frame(self, url, frame_dir):
        return self.tool("gen-import.mjs", self.site, "--id", "dir-a", "--url", url, "--model", "m1",
                         "--prompt-file", self.prompt, "--frame", frame_dir, timeout=20)

    def test_AC_4_1_frame_refuses_a_host_outside_the_allow_list(self):
        frames = os.path.join(self.tmp.name, "frames")
        os.makedirs(frames)
        rc, out = self.frame("https://example.com/a.png", frames)
        self.assertEqual(rc, 3, out)
        self.assertEqual(os.listdir(frames), [])

    def test_AC_4_2_frame_inside_the_site_is_refused_before_download(self):
        os.remove(self.manifest)
        for inside in (os.path.join(self.site, "assets", "x"), os.path.join(self.site, "frames")):
            rc, out = self.frame("https://s3-alpha.figma.com/img/a.png", inside)
            self.assertEqual(rc, 3, out)
            self.assertIn("outside", out)
            self.assertNotIn("download", out)
            self.assertFalse(os.path.exists(inside))
        self.assertFalse(os.path.exists(self.manifest))


    def test_AC_4_3_frame_needs_a_dir(self):
        for tail in ([], [""], ["--model"]):
            rc, out = self.tool("gen-import.mjs", self.site, "--id", "dir-a", "--url", "https://example.com/a.png",
                                "--model", "m1", "--prompt-file", self.prompt, "--frame", *tail, timeout=20)
            self.assertEqual(rc, 2, out)
            self.assertIn("--frame", out)


class GenCheckTest(Case):
    """The validators gen-import runs, called directly: no network needed for the content rules."""
    def call(self, fn, *args):
        js = ("const m = await import(%s); const a = JSON.parse(process.argv[1]);"
              "a.forEach((x, i) => { if (x && x.bytes) a[i] = Buffer.from(x.bytes); });"
              "console.log(JSON.stringify(m.%s(...a) ?? null));") % (
            json.dumps("file://" + os.path.join(TOOLS, "lib", "gen-check.mjs")), fn)
        p = run_tree([NODE, "--input-type=module", "-e", js, json.dumps(list(args))], 20)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_AC_3_1_url_rules(self):
        self.assertIsNone(self.call("checkUrl", "https://figma-alpha-api.s3.us-west-2.amazonaws.com/images/a.png"))
        for url in ("http://s3-alpha.figma.com/a.png", "https://example.com/a.png",
                    "https://s3-alpha.figma.com@example.com/a.png", "https://u:p@s3-alpha.figma.com/a.png",
                    "https://s3-alpha.figma.com:8443/a.png", "nope"):
            self.assertIsInstance(self.call("checkUrl", url), str, url)

    def test_AC_3_1_image_rules(self):
        png = {"bytes": [0x89, 0x50, 0x4e, 0x47, 1, 2]}
        self.assertIsNone(self.call("checkImage", "image/png", png, 100))
        self.assertIn("content-type", self.call("checkImage", "text/html", png, 100))
        self.assertIn("not a image/jpeg", self.call("checkImage", "image/jpeg", png, 100))
        self.assertIn("over", self.call("checkImage", "image/png", png, 3))

    def test_AC_3_2_prompt_rules(self):
        self.assertIsNone(self.call("checkPrompt", "A kiln lit by soft window light, no text.", []))
        self.assertIn("style source", self.call("checkPrompt", "Painted by Jane Morrow at dusk.", []))
        self.assertIn("style source", self.call("checkPrompt", "In the style of an old poster.", []))
        self.assertIn("banned term", self.call("checkPrompt", "A Northwind barge.", ["northwind"]))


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
        for key in ("figma_file", "fileKey", "figma_node", "sessionId", "figma_file_key", "figmaNodeId"):
            rc, out = self.check(hero=lambda e, k=key: dict(e, tool=dict(e["tool"], **{k: "abc123"})))
            self.assertEqual(rc, 3, key + "\n" + out)
            self.assertIn("account identifier", out, key)
        rc, out = self.check(hero=lambda e: dict(e, note="https://www.figma.com/design/kL9xQn2VwM8pYrTb/x?node-id=1-2"))
        self.assertEqual(rc, 3, out)
        self.assertIn("account identifier", out)

    def test_AC_3_3_licence_named_files_are_not_exempt(self):
        write(os.path.join(self.site, "assets", "img", "hero-license.png"), "png")
        rc, out = self.check()
        self.assertEqual(rc, 3, out)
        self.assertIn("unlogged asset: assets/img/hero-license.png", out)

    def test_AC_3_3_string_and_inherited_tiers_are_refused(self):
        for t in ("2", "0", "__proto__", "toString"):
            rc, out = self.check(a=lambda e, t=t: dict(e, tier=t))
            self.assertEqual(rc, 3, "%s\n%s" % (t, out))
            self.assertIn("unknown tier", out, t)

    def test_AC_3_3_corrupt_manifest_is_kept(self):
        write(self.manifest, "{bad")
        rc, out = self.tool("asset-check.mjs", self.site, "--write-hashes")
        self.assertEqual(rc, 3, out)
        with open(self.manifest) as f:
            self.assertEqual(f.read(), "{bad")


class LocalOnlyTest(Case):
    def test_AC_3_5_shoot_and_render_refuse_remote_targets(self):
        out_dir = os.path.join(self.tmp.name, "shots")
        for url in ("https://example.com/", "http://example.com/a.html", "http://localhost@example.com/"):
            rc, out = self.tool("shoot.mjs", url, out_dir, timeout=20)
            self.assertEqual(rc, 2, out)
            rc, out = self.tool("render.mjs", url, os.path.join(self.tmp.name, "x.png"), timeout=20)
            self.assertEqual(rc, 2, out)
        self.assertFalse(os.path.exists(out_dir))

    def test_AC_3_5_chrome_starts_without_the_os_keyring(self):
        """A locked desktop keyring makes headless Chrome hang on external requests."""
        fake = os.path.join(self.tmp.name, "chrome")
        seen = os.path.join(self.tmp.name, "args")
        write(fake, "#!/bin/sh\nprintf '%%s\\n' \"$@\" > '%s'\n" % seen)
        os.chmod(fake, 0o755)
        write(os.path.join(self.site, "index.html"), "<!doctype html><title>t</title>\n")
        with mock.patch.dict(os.environ, CHROME_BIN=fake):
            rc, out = self.tool("shoot.mjs", os.path.join(self.site, "index.html"), os.path.join(self.tmp.name, "shots"))
        self.assertEqual(rc, 1, out)
        with open(seen) as f:
            args = f.read().split()
        self.assertIn("--password-store=basic", args)
        self.assertIn("--use-mock-keychain", args)


class GatesParallelTest(Case):
    def test_AC_3_6_pages_are_shot_in_parallel(self):
        """A fake node logs when each shoot starts and ends: the pages' shoots overlap."""
        bindir = os.path.join(self.tmp.name, "bin")
        log = os.path.join(self.tmp.name, "calls.log")
        write(os.path.join(bindir, "node"), "#!/usr/bin/env python3\nimport sys, time\n"
              "t = time.time(); time.sleep(1 if sys.argv[1].endswith('shoot.mjs') else 0)\n"
              "open(%r, 'a').write('%%s %%f %%f\\n' %% (' '.join(sys.argv[1:3]), t, time.time()))\n" % log)
        os.chmod(os.path.join(bindir, "node"), 0o755)
        for n in ("index", "a", "b"):
            write(os.path.join(self.site, n + ".html"), "<h1>%s</h1>" % n)
        env = dict(os.environ, PATH=bindir + os.pathsep + os.environ["PATH"], UI_FORGE_JOBS="3")
        run_tree(["bash", os.path.join(TOOLS, "gates.sh"), self.site, "r1"], 60, env=env)
        with open(log) as f:
            rows = [l.split() for l in f if "shoot.mjs" in l and "/wide/" not in l and "/reduced" not in l]
        firsts = {}
        for r in rows:
            page = os.path.basename(r[1].split("?")[0])
            firsts.setdefault(page, (float(r[2]), float(r[3])))
        self.assertEqual(sorted(firsts), ["a.html", "b.html", "index.html"], rows)
        starts = [v[0] for v in firsts.values()]
        ends = [v[1] for v in firsts.values()]
        self.assertLess(max(starts), min(ends), "the first shoots of the three pages did not overlap")


class GatesSimilarTest(Case):
    def run_gates(self, *extra):
        """Fake node: exit 3 for similar.mjs, 0 otherwise; returns (proc, gates.txt, calls log)."""
        bindir = os.path.join(self.tmp.name, "bin")
        log = os.path.join(self.tmp.name, "calls.log")
        write(os.path.join(bindir, "node"), "#!/usr/bin/env bash\necho \"$1\" >> %s\n"
              "case \"$1\" in *similar.mjs) exit 3;; esac\n" % log)
        os.chmod(os.path.join(bindir, "node"), 0o755)
        write(os.path.join(self.site, "index.html"), "<h1>x</h1>")
        env = dict(os.environ, PATH=bindir + os.pathsep + os.environ["PATH"])
        p = run_tree(["bash", os.path.join(TOOLS, "gates.sh"), self.site, "r1", *extra], 60, env=env)
        with open(os.path.join(self.site, "shots", "r1", "gates.txt")) as f:
            gates = f.read()
        calls = open(log).read() if os.path.exists(log) else ""
        return p, gates, calls

    def test_similar_exit_3_fails_the_gate(self):
        refs = os.path.join(self.tmp.name, "refs")
        os.makedirs(refs)
        p, gates, _ = self.run_gates("", refs)
        self.assertIn("## similar", gates)
        self.assertIn("exit=3", gates.split("## similar")[1])
        self.assertNotEqual(p.returncode, 0)

    def test_no_refs_dir_skips_similar(self):
        p, gates, calls = self.run_gates()
        self.assertIn("skipped (no reference)", gates)
        self.assertNotIn("similar.mjs", calls)
        self.assertEqual(p.returncode, 0, p.stdout)


@unittest.skipUnless(node_major() >= 22 and chromium(), "needs node 22+ and Chromium")
class LaunchCleanupTest(Case):
    def test_launch_profile_removed_on_sigterm(self):
        script = os.path.join(self.tmp.name, "hold.mjs")
        write(script, "import { launch } from %s;\nawait launch();\nconst { readdirSync } = await import('node:fs');\n"
                      "console.log(readdirSync(process.env.TMPDIR).filter(n => n.startsWith('uiforge-'))[0]);\n"
                      "setInterval(() => {}, 1000);\n" % json.dumps("file://" + os.path.join(TOOLS, "lib", "cdp.mjs")))
        tmp = self.tmp.name
        p = subprocess.Popen([NODE, script], env=dict(os.environ, TMPDIR=tmp), stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        profile = os.path.join(tmp, p.stdout.readline().strip())
        self.assertTrue(os.path.isdir(profile), profile)
        p.terminate()
        p.wait(timeout=10)
        self.assertFalse(os.path.exists(profile), os.listdir(tmp))

    def start_shoot(self, wait):
        """shoot.mjs on a local page with its profile under self.tmp; returns (process, the profile path prefix)."""
        page = os.path.join(self.site, "index.html")
        write(page, "<!doctype html><title>t</title><h1>x</h1>\n")
        prefix = os.path.join(self.tmp.name, "uiforge-")
        self.addCleanup(lambda: [os.kill(pid, signal.SIGKILL) for pid in procs_naming(prefix)])
        p = subprocess.Popen([NODE, os.path.join(TOOLS, "shoot.mjs"), page, os.path.join(self.tmp.name, "shots"),
                              "--widths", "390", "--wait", str(wait)], env=dict(os.environ, TMPDIR=self.tmp.name),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p, prefix

    def assert_nothing_left(self, prefix):
        wait_for(lambda: not procs_naming(prefix) and not glob.glob(prefix + "*"))
        self.assertEqual((procs_naming(prefix), glob.glob(prefix + "*")), ([], []))

    def kill_mid_shoot(self, sig):
        p, prefix = self.start_shoot(60000)
        self.assertTrue(wait_for(lambda: glob.glob(prefix + "*/DevToolsActivePort"), 30), "Chrome did not start")
        p.send_signal(sig)
        p.wait(timeout=10)
        self.assert_nothing_left(prefix)

    def test_AC_2_1_nothing_left_after_sigkill(self):
        self.kill_mid_shoot(signal.SIGKILL)

    def test_AC_2_2_nothing_left_after_sighup(self):
        self.kill_mid_shoot(signal.SIGHUP)

    def test_AC_3_1_a_timed_out_gates_run_leaves_nothing_running(self):
        write(os.path.join(self.site, "index.html"), "<!doctype html><title>t</title><script>for (;;) {}</script>\n")
        self.addCleanup(lambda: [os.kill(pid, signal.SIGKILL) for pid in procs_naming(self.tmp.name)])
        chrome_up = threading.Event()
        watcher = threading.Thread(target=lambda: wait_for(
            lambda: glob.glob(os.path.join(self.tmp.name, "uiforge-*", "DevToolsActivePort")), 30) and chrome_up.set())
        watcher.start()
        with self.assertRaises(subprocess.TimeoutExpired):
            run_tree(["bash", os.path.join(TOOLS, "gates.sh"), self.site, "r1"], 30,
                     env=dict(os.environ, TMPDIR=self.tmp.name))
        watcher.join()
        self.assertTrue(chrome_up.is_set(), "no shoot was running at the timeout")
        wait_for(lambda: not procs_naming(self.tmp.name))
        self.assertEqual(procs_naming(self.tmp.name), [])

    def test_AC_2_3_no_helper_left_after_a_normal_run(self):
        p, prefix = self.start_shoot(100)
        self.assertEqual(p.wait(timeout=60), 0)
        self.assert_nothing_left(prefix)


@unittest.skipUnless(node_major() >= 22 and chromium(), "needs node 22+ and Chromium")
class GatesTest(Case):
    def test_AC_3_5_external_requests_are_blocked_and_reported(self):
        write(os.path.join(self.site, "index.html"), "<!doctype html><html lang=en><title>t</title><h1>x</h1>"
                                                     "<img alt='' src='https://example.com/pixel.png'></html>\n")
        out = os.path.join(self.tmp.name, "shots")
        rc, text = self.tool("shoot.mjs", os.path.join(self.site, "index.html"), out, "--widths", "390",
                             "--wait", "300", timeout=120)
        self.assertEqual(rc, 3, text)
        with open(os.path.join(out, "report.json")) as f:
            rep = json.load(f)
        self.assertEqual(rep["externalRequests"], ["https://example.com/pixel.png"])
        self.assertEqual(rep.get("blockedRequests"), ["https://example.com/pixel.png"])

    def test_AC_3_6_gates_shoot_every_page(self):
        page = "<!doctype html><html lang=en><head><title>%s</title></head><body><h1>%s</h1></body></html>\n"
        write(os.path.join(self.site, "index.html"), page % ("Home", "Home"))
        write(os.path.join(self.site, "about.html"), page % ("About", "About"))
        p = run_tree(["bash", os.path.join(TOOLS, "gates.sh"), self.site, "r1"], 300)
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
