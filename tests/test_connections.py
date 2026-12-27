"""Hub v3.66: `opsctl connections` probes this device's logins and OAuth connections; never a token or URL."""
import io
import json
import os
import subprocess
import unittest
import urllib.error
from datetime import datetime, timezone
from unittest import mock

try:
    from opsctl import connections
except ImportError:  # red: the module does not exist yet
    connections = None

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "connections")
NOW = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc).timestamp()
TOKEN = "gho_" + "T" * 36


def fixture(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


class P:
    def __init__(self, rc=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


class FakeRun:
    """subprocess.run for claude and gh: answers by argv, records each call and its timeout."""

    def __init__(self, auth=None, mcp=None, gh=None):
        self.auth = fixture("auth_status_expired.json") if auth is None else auth
        self.mcp = fixture("mcp_list.txt") if mcp is None else mcp
        self.gh = gh or {}
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append((list(argv), kw.get("timeout")))
        if argv[:3] == ["claude", "auth", "status"]:
            return self._answer(self.auth)
        if argv[:3] == ["claude", "mcp", "list"]:
            return self._answer(self.mcp)
        if argv[0] == "gh":
            login = argv[argv.index("--user") + 1] if "--user" in argv else None
            if argv[1:3] == ["auth", "token"]:
                return self.gh.get(login, P(1, "", "no oauth token found for github.com account %s" % login))
            if argv[1:3] == ["api", "user"]:
                return P(0, "me\n") if kw["env"].get("GH_TOKEN") == TOKEN else P(1, "", "HTTP 401 Bad credentials (gho_leak123)")
        raise AssertionError("unexpected command %r" % (argv,))

    @staticmethod
    def _answer(a):
        if isinstance(a, BaseException):
            raise a
        return a if isinstance(a, P) else P(0, a)


GITHUB = {"default": "me", "accounts": {"corp/*": "worker"}}


class Case(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(connections, "opsctl.connections is missing")


class ProbeTest(Case):
    def probe(self, run):
        return connections.probe(GITHUB, {"PATH": "/bin", "GH_TOKEN": "inherited"}, NOW, run=run)

    def test_mcp_list_auth_status_and_github_map_to_rows_without_tokens_or_urls(self):
        run = FakeRun(gh={"me": P(0, TOKEN + "\n")})
        items, warnings = self.probe(run)
        by = {i["name"]: i for i in items}
        self.assertNotIn("plugin:kit-core:playwright", by)
        self.assertNotIn("plugin:kit-code:semgrep", by)
        self.assertEqual(by["claude-login"]["kind"], "claude_login")
        self.assertEqual(by["claude-login"]["state"], "expired")
        self.assertEqual(by["claude-login"]["detail"], "agent@example.edu")
        self.assertEqual((by["plugin:kit-design:motion"]["kind"], by["plugin:kit-design:motion"]["state"]), ("mcp_server", "expired"))
        self.assertEqual(by["plugin:kit-x:events"]["state"], "connected")
        self.assertEqual(by["claude.ai Figma"], dict(by["claude.ai Figma"], kind="claude_ai_connector", state="expired"))
        self.assertEqual(by["claude.ai Claude Docs"]["state"], "connected")
        self.assertEqual(by["claude.ai Google Drive"]["state"], "failing")
        self.assertIn("HTTP 401", by["claude.ai Google Drive"]["last_error"])
        self.assertEqual((by["github:me"]["state"], by["github:me"]["detail"]), ("connected", "me"))
        self.assertEqual((by["github:worker"]["kind"], by["github:worker"]["state"]), ("github", "failing"))
        self.assertIn("gh auth login", by["github:worker"]["last_error"])
        for i in items:
            self.assertEqual(i["checked_at"], "2026-12-16T10:00:00Z")
            self.assertLessEqual(len(i.get("last_error") or ""), 300)
        self.assertEqual(len(warnings), 1)
        self.assertIn("unknown format", warnings[0])

        blob = json.dumps(items) + json.dumps(warnings)
        for bad in ("gho_", "http://", "https://", "mcp-gate", "npx", TOKEN):
            self.assertNotIn(bad, blob)
        gh_env = [kw for argv, kw in run.calls if argv[0] == "gh"]
        self.assertTrue(gh_env)

    def test_the_inherited_gh_token_never_answers_for_a_login(self):
        run = FakeRun()
        calls = []
        orig = run.__call__

        def spy(argv, **kw):
            if argv[0] == "gh":
                calls.append(kw.get("env", {}).get("GH_TOKEN"))
            return orig(argv, **kw)

        items, _ = connections.probe(GITHUB, {"PATH": "/bin", "GH_TOKEN": "inherited"}, NOW, run=spy)
        self.assertNotIn("inherited", calls)
        self.assertEqual({i["state"] for i in items if i["kind"] == "github"}, {"failing"})

    def test_login_states_and_timeouts(self):
        later = lambda days: json.dumps({"loggedIn": True, "loginExpiresAt": datetime.fromtimestamp(NOW + days * 86400, timezone.utc).isoformat()})
        state = lambda auth: {i["name"]: i for i in connections.probe({}, {}, NOW, run=FakeRun(auth=auth, mcp=""))[0]}["claude-login"]["state"]
        self.assertEqual(state(later(10)), "connected")
        self.assertEqual(state(later(2)), "expiring")
        self.assertEqual(state(json.dumps({"loggedIn": False})), "expired")
        self.assertEqual(state(subprocess.TimeoutExpired(["claude"], 30)), "unknown")
        self.assertEqual(state("not json"), "unknown")

        run = FakeRun(mcp=subprocess.TimeoutExpired(["claude"], 90))
        items, warnings = connections.probe({}, {}, NOW, run=run)
        self.assertEqual([i["name"] for i in items], ["claude-login"])
        self.assertTrue(any("mcp list" in w for w in warnings))
        self.assertEqual(dict((a[1], t) for a, t in run.calls), {"auth": 30, "mcp": 90})


    def test_a_failed_mcp_list_keeps_the_remembered_items_as_unknown(self):
        run = FakeRun(mcp=subprocess.TimeoutExpired(["claude"], 90))
        remembered = [{"name": "claude.ai Gmail", "kind": "claude_ai_connector"}]
        items, _ = connections.probe({}, {}, NOW, run=run, remembered=remembered)
        gmail = {i["name"]: i for i in items}["claude.ai Gmail"]
        self.assertEqual(gmail["state"], "unknown")
        self.assertIn("timed out", gmail["last_error"])

    def test_a_name_that_looks_like_a_token_is_left_out_with_a_warning(self):
        mcp = "claude.ai Figma: https://mcp.figma.com/mcp - \u2714 Connected\n" + "A" * 40 + ": https://x.example/mcp (HTTP) - \u2714 Connected\n"
        items, warnings = connections.probe({}, {}, NOW, run=FakeRun(mcp=mcp))
        self.assertEqual([i["name"] for i in items], ["claude-login", "claude.ai Figma"])
        self.assertTrue(any("looks like a token" in w for w in warnings), warnings)
        self.assertNotIn("A" * 40, json.dumps(warnings))

class LoginItemTest(unittest.TestCase):
    def test_S3_the_printed_status_alone_gives_the_state(self):
        self.assertTrue(hasattr(connections, "login_item"), "connections.login_item is missing")
        soon = datetime.fromtimestamp(NOW + 3600, timezone.utc).isoformat()
        for text, want in (('{"loggedIn": true}', "connected"), ('{"loggedIn": false}', "expired"),
                           (json.dumps({"loggedIn": True, "loginExpiresAt": soon}), "expiring"),
                           (fixture("auth_status_expired.json"), "expired"), ("", "unknown"), ("[]", "unknown")):
            self.assertEqual(connections.login_item(text, NOW)["state"], want, text)


class AccountTest(Case):
    MCP = ("claude.ai Figma: https://mcp.figma.com/mcp - \u2714 Connected\n"
           "plugin:kit-x:events: https://events.example.com/sse (SSE) - \u2714 Connected\n")

    def test_every_item_names_its_own_account(self):
        auth = json.dumps({"loggedIn": True, "email": "a@x"})
        run = FakeRun(auth=auth, mcp=self.MCP, gh={"l1": P(0, TOKEN + "\n"), "l2": P(0, TOKEN + "\n")})
        items, _ = connections.probe({"default": "l1", "accounts": {"corp/*": "l2"}}, {"PATH": "/bin"}, NOW, run=run)
        self.assertEqual({i["name"]: i.get("account") for i in items}, {
            "claude-login": "a@x", "claude.ai Figma": "a@x", "plugin:kit-x:events": "a@x", "github:l1": "l1", "github:l2": "l2"})

    def test_a_failed_auth_status_leaves_the_connectors_without_an_account(self):
        run = FakeRun(auth=P(1, "", "boom"), mcp=self.MCP)
        items, _ = connections.probe({}, {}, NOW, run=run)
        by = {i["name"]: i for i in items}
        self.assertNotIn("account", by["claude.ai Figma"])
        self.assertNotIn("account", by["plugin:kit-x:events"])
        self.assertNotIn("account", by["claude-login"])


class ScrubTest(Case):
    def test_every_secret_pattern_is_redacted_and_the_text_capped(self):
        raw = ("ghp_aaa gho_bbb ghs_ccc ghu_ddd github_pat_11AB_cd sk-ant-api03-xyz Bearer abc.def token=s3cret "
               "token: s4cret https://x.example/a?b=1 " + "f0" * 20 + " tail" * 200)
        out = connections.scrub(raw)
        for bad in ("ghp_", "gho_", "ghs_", "ghu_", "github_pat_", "sk-ant", "abc.def", "s3cret", "s4cret", "https://", "f0f0f0"):
            self.assertNotIn(bad, out)
        self.assertLessEqual(len(out), 300)


class PlannerAccessTest(Case):
    ENV = {"OPS_PLANNER_URL": "https://planner.example"}

    def row(self, state=None, keyring=True, env=None):
        """The planner-access row; state: what the website says to the token the keyring holds."""
        from opsctl import attachments
        with mock.patch.object(attachments, "creds", lambda env, run=None: ("id", TOKEN) if keyring else None), \
                mock.patch.object(attachments, "_open", mock.Mock(side_effect=state)):
            out = io.StringIO()
            connections.main(["--json"], github={}, env=self.ENV if env is None else env, now=NOW, run=FakeRun(mcp=""), out=out, err=io.StringIO())
        self.assertNotIn(TOKEN, out.getvalue())
        return next((i for i in json.loads(out.getvalue()) if i["name"] == "planner-access"), None)

    def test_the_websites_token_is_a_row_of_its_own(self):
        http = lambda code: urllib.error.HTTPError("https://planner.example", code, "x", {}, io.BytesIO())
        self.assertEqual(self.row(keyring=False)["state"], "expired")
        for code, state in ((400, "connected"), (404, "connected"), (302, "expired"), (401, "expired"), (403, "expired"), (502, "failing")):
            self.assertEqual(self.row(http(code))["state"], state, code)
        row = self.row(OSError("no route"))
        self.assertEqual((row["kind"], row["state"], row["detail"]), ("device_credential", "failing", "planner.example"))

    def test_a_stored_token_no_header_can_carry_needs_a_new_one(self):
        self.assertEqual(self.row(UnicodeEncodeError("latin-1", "abc\u200b", 3, 4, "x"))["state"], "expired")

    def test_a_hub_that_does_not_know_the_row_gets_the_others(self):
        from opsctl.hub import HubError
        sent = []

        class Hub:
            def report_connections(self, items, command_id):
                sent.append([i["kind"] for i in items])
                if "device_credential" in sent[-1] or command_id == "bad":
                    raise HubError("400 bad_body: kind", 400)

        rows = [{"kind": "claude_login"}, {"kind": "device_credential"}]
        self.assertEqual(connections.report(Hub(), rows), (0, None))
        self.assertEqual(sent, [["claude_login", "device_credential"], ["claude_login"]])
        self.assertEqual(connections.report(Hub(), rows, "bad")[0], 1)

    def test_a_device_without_the_website_or_a_keyring_has_no_such_row(self):
        self.assertIsNone(self.row(env={}))
        self.assertIsNone(self.row(env=dict(self.ENV, OPSCTL_KEYCHAIN="off")))


class CliTest(Case):
    def test_table_and_json(self):
        run = FakeRun(gh={"me": P(0, TOKEN + "\n")})
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(connections.main([], github=GITHUB, env={}, now=NOW, run=run, out=out, err=err), 0)
        text = out.getvalue()
        self.assertIn("claude.ai Figma", text)
        self.assertIn("expired", text)
        self.assertNotIn(TOKEN, text)
        self.assertIn("unknown format", err.getvalue())
        out = io.StringIO()
        self.assertEqual(connections.main(["--json"], github=GITHUB, env={}, now=NOW, run=run, out=out, err=io.StringIO()), 0)
        data = json.loads(out.getvalue())
        self.assertIn("github:me", [i["name"] for i in data])


    def test_a_refused_report_says_why(self):
        from opsctl.hub import HubError

        class Hub:
            def report_connections(self, items, command_id):
                raise HubError("422 bad_body: connections[3].name looks like a secret", 422)

        err = io.StringIO()
        rc = connections.main(["--report"], github={}, env={}, now=NOW, run=FakeRun(mcp=""), out=io.StringIO(), err=err, hub=Hub())
        self.assertEqual(rc, 1)
        self.assertIn("looks like a secret", err.getvalue())

if __name__ == "__main__":
    unittest.main()
