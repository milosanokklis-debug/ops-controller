"""Hub v3.107: the owner signs in to an MCP server of this lane on the site; `opsctl claude-login --server` runs it."""
import io
import json
import os
import stat
import sys
import unittest
from unittest import mock

from opsctl import claude_login, lane_mcp
from opsctl.hub import HubError
from tests.test_lane_mcp import FakeHub, LaneCase

LINK = "https://auth.vendor.example/authorize?response_type=code&redirect_uri=http%3A%2F%2Flocalhost%3A5001%2Fcallback&state=st4te"
GOOD = "http://localhost:5001/callback?code=g00d-c0de&state=st4te"
BAD = "http://localhost:5001/callback?code=wr0ng-c0de&state=st4te"
# Stands in for claude: prints and reads as Claude Code 2.1.354 does; its terminal echoes what is typed in.
FAKE = """#!%s
import os, sys
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "cwd"), "w") as f:
    f.write(os.getcwd())
assert sys.argv[1:] == ["mcp", "login", "--no-browser", "hub-fake"] and sys.stdin.isatty(), sys.argv
assert "CLAUDE_CODE_OAUTH_TOKEN" not in os.environ
print('Starting authentication for "hub-fake"\\u2026\\nVisit this URL to authorize:\\n  \\x1b]8;;%s\\x07%s\\x1b]8;;\\x07\\n')
by_itself = os.path.join(here, "by-itself")
if os.path.exists(by_itself):  # a browser on this PC reached claude's own callback
    with open(by_itself) as f:
        got = f.read()
    print()
else:
    got = input("Or paste the redirect URL here: ").strip()
if got != "%s":
    sys.exit("Couldn't complete authentication for hub-fake: invalid_grant " + got.partition("code=")[2])
open(os.path.join(here, "signed-in"), "w").close()
print('Authenticated with "hub-fake".')
""" % (sys.executable, LINK, LINK, GOOD)


class LoginHub(FakeHub):
    def __init__(self, codes=()):
        super().__init__()
        self.codes, self.urls, self.results = list(codes), [], []

    def claude_login_url(self, cid, url):
        self.urls.append((cid, url))

    def claude_login_code(self, cid):
        c = self.codes.pop(0) if self.codes else None
        if isinstance(c, Exception):
            raise c
        return c

    def claude_login_result(self, cid, ok, note):
        self.results.append((cid, ok, note))


class McpLoginTest(LaneCase):
    def setUp(self):
        super().setUp()
        self.bin = self.envs["hub"]["HOME"] + "/bin"
        os.mkdir(self.bin)
        path = os.path.join(self.bin, "claude")
        with open(path, "w") as f:
            f.write(FAKE)
        os.chmod(path, stat.S_IRWXU)
        for p in (mock.patch.object(claude_login, "POLL", 0),
                  mock.patch.dict(os.environ, {"PATH": self.bin + ":/usr/bin:/bin"})):
            p.start()
            self.addCleanup(p.stop)
        self.url = self.server("login").url
        self.assertEqual(self.job("hub", "attach", "fake", self.url)[0], 0)
        self.assertEqual(self.rows("hub")["hub-fake"]["state"], "expired")

    def run_claude(self, argv, **kw):
        if os.path.exists(os.path.join(self.bin, "signed-in")):
            self.claude.logins.add(("hub-fake", self.url))
        return self.claude(argv, **kw)

    def go(self, hub, server="hub-fake", lane="hub"):
        err = io.StringIO()
        env = dict(self.envs[lane], PATH=self.bin + ":/usr/bin:/bin", CLAUDE_CODE_OAUTH_TOKEN="old")
        rc = claude_login.main(["--command", "c1", "--server", server], env=env, hub=hub, err=err, run=self.run_claude)
        said = err.getvalue() + json.dumps(hub.results) + json.dumps(hub.reports) + json.dumps(self.claude.calls)
        for secret in ("g00d-c0de", "wr0ng-c0de", "st4te"):
            self.assertNotIn(secret, said)
        return rc

    def test_the_pasted_address_signs_in_and_the_report_shows_it_connected(self):
        hub = LoginHub([None, GOOD])
        self.assertEqual(self.go(hub), 0)
        self.assertEqual(hub.urls, [("c1", LINK)])
        self.assertEqual(hub.results, [("c1", True, "signed in to hub-fake")])
        row, = [i for i in hub.reports[-1] if i["name"] == "hub-fake"]
        self.assertEqual((row["state"], row["detail"]), ("connected", "lane login: 127.0.0.1"))
        with open(os.path.join(self.bin, "cwd")) as f:
            self.assertEqual(f.read(), os.path.realpath(lane_mcp.folder(self.envs["hub"])))

    def test_a_wrong_address_fails_and_the_server_stays_expired(self):
        hub = LoginHub([BAD])
        self.assertEqual(self.go(hub), 1)
        (_, ok, note), = hub.results
        self.assertFalse(ok)
        self.assertIn("hub-fake", note)
        self.assertEqual(self.rows("hub")["hub-fake"]["state"], "expired")

    def test_a_login_the_list_does_not_confirm_is_a_failure(self):
        hub = LoginHub([GOOD])
        with mock.patch.object(self, "run_claude", self.claude):
            self.assertEqual(self.go(hub), 1)
        self.assertFalse(hub.results[0][1])

    def test_a_browser_on_the_pc_itself_ends_the_login_without_a_paste(self):
        for address, ok in ((BAD, False), (GOOD, True)):
            with open(os.path.join(self.bin, "by-itself"), "w") as f:
                f.write(address)
            hub = LoginHub()
            self.assertEqual(self.go(hub), 0 if ok else 1)
            self.assertEqual([r[1] for r in hub.results], [ok])
            self.assertIn("hub-fake", hub.results[0][2])
            self.assertEqual(len(hub.reports), 1 if ok else 0)

    def test_a_link_the_hub_refuses_is_a_failure_the_owner_sees(self):
        hub = LoginHub([GOOD])
        hub.claude_login_url = mock.Mock(side_effect=HubError("url must be https without a port", 422))
        self.assertEqual(self.go(hub), 1)
        (_, ok, note), = hub.results
        self.assertFalse(ok)
        self.assertIn("link", note)

    def test_only_a_login_server_of_this_lane(self):
        self.job("hub", "attach", "keyed", self.server("key").url)
        for server, lane in (("hub-fake", "personal"), ("hub-other", "hub"), ("hub-keyed", "hub"), ("", "hub")):
            hub = LoginHub([GOOD])
            self.assertEqual(self.go(hub, server, lane), 1)
            self.assertEqual(hub.urls, [])
            self.assertFalse(hub.results[0][1])
        self.assertFalse(os.path.exists(os.path.join(self.bin, "cwd")), "claude never ran")

    def test_a_cancel_on_the_hub_reports_nothing(self):
        hub = LoginHub([HubError("over", 409)])
        self.assertEqual(self.go(hub), 1)
        self.assertEqual((hub.results, hub.reports), ([], []))


if __name__ == "__main__":
    unittest.main()
