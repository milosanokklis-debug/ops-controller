"""Per-lane browser: the holder process around a session, and what a page may still send while it is closed."""
import io
import json
import os
import shutil
import socket
import stat
import threading
import types
import unittest

from opsctl import browser, browser_session as bs, proof, state
from tests import test_browser_session as t3
from tests.browser_fakes import FakePeer, chrome
from tests.fakes import tmpdir


class FakeHub:
    def progress(self, jid, text):
        pass


class IdlePeer(FakePeer):
    def __init__(self):
        super().__init__({"location.href": "https://github.com/x"})
        self.r, self.w = os.pipe()

    def fileno(self):
        return self.r


class HolderTest(unittest.TestCase):
    def setUp(self):
        t = tmpdir()
        self.addCleanup(t.cleanup)
        self.env = {"HOME": t.name, "PATH": os.environ["PATH"], "XDG_RUNTIME_DIR": t.name, "OPSCTL_JOB_ID": "j1",
                    "OPSCTL_STATE_DIR": os.path.join(t.name, "s"), "OPSCTL_ROLE": "devops"}
        self.running(True)
        self.peer = IdlePeer()
        self.addCleanup(os.close, self.peer.r)
        self.addCleanup(os.close, self.peer.w)
        self.holder = bs.Holder(self.env, types.SimpleNamespace(chrome=chrome(self.peer)),
                                FakeHub())

    def running(self, yes):
        state.save(self.env["OPSCTL_STATE_DIR"], {"listener": {"aux": {"j1:devops": {}} if yes else {}}})

    def serve(self, ticks):
        """Run the loop on a clock that gives these times; the times it did not use."""
        ticks = iter(ticks)
        with bs.listening(bs.socket_path(self.env)) as s:
            self.holder.serve(s, clock=lambda: next(ticks), wait=0)
        return list(ticks)

    def test_ends_after_ten_idle_minutes(self):
        self.assertEqual(self.serve([0, 599, 599, 600, 600, -1]), [600, -1])

    def test_ends_with_the_devops_run(self):
        self.running(False)
        self.assertEqual(self.serve([0, 1, 1, -1, -1]), [-1, -1])

    def test_ends_after_thirty_minutes_in_use(self):
        path = bs.socket_path(self.env)
        now, answers = [0], []

        def clock():
            now[0] += 100
            if now[0] < 5000:
                answers.append(ask())
            return now[0]

        def ask():
            s = socket.socket(socket.AF_UNIX)
            self.addCleanup(s.close)
            s.connect(path)
            s.sendall(b'{"op": "nothing"}\n')
        with bs.listening(path) as listener:
            listener.listen(100)
            self.holder.serve(listener, clock=clock, wait=0)
        self.assertLess(now[0], 2200)
        self.assertGreater(now[0], 1700)

    def test_socket_is_private_and_a_command_is_answered_with_what_was_blocked(self):
        path = bs.socket_path(self.env)
        with bs.listening(path) as listener:
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            th = threading.Thread(target=self.holder.serve, args=(listener,))
            th.start()
            self.addCleanup(th.join)
            self.peer.request("https://evil.test/x")
            out = io.StringIO()
            self.assertEqual(bs.command(types.SimpleNamespace(op="goto", url="https://evil.test/"), self.env, out), 2)
            self.assertIn("not on this lane's allowlist", out.getvalue())
            with self.assertRaises(proof.Refused):
                bs.command(types.SimpleNamespace(op="open"), self.env, out)
            self.assertEqual(bs.command(types.SimpleNamespace(op="close"), self.env, out), 0)
        self.assertFalse(os.path.exists(path))
        self.assertIn("blocked Document evil.test/x", out.getvalue())

    def test_why_a_session_ended_is_told_to_the_next_command(self):
        bs.note_end(self.env, "Chrome is gone")
        with self.assertRaises(proof.Refused) as e:
            bs.command(types.SimpleNamespace(op="snapshot"), self.env, io.StringIO())
        self.assertIn("Chrome is gone", str(e.exception))


class AssetPageTest(unittest.TestCase):
    def test_an_asset_host_never_serves_a_page_or_takes_a_write(self):
        peer = FakePeer()
        c = chrome(peer, gate=lambda request, kind: True)
        for i, (kind, method) in enumerate((("Document", "GET"), ("XHR", "POST"), ("Script", "GET"))):
            peer.request("https://github.githubassets.com/x", kind=kind, method=method, rid=str(i))
        c.pump(0)
        self.assertEqual([peer.outcome(str(i)) for i in range(3)], ["failed", "failed", "continued"])


class LinkedProfileTest(unittest.TestCase):
    def setUp(self):
        t = tmpdir()
        self.addCleanup(t.cleanup)
        self.home = os.path.realpath(t.name)
        self.env = {"HOME": self.home, "XDG_CONFIG_HOME": os.path.join(self.home, "cfg")}

    def test_a_profile_folder_linked_into_the_default_dir_is_refused(self):
        default = os.path.join(self.home, ".config", "google-chrome", "Default")
        d = os.path.join(self.home, "lane")
        os.makedirs(default)
        os.makedirs(d)
        os.symlink(default, os.path.join(d, "Default"))
        with self.assertRaises(browser.Unusable) as e:
            browser.usable_dir(self.env, {"user_data_dir": d, "profile": "Default", "sites": [], "desktop": {}})
        self.assertEqual(e.exception.state, "default-dir")

    def test_the_profile_dir_of_a_rejected_config_stays_denied(self):
        os.makedirs(os.path.dirname(browser.path(self.env)))
        with open(browser.path(self.env), "w") as f:
            json.dump({"user_data_dir": "/data/lane", "profile": "Default", "sites": ["claude.ai"], "desktop": {}}, f)
        with self.assertRaises(browser.Unusable):
            browser.load(self.env)
        self.assertIn("/data/lane", browser.deny_paths(self.env))


LEAVING = """<title>x</title><script>
try { fetchLater('/later', {method: 'POST', body: 'x'}) } catch (e) {}
for (const t of ['pagehide', 'unload', 'visibilitychange'])
  addEventListener(t, () => { navigator.sendBeacon('/beacon', 'x'); fetch('/keep', {method: 'POST', keepalive: true}) });
</script>"""


@unittest.skipUnless(shutil.which("google-chrome"), "no google-chrome here")
class LeavingTest(t3.RealChromeTest):
    test_only_allowed_hosts_and_only_reads_reach_a_server = None
    test_the_named_profile_is_used_and_only_our_chrome_ends = None

    def test_a_page_sends_nothing_while_the_session_closes(self):
        t3.Site.body = LEAVING
        for _ in range(3):
            s = self.session()
            s.chrome.goto("http://ok.localhost:%d/" % self.port)
            s.close()
        self.assertEqual({x[0] for x in t3.Site.seen}, {"GET"})


if __name__ == "__main__":
    unittest.main()
