"""Console hub transport (contract v3.16): device console routes; token routes add X-Console-Token on top of the
signature that `ops-hub call --print` makes."""
import json
import os
import stat
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from tests.fakes import tmpdir

try:
    from opsctl import console_hub
except ImportError:  # red: the module does not exist yet
    console_hub = None

FAKE_CLI = r'''
import json, os, sys
d = os.environ["FAKE_DIR"]
args = sys.argv[1:]
with open(os.path.join(d, "calls.jsonl"), "a") as f:
    f.write(json.dumps({"argv": args, "env": dict(os.environ)}) + "\n")
if args[:2] == ["call", "--print"]:
    method, path = args[2], args[3]
    body = args[4] if len(args) > 4 else None
    sys.stdout.write("%s %s/d/v1%s\n" % (method, os.environ["FAKE_BASE"], path))
    sys.stdout.write("X-Device-Id: dev-1\nX-Timestamp: 1796000000\nX-Signature: c2lnbmVk\n")
    if body is not None:
        sys.stdout.write("content-type: application/json\n\n" + body + "\n")
    sys.exit(0)
method, path = args[1], args[2]
resp = json.loads(os.environ.get("FAKE_RESP") or "{}").get("%s %s" % (method, path), [200, {}])
sys.stderr.write("%d X\n" % resp[0])
if resp[1] is not None:
    sys.stdout.write(json.dumps(resp[1]))
sys.exit(0 if 200 <= resp[0] < 300 else 1)
'''


