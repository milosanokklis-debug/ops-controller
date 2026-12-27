"""`opsctl web`: pages are read with agent-browser on Lightpanda, Chrome is for screenshots and the fallback. A fake
agent-browser on PATH logs each call and fails where $FAKE_FAIL (a JSON object "<engine> <command>": how) says."""
import io
import json
import os
import signal
import subprocess
import sys
import time
import unittest
from unittest import mock

from tests.fakes import tmpdir

try:
    from opsctl import web
except ImportError:
    web = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "https://docs.test/page"
FAKE = '''#!%s
import json, os, sys, time
a = sys.argv[1:]
env = {k: v for k, v in os.environ.items() if k.startswith(("AGENT_BROWSER", "LIGHTPANDA"))}
opts, cmd = {}, []
while a:
    x = a.pop(0)
    if x.startswith("--"):
        opts[x] = a.pop(0)
    else:
        cmd.append(x)
config = open(opts["--config"]).read() if "--config" in opts else None
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps({"opts": opts, "cmd": cmd, "env": env, "config": config}) + "\\n")
how = json.loads(os.environ.get("FAKE_FAIL", "{}")).get("%%s %%s" %% (opts.get("--engine"), cmd[0]))
if how == "hang":
    time.sleep(60)
if how == "empty":
    print("  ")
elif how:
    sys.exit("boom: " + how)
elif cmd[0] == "get":
    print("page text by " + opts["--engine"])
elif cmd[0] == "screenshot":
    open(cmd[1], "w").write("png")
''' % sys.executable


class WebTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(web, "opsctl.web is missing")
        tmp = tmpdir()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.bin, self.log = os.path.join(self.root, "bin"), os.path.join(self.root, "log")
        self.state = os.path.join(self.root, "state")
        os.mkdir(self.bin)
        fake = os.path.join(self.bin, "agent-browser")
        with open(fake, "w") as f:
            f.write(FAKE)
        os.chmod(fake, 0o755)

    def env(self, fail=None, **kw):
        return dict({"PATH": self.bin + ":/usr/bin:/bin", "HOME": self.root, "FAKE_LOG": self.log, "TMPDIR": self.root,
                     "OPSCTL_STATE_DIR": self.state, "OPSCTL_JOB_ID": "713c8d5e-7ba1", "FAKE_FAIL": json.dumps(fail or {})}, **kw)

    def run_(self, *argv, fail=None, **kw):
        out, err = io.StringIO(), io.StringIO()
        rc = web.main(list(argv), env=self.env(fail, **kw), out=out, err=err)
        return rc, out.getvalue(), err.getvalue()

    def calls(self):
        try:
            with open(self.log) as f:
                return [json.loads(line) for line in f]
        except FileNotFoundError:
            return []

    def steps(self):
        return ["%s %s" % (c["opts"].get("--engine"), c["cmd"][0]) for c in self.calls() if c["cmd"][0] != "close"]

    def failures(self):
        try:
            with open(os.path.join(self.state, "lightpanda-failures")) as f:
                return f.read().split()
        except FileNotFoundError:
            return []

    def assert_closed(self):
        """Every session that was opened was closed after its last command."""
        last = {c["opts"]["--session"]: c["cmd"][0] for c in self.calls()}
        self.assertTrue(last)
        self.assertEqual(set(last.values()), {"close"})

    def test_read_uses_lightpanda_and_prints_the_page_text(self):
        rc, out, err = self.run_("read", URL)
        self.assertEqual((rc, out, err), (0, "page text by lightpanda\n", ""))
        self.assertEqual(self.steps(), ["lightpanda open", "lightpanda get"])
        self.assertEqual(self.calls()[0]["cmd"], ["open", URL])
        self.assertEqual(self.failures(), [])
        self.assert_closed()

    def test_a_failing_or_empty_lightpanda_read_is_retried_on_chrome_and_the_host_noted_once(self):
        for fail in ({"lightpanda open": "x"}, {"lightpanda get": "x"}, {"lightpanda get": "empty"}):
            rc, out, err = self.run_("read", URL, fail=fail)
            self.assertEqual((rc, out), (0, "page text by chrome\n"), fail)
            self.assertIn("Chrome", err)
            self.assert_closed()
        self.assertEqual(self.failures(), ["docs.test"])

    def test_a_failure_list_that_cannot_be_written_does_not_stop_the_fallback(self):
        os.makedirs(os.path.join(self.state, "lightpanda-failures"))
        rc, out, err = self.run_("read", URL, fail={"lightpanda open": "x"})
        self.assertEqual((rc, out), (0, "page text by chrome\n"))
        self.assertIn("lightpanda-failures", err)

    def test_a_timeout_falls_back_and_closes_the_session(self):
        with mock.patch.object(web, "TIMEOUT", {"lightpanda": 1, "chrome": 20}):
            rc, out, err = self.run_("read", URL, fail={"lightpanda open": "hang"})
        self.assertEqual((rc, out), (0, "page text by chrome\n"))
        self.assertIn("timed out", err)
        self.assertEqual(self.failures(), ["docs.test"])
        self.assert_closed()

    def test_both_engines_failing_exits_1_with_the_reason(self):
        rc, out, err = self.run_("read", URL, fail={"lightpanda open": "one", "chrome open": "two"})
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("two", err)
        self.assert_closed()

    def test_chrome_flag_never_starts_lightpanda(self):
        rc, out, err = self.run_("read", URL, "--chrome")
        self.assertEqual((rc, out, err), (0, "page text by chrome\n", ""))
        self.assertEqual(self.steps(), ["chrome open", "chrome get"])
        self.assertEqual(self.failures(), [])

    def test_shot_always_uses_chrome(self):
        png = os.path.join(self.root, "a.png")
        rc, out, err = self.run_("shot", URL, png)
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.steps(), ["chrome open", "chrome screenshot"])
        self.assertTrue(os.path.exists(png))
        self.assert_closed()
        self.assertEqual(self.run_("shot", URL, png, fail={"chrome screenshot": "x"})[0], 1)
        self.assert_closed()

    def test_only_web_urls_and_png_files(self):
        for url in ("file:///etc/passwd", "chrome://version", "javascript:1", "docs.test", "--help-me"):
            self.assertEqual(self.run_("read", url)[0], 2, url)
            self.assertEqual(self.run_("shot", url, "a.png")[0], 2, url)
        self.assertEqual(self.run_("shot", URL, "a.txt")[0], 2)
        self.assertEqual(self.calls(), [])

    def test_without_agent_browser_it_says_to_use_webfetch(self):
        os.remove(os.path.join(self.bin, "agent-browser"))
        rc, out, err = self.run_("read", URL)
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("WebFetch", err)
        self.assertEqual(self.failures(), [])

    def test_no_outside_settings_reach_the_browser(self):
        self.run_("read", URL, AGENT_BROWSER_PROFILE="Default", AGENT_BROWSER_ENGINE="chrome")
        for c in self.calls():
            self.assertEqual(c["env"], {"LIGHTPANDA_DISABLE_TELEMETRY": "true"})
            self.assertEqual(c["config"], "{}")

    def test_a_terminated_call_closes_its_session(self):
        p = subprocess.Popen([os.path.join(ROOT, "bin", "opsctl"), "web", "read", URL], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, env=self.env({"lightpanda open": "hang"}))
        deadline = time.time() + 30
        while not self.calls() and time.time() < deadline:
            time.sleep(0.05)
        p.send_signal(signal.SIGTERM)
        self.assertNotEqual(p.wait(timeout=30), 0)
        self.assert_closed()


if __name__ == "__main__":
    unittest.main()
