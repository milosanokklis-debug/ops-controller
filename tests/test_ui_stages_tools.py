"""The ui-stages Node tools (skills/ui-stages/tools): local-only shoot and render, and no browser left behind.
Skipped where node (or, for the browser runs, Chromium) is missing."""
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
TOOLS = os.path.join(ROOT, "skills", "ui-stages", "tools")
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
    """Run a tool in its own session; on timeout kill that whole process group, then raise."""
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
        os.makedirs(self.site)

    def tearDown(self):
        self.tmp.cleanup()

    def tool(self, name, *args, timeout=60):
        p = run_tree([NODE, os.path.join(TOOLS, name)] + list(args), timeout, cwd=self.tmp.name)
        return p.returncode, p.stdout + p.stderr


class LocalOnlyTest(Case):
    def test_AC_3_5_shoot_and_render_refuse_remote_targets(self):
        out_dir = os.path.join(self.tmp.name, "shots")
        for url in ("https://example.com/", "http://example.com/a.html", "http://localhost@example.com/"):
            rc, out = self.tool("shoot.mjs", url, out_dir, timeout=20)
            self.assertEqual(rc, 2, out)
            rc, out = self.tool("render.mjs", url, os.path.join(self.tmp.name, "x.png"), timeout=20)
            self.assertEqual(rc, 2, out)
        self.assertFalse(os.path.exists(out_dir))

    def test_fc49e3f2_timeout_must_be_a_positive_number(self):
        page = os.path.join(self.site, "index.html")
        write(page, "<!doctype html><title>t</title>\n")
        for name, out in (("shoot.mjs", "shots"), ("render.mjs", "x.png")):
            for value in (["abc"], ["0"], []):
                with self.subTest(name=name, value=value), mock.patch.dict(os.environ, CHROME_BIN="/bin/false"):
                    rc, text = self.tool(name, page, os.path.join(self.tmp.name, out), "--timeout", *value, timeout=30)
                    self.assertEqual(rc, 2, text)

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

    def test_AC_3_1_a_timed_out_shoot_leaves_nothing_running(self):
        page = os.path.join(self.site, "index.html")
        write(page, "<!doctype html><title>t</title><script>for (;;) {}</script>\n")
        self.addCleanup(lambda: [os.kill(pid, signal.SIGKILL) for pid in procs_naming(self.tmp.name)])
        chrome_up = threading.Event()
        watcher = threading.Thread(target=lambda: wait_for(
            lambda: glob.glob(os.path.join(self.tmp.name, "uiforge-*", "DevToolsActivePort")), 30) and chrome_up.set())
        watcher.start()
        with self.assertRaises(subprocess.TimeoutExpired):
            run_tree([NODE, os.path.join(TOOLS, "shoot.mjs"), page, os.path.join(self.tmp.name, "shots")], 30,
                     env=dict(os.environ, TMPDIR=self.tmp.name))
        watcher.join()
        self.assertTrue(chrome_up.is_set(), "no shoot was running at the timeout")
        wait_for(lambda: not procs_naming(self.tmp.name))
        self.assertEqual(procs_naming(self.tmp.name), [])

    def test_AC_2_3_no_helper_left_after_a_normal_run(self):
        p, prefix = self.start_shoot(100)
        self.assertEqual(p.wait(timeout=60), 0)
        self.assert_nothing_left(prefix)

    def test_fc49e3f2_a_cdp_call_without_a_reply_fails(self):
        script = os.path.join(self.tmp.name, "stuck.mjs")
        write(script, "import { launch, CallTimeout } from %s;\nconst c = await launch({ callMs: 2000 });\n"
                      "try { await c.evaluate('for(;;){}'); console.log('replied'); }\n"
                      "catch (e) { console.log(e instanceof CallTimeout, e.message); }\nawait c.close();\n"
                      % json.dumps("file://" + os.path.join(TOOLS, "lib", "cdp.mjs")))
        prefix = os.path.join(self.tmp.name, "uiforge-")
        self.addCleanup(lambda: [os.kill(pid, signal.SIGKILL) for pid in procs_naming(prefix)])
        started = time.monotonic()
        p = run_tree([NODE, script], 30, env=dict(os.environ, TMPDIR=self.tmp.name))
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(p.stdout.strip(), "true no reply to Runtime.evaluate within 2 s", p.stderr)
        self.assert_nothing_left(prefix)

    def test_fc49e3f2_a_hung_page_ends_at_the_time_limit(self):
        page = os.path.join(self.site, "index.html")
        write(page, "<!doctype html><title>t</title><h1>x</h1>"
                    "<script>onload = () => setTimeout(() => { for (;;) {} }, 300)</script>\n")
        shots, prefix = os.path.join(self.tmp.name, "shots"), os.path.join(self.tmp.name, "uiforge-")
        self.addCleanup(lambda: [os.kill(pid, signal.SIGKILL) for pid in procs_naming(prefix)])
        for name, out in (("shoot.mjs", shots), ("render.mjs", os.path.join(self.tmp.name, "x.png"))):
            with self.subTest(name):
                p = run_tree([NODE, os.path.join(TOOLS, name), page, out, "--timeout", "8"], 30,
                             env=dict(os.environ, TMPDIR=self.tmp.name))
                self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
                self.assertIn("over the time limit of 8 s", p.stdout + p.stderr)
                self.assert_nothing_left(prefix)
        with open(os.path.join(shots, "report.json")) as f:
            self.assertEqual(json.load(f)["fatal"], "over the time limit of 8 s")

    def test_fc49e3f2_a_good_render_ends_promptly(self):
        scene, out = os.path.join(self.site, "scene.html"), os.path.join(self.tmp.name, "x.png")
        write(scene, "<!doctype html><title>t</title><h1>x</h1>\n")
        rc, text = self.tool("render.mjs", scene, out, timeout=30)
        self.assertEqual(rc, 0, text)
        self.assertTrue(os.path.getsize(out))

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


class ShootPathTest(unittest.TestCase):
    def test_ui_qa_names_the_installed_shoot_tool(self):
        with open(os.path.join(ROOT, "agents", "ui-qa.md")) as f:
            text = f.read()
        self.assertIn("node ~/.claude/skills/ui-stages/tools/shoot.mjs", text)
        self.assertNotIn("skills/ui-forge", text)
