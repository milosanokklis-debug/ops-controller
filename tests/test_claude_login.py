"""Hub v3.105: `opsctl claude-login` runs one Claude sign-in the owner started on the site."""
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from unittest import mock

from opsctl import claude_login, connections
from opsctl.hub import HubError

LINK = "https://claude.ai/oauth/authorize?code=true&state=abc"
CODE = "good-code_1#state"
# Stands in for claude: prints the link as the real one does, reads the code from its terminal, "signs in".
FAKE = """#!%s
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
done = os.path.join(here, "signed-in")
if sys.argv[1:3] == ["auth", "status"]:
    ok = os.path.exists(done)
    print(json.dumps({"loggedIn": ok, "email": "me@example.edu"} if ok else {"loggedIn": False}))
    sys.exit(0 if ok else 1)
assert sys.argv[1:3] == ["auth", "login"] and sys.stdin.isatty()
assert "CLAUDE_CODE_OAUTH_TOKEN" not in os.environ
if os.path.exists(os.path.join(here, "broken")):
    sys.exit("cannot reach claude.ai")
print("visit:\\n\\x1b]8;;%s\\x07%s\\x1b]8;;\\x07")
if input("Paste code here if prompted > ").strip() != "%s":
    sys.exit("Login failed: Invalid code")
open(done, "w").close()
""" % (sys.executable, LINK, LINK, CODE)


class FakeHub:
    def __init__(self, codes=(), url_error=None):
        self.codes, self.url_error, self.urls, self.results = list(codes), url_error, [], []

    def claude_login_url(self, cid, url):
        if self.url_error:
            raise self.url_error
        self.urls.append((cid, url))

    def claude_login_code(self, cid):
        c = self.codes.pop(0) if self.codes else None
        if isinstance(c, Exception):
            raise c
        return c

    def claude_login_result(self, cid, ok, note):
        self.results.append((cid, ok, note))


class ClaudeLoginTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        path = os.path.join(self.dir, "claude")
        with open(path, "w") as f:
            f.write(FAKE)
        os.chmod(path, stat.S_IRWXU)
        for p in (mock.patch.object(claude_login, "POLL", 0),
                  mock.patch.dict(os.environ, {"PATH": self.dir + ":/usr/bin:/bin"})):
            p.start()
            self.addCleanup(p.stop)

    def go(self, hub):
        err, reports = io.StringIO(), []
        env = {"PATH": self.dir + ":/usr/bin:/bin", "HOME": self.dir, "CLAUDE_CODE_OAUTH_TOKEN": "old"}
        rc = claude_login.main(["--command", "c1"], env=env, hub=hub, err=err, report=lambda a, env: reports.append(a))
        self.assertNotIn(CODE, err.getvalue())
        return rc, reports

    def test_the_link_goes_out_the_code_comes_in_and_the_new_state_is_reported(self):
        hub = FakeHub([None, HubError("busy", 503), CODE])
        self.assertEqual(self.go(hub), (0, [["--report"]]))
        self.assertEqual(hub.urls, [("c1", LINK)])
        self.assertEqual(hub.results, [("c1", True, "signed in as me@example.edu")])

    def test_a_wrong_code_is_a_failure_that_does_not_repeat_the_code(self):
        hub = FakeHub(["wrong-code-123#s"])
        self.assertEqual(self.go(hub), (1, []))
        (_, ok, note), = hub.results
        self.assertFalse(ok)
        self.assertIn("Invalid code", note)
        self.assertNotIn("wrong-code", note)

    def test_a_cancel_on_the_hub_stops_the_login_and_reports_nothing(self):
        for hub in (FakeHub([HubError("over", 409)]), FakeHub(url_error=HubError("over", 409))):
            self.assertEqual(self.go(hub), (1, []))
            self.assertEqual(hub.results, [])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "signed-in")))

    def test_no_link_and_no_code_in_time_are_failures(self):
        with mock.patch.object(claude_login, "CODE_WAIT", 0):
            hub = FakeHub()
            self.go(hub)
            self.assertIn("nobody finished", hub.results[0][2])
        open(os.path.join(self.dir, "broken"), "w").close()
        hub = FakeHub()
        self.go(hub)
        self.assertEqual(hub.urls, [])
        self.assertIn("cannot reach claude.ai", hub.results[0][2])


class SignedOutTest(unittest.TestCase):
    def test_exit_1_with_a_signed_out_answer_is_expired_and_without_one_unknown(self):
        def run(rc, out):
            return lambda *a, **k: mock.Mock(returncode=rc, stdout=out, stderr="boom")
        state = lambda rc, out: connections.claude_login(run(rc, out), {}, 0)["state"]  # noqa: E731
        self.assertEqual(state(1, json.dumps({"loggedIn": False})), "expired")
        self.assertEqual(state(1, "crash"), "unknown")


if __name__ == "__main__":
    unittest.main()
