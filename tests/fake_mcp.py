"""A fake HTTP MCP server with one tool, `hello`, and a stand-in for the `claude mcp` commands.

Server modes: open (no login), login (OAuth: dynamic registration, authorize, token), key (a fixed bearer key).
"""
import base64
import hashlib
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

KEY = "fake-key-5f1c"


class FakeMcp:
    def __init__(self, mode="open"):
        self.mode, self.codes, self.tokens, self.auth = mode, {}, set(), []
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), type("H", (_Handler,), {"fake": self}))
        self.base = "http://127.0.0.1:%d" % self.httpd.server_port
        self.url = self.base + "/mcp"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def allows(self, header):
        token = (header or "").removeprefix("Bearer ")
        return self.mode == "open" or (self.mode == "key" and token == KEY) or token in self.tokens


class _Handler(BaseHTTPRequestHandler):
    fake = None

    def log_message(self, *a):
        pass

    def _send(self, status, body=None, **headers):
        data = b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        f, u = self.fake, urlsplit(self.path)
        if f.mode == "login" and u.path.startswith("/.well-known/oauth-protected-resource"):
            return self._send(200, {"resource": f.url, "authorization_servers": [f.base]})
        if f.mode == "login" and u.path.startswith("/.well-known/oauth-authorization-server"):
            return self._send(200, {
                "issuer": f.base, "authorization_endpoint": f.base + "/authorize", "token_endpoint": f.base + "/token",
                "registration_endpoint": f.base + "/register", "response_types_supported": ["code"],
                "grant_types_supported": ["authorization_code"], "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none"]})
        if f.mode == "login" and u.path == "/authorize":
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            code = secrets.token_urlsafe(16)
            f.codes[code] = q.get("code_challenge")
            return self._send(302, Location=q["redirect_uri"] + "?" + urlencode({"code": code, "state": q.get("state", "")}))
        return self._send(405 if u.path == "/mcp" else 404)

    def do_POST(self):
        f = self.fake
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        if self.path == "/register":
            return self._send(201, dict(json.loads(raw), client_id="fake-client"))
        if self.path == "/token":
            q = {k: v[0] for k, v in parse_qs(raw).items()}
            want = f.codes.pop(q.get("code"), None)
            got = base64.urlsafe_b64encode(hashlib.sha256(q.get("code_verifier", "").encode()).digest()).rstrip(b"=").decode()
            if want is None or want != got:
                return self._send(400, {"error": "invalid_grant"})
            f.tokens.add("tok-" + secrets.token_urlsafe(8))
            return self._send(200, {"access_token": sorted(f.tokens)[-1], "token_type": "Bearer", "expires_in": 3600})
        if self.path != "/mcp":
            return self._send(404)
        f.auth.append(self.headers.get("Authorization"))
        if f.mode == "broken":
            return self._send(500)
        if f.mode == "moved":
            return self._send(307, Location="http://127.0.0.1:1/mcp")
        if not f.allows(self.headers.get("Authorization")):
            meta = {"WWW_Authenticate": 'Bearer resource_metadata="%s/.well-known/oauth-protected-resource"' % f.base}
            return self._send(401, {"error": "unauthorized"}, **(meta if f.mode == "login" else {}))
        m = json.loads(raw)
        if "id" not in m:
            return self._send(202)
        return self._send(200, {"jsonrpc": "2.0", "id": m["id"], "result": {
            "initialize": {"protocolVersion": m.get("params", {}).get("protocolVersion", "2025-06-18"),
                           "capabilities": {"tools": {}}, "serverInfo": {"name": "fake", "version": "1"}},
            "tools/list": {"tools": [{"name": "hello", "description": "Says hello.", "inputSchema": {"type": "object", "properties": {}}}]},
            "tools/call": {"content": [{"type": "text", "text": "hello"}]}}.get(m["method"], {})})


class FakeClaude:
    """subprocess.run for `claude mcp ...` as Claude Code 2.1.354 does it on one HOME: a local server belongs to the
    folder it was added in, a login to server name plus URL. Records every argv."""

    def __init__(self):
        self.local, self.shared, self.logins, self.calls, self.fail = {}, {}, set(), [], None

    def __call__(self, argv, cwd=None, **kw):
        self.calls.append(list(argv))
        done = lambda rc=0, out="", err="": SimpleNamespace(returncode=rc, stdout=out, stderr=err)  # noqa: E731
        if argv[:2] == ["claude", "auth"]:
            return done(0, json.dumps({"loggedIn": True, "email": "me@example.edu"}))
        assert argv[:2] == ["claude", "mcp"], argv
        verb, mine = argv[2], self.local.setdefault(cwd, {})
        if verb == self.fail:
            return done(1, err="claude said no")
        if verb == "add":
            assert argv[3:7] == ["-s", "local", "-t", "http"], argv
            name, url = argv[7:]
            if name in mine:
                return done(1, err="MCP server %s already exists in local config" % name)
            mine[name] = url
        elif verb == "remove":
            assert argv[3:5] == ["-s", "local"], argv
            if mine.pop(argv[5], None) is None:
                return done(1, err='No MCP server named "%s" in local scope' % argv[5])
        elif verb == "logout":
            self.logins = {x for x in self.logins if x[0] != argv[3]}
        elif verb == "list":
            rows = {**self.shared, **mine}
            return done(0, "Checking MCP server health…\n\n" + "".join(
                "%s: %s (HTTP) - %s\n" % (n, u, "✔ Connected" if (n, u) in self.logins or u.endswith("/open") else "! Needs authentication")
                for n, u in rows.items()))
        return done()