class Server:
    """A local HTTP server that records each request and answers with the next scripted reply."""

    def __init__(self):
        self.requests, self.replies, self.redirect = [], [], None
        outer = self

        class H(BaseHTTPRequestHandler):
            def _do(self):
                n = int(self.headers.get("content-length") or 0)
                outer.requests.append({"method": self.command, "path": self.path, "headers": dict(self.headers),
                                       "body": self.rfile.read(n) if n else b""})
                status, body = outer.replies.pop(0) if outer.replies else (200, {})
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                if outer.redirect and 300 <= status < 400:
                    self.send_header("location", outer.redirect)
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _do

            def log_message(self, *a):
                pass

        self.httpd = HTTPServer(("127.0.0.1", 0), H)
        self.base = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        self.t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.t.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class Case(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(console_hub, "opsctl.console_hub is missing")
        self.tmp = tmpdir()
        d = self.tmp.name
        self.cli = os.path.join(d, "ops-hub")
        script = os.path.join(d, "fake_cli.py")
        with open(script, "w") as f:
            f.write(FAKE_CLI)
        with open(self.cli, "w") as f:
            f.write("#!/bin/sh\nexec %s %s \"$@\"\n" % (sys.executable, script))
        os.chmod(self.cli, os.stat(self.cli).st_mode | stat.S_IEXEC)
        self.srv = Server()
        self.env = dict(os.environ, FAKE_DIR=d, FAKE_BASE=self.srv.base)
        self.hub = self.make()

    def make(self, **env):
        self.env.update(env)
        return console_hub.ConsoleHub(cli=self.cli, env=dict(self.env), timeout=10)

    def tearDown(self):
        self.srv.close()
        self.tmp.cleanup()

    def cli_calls(self):
        p = os.path.join(self.tmp.name, "calls.jsonl")
        if not os.path.exists(p):
            return []
        with open(p) as f:
            return [json.loads(l) for l in f if l.strip()]


class TestTurnCalls(Case):
    def test_AC_1_1_append_sends_signed_headers_token_and_exact_body(self):
        self.srv.replies.append((200, {"last_seq": 7, "state": "running", "stop": False}))
        msgs = [{"kind": "text", "body": {"text": "hello é"}, "id": "t1:1"}]
        out = self.hub.turn("TOK-123").append(msgs)
        self.assertEqual(out, {"last_seq": 7, "state": "running", "stop": False})
        r = self.srv.requests[0]
        self.assertEqual((r["method"], r["path"]), ("POST", "/d/v1/console/messages"))
        h = {k.lower(): v for k, v in r["headers"].items()}
        self.assertEqual(h["x-device-id"], "dev-1")
        self.assertEqual(h["x-timestamp"], "1796000000")
        self.assertEqual(h["x-signature"], "c2lnbmVk")
        self.assertEqual(h["x-console-token"], "TOK-123")
        self.assertIn("user-agent", h)
        signed = self.cli_calls()[0]["argv"][4]  # the exact body string the CLI signed
        self.assertEqual(r["body"], signed.encode("utf-8"))
        self.assertEqual(json.loads(signed), {"messages": msgs})

    def test_AC_1_1_get_job_route_has_no_body(self):
        self.srv.replies.append((200, {"id": "j1"}))
        self.assertEqual(self.hub.turn("T").call("GET", "/console/jobs/j1"), (200, {"id": "j1"}))
        r = self.srv.requests[0]
        self.assertEqual((r["method"], r["path"], r["body"]), ("GET", "/d/v1/console/jobs/j1", b""))
        self.assertEqual(self.cli_calls()[0]["argv"], ["call", "--print", "GET", "/console/jobs/j1"])

    def test_archive_posts_the_session_reason_and_note_with_the_token(self):
        self.srv.replies.append((201, {"id": "a1"}))
        self.assertEqual(self.hub.turn("T").archive("S1", "idle", "note"), {"id": "a1"})
        r = self.srv.requests[0]
        self.assertEqual((r["method"], r["path"]), ("POST", "/d/v1/console/archive"))
        self.assertEqual(json.loads(r["body"]), {"session_id": "S1", "reason": "idle", "note": "note"})
        self.assertEqual({k.lower(): v for k, v in r["headers"].items()}["x-console-token"], "T")

    def test_archive_404_from_an_old_hub_is_a_hub_error(self):
        self.srv.replies.append((404, {"error": "not_found"}))
        with self.assertRaises(console_hub.HubError) as e:
            self.hub.turn("T").archive("S1", "idle", "n")
        self.assertEqual(e.exception.status, 404)

    def test_jobs_reads_the_board_with_a_query(self):
        self.srv.replies.append((200, [{"id": "j1"}]))
        self.assertEqual(self.hub.turn("T").jobs(state="needs_answers", fields="summary"), [{"id": "j1"}])
        self.assertEqual(self.srv.requests[0]["path"], "/d/v1/console/jobs?state=needs_answers&fields=summary")

    def test_AC_1_2_bad_turn_token_raises_turn_gone(self):
        for call in (lambda t: t.append([{"kind": "text", "body": {"text": "x"}}]),
                     lambda t: t.state(status="working"), lambda t: t.renew()):
            self.srv.replies.append((401, {"error": "bad_turn_token", "detail": "no live turn"}))
            with self.assertRaises(console_hub.TurnGone):
                call(self.hub.turn("T"))

    def test_AC_1_2_finish_401_counts_as_finished(self):
        self.srv.replies.append((401, {"error": "bad_turn_token", "detail": "finished"}))
        self.assertIsNone(self.hub.turn("T").finish("done", session_id="s"))
        self.assertEqual(json.loads(self.srv.requests[0]["body"]), {"outcome": "done", "session_id": "s"})

    def test_AC_1_2_other_refusal_is_hub_error_with_status(self):
        self.srv.replies.append((409, {"error": "bad_state", "detail": "stopping"}))
        with self.assertRaises(console_hub.HubError) as cm:
            self.hub.turn("T").append([{"kind": "text", "body": {"text": "x"}}])
        self.assertNotIsInstance(cm.exception, console_hub.TurnGone)
        self.assertEqual(cm.exception.status, 409)

    def test_AC_1_4_no_server_is_unreachable(self):
        self.srv.close()
        hub = self.make(FAKE_BASE="http://127.0.0.1:9")  # nothing listens on the discard port
        with self.assertRaises(console_hub.Unreachable):
            hub.turn("T").renew()
        self.srv = Server()  # tearDown closes it

    def test_AC_1_5_token_never_reaches_the_cli(self):
        self.srv.replies.append((200, {"state": "running", "stop": False}))
        self.hub.turn("SECRET-TOKEN-XYZ").state(status="busy")
        for c in self.cli_calls():
            self.assertNotIn("SECRET-TOKEN-XYZ", json.dumps(c["argv"]))
            self.assertNotIn("SECRET-TOKEN-XYZ", json.dumps(c["env"]))

    def test_AC_1_5_a_redirect_is_not_followed_with_the_token(self):
        other = Server()
        try:
            self.srv.replies.append((307, {}))
            self.srv.redirect = other.base + "/steal"
            with self.assertRaises(console_hub.HubError):
                self.hub.turn("SECRET-TOKEN-XYZ").renew()
            self.assertEqual(other.requests, [])
        finally:
            other.close()

    def test_AC_1_5_a_token_with_a_line_break_is_refused_without_echo(self):
        with self.assertRaises(console_hub.HubError) as cm:
            self.hub.turn("bad\r\nX-Evil: 1").renew()
        self.assertNotIn("Evil", str(cm.exception))
        self.assertEqual(self.srv.requests, [])


class TestPlainCalls(Case):
    def test_AC_1_3_pending_and_claim_use_the_plain_cli(self):
        pend = {"state": "queued", "turn": "owner", "stop": False, "turn_id": None, "holder": None}
        claim = {"turn_id": "t1", "token": "TOK", "expires_at": "x", "kind": "owner", "session_id": None,
                 "messages": []}
        hub = self.make(FAKE_RESP=json.dumps({"GET /console/pending": [200, pend],
                                              "POST /console/claim": [200, claim]}))
        self.assertEqual(hub.pending(), pend)
        self.assertEqual(hub.claim(), claim)
        argvs = [c["argv"] for c in self.cli_calls()]
        self.assertEqual(argvs[0], ["call", "GET", "/console/pending"])
        self.assertEqual(argvs[1], ["call", "POST", "/console/claim", "{}"])
        self.assertEqual(self.srv.requests, [])

    def test_claim_of_terminal_2_sends_the_terminal_and_terminal_1_sends_none(self):
        hub = self.make(FAKE_RESP=json.dumps({"POST /console/claim": [204, None]}))
        hub.claim(2)
        hub.claim(1)
        argvs = [c["argv"] for c in self.cli_calls()]
        self.assertEqual(argvs, [["call", "POST", "/console/claim", '{"terminal": 2}'], ["call", "POST", "/console/claim", "{}"]])

    def test_AC_1_3_claim_204_is_none(self):
        hub = self.make(FAKE_RESP=json.dumps({"POST /console/claim": [204, None]}))
        self.assertIsNone(hub.claim())

    def test_AC_1_3_pending_refusal_is_hub_error(self):
        hub = self.make(FAKE_RESP=json.dumps({"GET /console/pending": [404, {"error": "not_found"}]}))
        with self.assertRaises(console_hub.HubError):
            hub.pending()


if __name__ == "__main__":
    unittest.main()
