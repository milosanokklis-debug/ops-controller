"""Per-lane browser, step 3: one session at a time in a Chrome of its own, over a pipe, on allowed hosts only."""
import http.server
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import types
import unittest
from unittest import mock

from opsctl import browser, proof, state
from tests.fakes import tmpdir

try:
    from opsctl import browser_session as bs
    bs.Chrome
    from tests.browser_fakes import FakePeer, chrome
except AttributeError:  # red: step 2's stub
    bs = None


class Case(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(bs, "opsctl.browser_session has no session yet")


class HostTest(Case):
    def test_allowed_hosts(self):
        ok = ("https://github.com/", "https://github.com/me/app?x=1", "https://GitHub.com:443/")
        bad = ("https://github.com.evil.test/", "https://evil.test/github.com", "https://user@github.com/",
               "https://github.com@evil.test/", "http://github.com/", "https://api.github.com/", "https://1.2.3.4/",
               "https://github.com:8443/", "file:///etc/passwd", "ftp://github.com/", "chrome://settings/", "https://",
               "https://github.com\\@evil.test/", "https://gith\nub.com/", "https://github.com:x/", "",
               "https://github.githubassets.com/x.js")
        for u in ok:
            self.assertTrue(bs.allowed(u, ["github.com"], document=True), u)
        for u in bad:
            self.assertFalse(bs.allowed(u, ["github.com"], document=True), u)

    def test_asset_hosts_serve_subrequests_only_with_their_site(self):
        u = "https://github.githubassets.com/x.js"
        self.assertTrue(bs.allowed(u, ["github.com"], document=False))
        self.assertFalse(bs.allowed(u, ["example.com"], document=False))


class FakeChromeTest(Case):
    def setUp(self):
        super().setUp()
        self.peer = FakePeer()
        self.c = chrome(self.peer)

    def test_the_gate_is_up_before_any_page_exists(self):
        methods = [m["method"] for m in self.peer.sent]
        self.assertLess(methods.index("Fetch.enable"), methods.index("Target.createTarget"))
        self.assertLess(methods.index("Target.setAutoAttach"), methods.index("Target.createTarget"))
        self.assertEqual(self.peer.calls("Target.createTarget"), [{"url": "about:blank"}])
        self.assertEqual(self.peer.calls("Browser.setDownloadBehavior"), [{"behavior": "deny"}])

    def test_every_kind_of_request_to_another_host_is_blocked_and_logged(self):
        cases = ((kind, "https://%s/x?secret=1" % host) for kind in ("Document", "Image", "XHR", "Script", "Other", "Ping")
                 for host in ("evil.test", "github.com.evil.test", "github.com@evil.test"))
        for i, (kind, url) in enumerate(cases):
            self.c.blocked.clear()
            self.peer.request(url, kind=kind, rid="R%d" % i)
            self.c.pump(0)
            self.assertEqual(self.peer.outcome("R%d" % i), "failed", (kind, url))
            self.assertEqual(len(self.c.blocked), 1)
            self.assertIn("evil.test", self.c.blocked[0])
            self.assertNotIn("secret", self.c.blocked[0])

    def test_a_redirect_is_judged_by_its_new_url(self):
        self.peer.request("https://github.com/go", rid="A")
        self.peer.request("https://evil.test/landing", rid="B")
        self.c.pump(0)
        self.assertEqual((self.peer.outcome("A"), self.peer.outcome("B")), ("continued", "failed"))

    def test_a_popup_is_closed_and_a_worker_never_runs(self):
        self.peer.attached("P", "page", "https://github.com/x", session="S2")
        for kind in ("worker", "shared_worker", "service_worker"):
            self.peer.attached(kind, kind, "https://github.com/w.js", session=kind)
        self.peer.attached("F", "iframe", "", session="S3")
        self.peer.attached("X", "service_worker", "chrome-extension://abc/sw.js", session="S4")
        self.c.pump(0)
        self.assertEqual(self.peer.calls("Target.closeTarget"), [{"targetId": "P"}])
        self.assertIn("popup", self.c.blocked[0])
        resumed = [m.get("sessionId") for m in self.peer.sent if m["method"] == "Runtime.runIfWaitingForDebugger"]
        self.assertEqual(resumed, ["S1", "S3", "S4"])

    def test_a_websocket_to_another_host_is_logged(self):
        self.peer.event("Network.webSocketCreated", url="wss://evil.test/x", requestId="W")
        self.c.pump(0)
        self.assertIn("evil.test", self.c.blocked[0])

    def test_goto_refuses_other_hosts_before_chrome_hears_of_it(self):
        before = len(self.peer.sent)
        for u in ("https://evil.test/", "https://github.com.evil.test/", "https://user@github.com/", "file:///x"):
            with self.assertRaises(proof.Refused):
                self.c.goto(u)
        self.assertEqual(len(self.peer.sent), before)

    def test_a_dialog_is_dismissed(self):
        self.peer.event("Page.javascriptDialogOpening", type="confirm", message="Really?")
        self.c.pump(0)
        self.assertEqual(self.peer.calls("Page.handleJavaScriptDialog"), [{"accept": False}])

    def test_a_write_without_a_gate_is_held(self):
        self.peer.request("https://github.com/settings/tokens", method="POST")
        self.c.pump(0)
        self.assertEqual(self.peer.outcome(), "failed")

    def test_another_profile_of_the_data_dir_is_refused(self):
        peer = FakePeer({"document.querySelector('#profile_path')": "/data/Profile 1"})
        with self.assertRaises(bs.Failed):
            chrome(peer)


class LockTest(Case):
    def setUp(self):
        super().setUp()
        t = tmpdir()
        self.addCleanup(t.cleanup)
        self.dir = os.path.realpath(t.name)

    def test_one_session_per_data_dir(self):
        fd = bs.lock(self.dir)
        with self.assertRaises(browser.Unusable) as e:
            bs.lock(self.dir)
        self.assertEqual(e.exception.state, "in-use")
        os.close(fd)
        os.close(bs.lock(self.dir))

    def test_a_profile_open_in_a_live_chrome_is_refused_and_that_chrome_still_runs(self):
        p = subprocess.Popen(["sleep", "60"])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        link = os.path.join(self.dir, "SingletonLock")
        os.symlink("%s-%d" % (socket.gethostname(), p.pid), link)
        with self.assertRaises(browser.Unusable) as e:
            bs.lock(self.dir)
        self.assertEqual(e.exception.state, "in-use")
        self.assertIsNone(p.poll())
        os.remove(link)
        os.symlink("other-host-1", link)
        with self.assertRaises(browser.Unusable):
            bs.lock(self.dir)
        p.kill()
        p.wait()
        os.remove(link)
        os.symlink("%s-%d" % (socket.gethostname(), p.pid), link)
        os.close(bs.lock(self.dir))

    def test_the_lock_leaves_nothing_in_the_owners_dir(self):
        os.close(bs.lock(self.dir))
        self.assertEqual(os.listdir(self.dir), [])


class CommandTest(Case):
    def test_commands_need_an_open_session_and_open_needs_a_profile(self):
        with tmpdir() as t:
            env = {"HOME": t, "PATH": os.environ["PATH"], "XDG_RUNTIME_DIR": t, "OPSCTL_STATE_DIR": os.path.join(t, "s"),
                   "OPSCTL_JOB_ID": "j1", "OPSCTL_ROLE": "devops"}
            state.save(env["OPSCTL_STATE_DIR"], {"listener": {"aux": {"j1:devops": {}}}})
            out = io.StringIO()
            with self.assertRaises(proof.Refused) as e:
                bs.command(types.SimpleNamespace(op="snapshot"), env, out)
            self.assertIn("no open session", str(e.exception))
            self.assertEqual(bs.command(types.SimpleNamespace(op="open"), env, out), 2)
            self.assertIn("no browser", out.getvalue())
            self.assertIn("HELPMEE", out.getvalue())


class Site(http.server.BaseHTTPRequestHandler):
    seen = []
    body = ""

    def serve(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        host = self.headers["Host"].split(":")[0]
        Site.seen.append((self.command, host, self.path))
        if self.path == "/redir":
            self.send_response(302)
            self.send_header("Location", "http://bad.localhost:%d/landed" % self.server.server_port)
            self.end_headers()
            return
        js = self.path.endswith(".js")
        b = (b"fetch('/fromworker',{method:'POST',body:'x'});fetch('/fromworkerget')" if js else
             Site.body.encode() if self.path == "/" else b"<p>plain page</p>")
        self.send_response(200)
        self.send_header("Content-Type", "text/javascript" if js else "text/html")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    do_GET = do_POST = serve

    def log_message(self, *a):
        pass


PAGE = """<title>Hello</title><h1>hi there</h1><img src="http://bad.localhost:{p}/img"><img src="http://127.0.0.1:{p}/ip">
<iframe src="http://bad.localhost:{p}/frame"></iframe><a id=a target=_blank href="http://bad.localhost:{p}/popup">pop</a>
<button onclick="window.open('/popup2')">open</button>
<script>
fetch('/post',{{method:'POST',body:'1'}}).catch(e=>0);navigator.sendBeacon('/beacon','x');
fetch('/keep',{{method:'POST',keepalive:true}}).catch(e=>0);fetch('/redir').catch(e=>0);
new Worker('/w.js');try{{new SharedWorker('/w.js')}}catch(e){{}};navigator.serviceWorker.register('/sw.js').catch(e=>0);
</script><script>new WebSocket('ws://bad.localhost:{p}/ws')</script><script>new WebSocket('ws://ok.localhost:{p}/wsok')</script>"""


@unittest.skipUnless(shutil.which("google-chrome"), "no google-chrome here")
class RealChromeTest(Case):
    """The real Chrome with a temp data dir and local servers only; no session bus, so no keyring is asked."""

    def setUp(self):
        super().setUp()
        t = tmpdir()
        self.addCleanup(t.cleanup)
        self.dir = os.path.realpath(t.name)
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.port = self.srv.server_port
        Site.seen, Site.body = [], PAGE.format(p=self.port)
        self.env = {"HOME": self.dir, "PATH": os.environ["PATH"]}

    def session(self, name="Default"):
        config = {"user_data_dir": self.dir, "profile": name, "sites": ["ok.localhost"], "desktop": {}}
        os.makedirs(os.path.join(self.dir, name), exist_ok=True)
        s = bs.Session(self.env, config)
        self.addCleanup(s.close)
        return s

    def test_only_allowed_hosts_and_only_reads_reach_a_server(self):
        s = self.session()
        s.chrome.goto("http://ok.localhost:%d/" % self.port)
        shot = s.chrome.snapshot()
        self.assertIn("hi there", shot["text"])
        for want in ("pop", "open"):
            s.chrome.click(next(e["ref"] for e in s.chrome.snapshot()["controls"] if e["label"] == want))
        with self.assertRaises(bs.Failed):
            s.chrome.goto("http://ok.localhost:%d/redir" % self.port)
        s.close()
        self.assertIn(("GET", "ok.localhost", "/"), Site.seen)
        self.assertEqual([x for x in Site.seen if x[1] != "ok.localhost"], [])
        self.assertEqual([x for x in Site.seen if x[0] != "GET"], [])
        self.assertEqual([x for x in Site.seen if "popup" in x[2] or "fromworker" in x[2] or "ws" in x[2]], [])
        self.assertIn("bad.localhost", " ".join(s.chrome.blocked))

    def test_the_named_profile_is_used_and_only_our_chrome_ends(self):
        for name in ("Default", "Profile 2"):
            s = self.session(name)
            with self.assertRaises(browser.Unusable):
                self.session(name)
            self.assertIsNone(s.proc.poll())
            s.close()
            self.assertIsNotNone(s.proc.poll())
        self.assertTrue(os.path.exists(os.path.join(self.dir, "Profile 2", "Preferences")))


if __name__ == "__main__":
    unittest.main()
