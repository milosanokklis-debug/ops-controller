"""A stub Cloudflare API (the parts setup.sh uses), served on 127.0.0.1 for one test.

    stub = CFStub(); stub.start(); env["OPS_SETUP_CF_API"] = stub.base; ...; stub.stop()

State is plain dicts on the object, so tests can preset or inspect it. Every request is kept in stub.requests as
(method, path, body). A DELETE is refused (405) and kept. A request without `Authorization: Bearer <TOKEN>` gets 403.
Every client secret the stub hands out is kept in stub.issued, so tests can grep for leaks.
"""
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

TOKEN = "cfapitoken-SENTINEL-" + "z" * 24
ACCOUNT = "acc" + "0" * 29
ZONE = "zone" + "0" * 28
TUNNEL = "bfe7ce3b-0000-4000-8000-000000000001"
TEAM = "little-heart-1c6e.cloudflareaccess.com"
APP_NAMES = ("golem", "ops-hub", "ops-pc concierge", "ops-pc tts", "ops-hub public")
HOSTS = {"golem": "http://localhost:3000", "concierge": "http://localhost:8788", "tts": "http://localhost:8880"}


def aud(name):
    return "aud-" + name.replace(" ", "-") + "-" + "f" * 40


class CFStub:
    def __init__(self):
        self.requests = []
        self.issued = []
        self.apps = {}
        for i, n in enumerate(APP_NAMES):
            self.apps["app%d" % i] = {"id": "app%d" % i, "name": n, "aud": aud(n), "type": "self_hosted",
                                      "domain": n.replace(" ", "-") + ".milovonklis.cc", "session_duration": "24h",
                                      "policies": [{"id": "pol-owner", "name": "ops-hub owner", "decision": "allow",
                                                    "precedence": 1}]}
        self.policies = {"pol-owner": {"id": "pol-owner", "name": "ops-hub owner", "decision": "allow",
                                       "include": [{"email": {"email": "owner@example.com"}}]}}
        self.tokens = {}
        self.dns = {h + ".milovonklis.cc": TUNNEL + ".cfargotunnel.com" for h in HOSTS}
        self.tunnels = {TUNNEL: {"id": TUNNEL, "name": "ssh connectoion"}}
        self.ingress = {TUNNEL: [{"hostname": h + ".milovonklis.cc", "service": s} for h, s in HOSTS.items()]
                        + [{"service": "http_status:404"}]}
        self.addresses = []
        self.server = None

    # ---- life cycle ----
    def start(self):
        stub = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _do(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                body = json.loads(raw) if raw else None
                u = urlparse(self.path)
                stub.requests.append((self.command, u.path, body))
                if self.headers.get("Authorization") != "Bearer " + TOKEN:
                    return self._send(403, {"success": False, "errors": [{"code": 10000, "message": "Authentication error"}]})
                code, result = stub.route(self.command, u.path, parse_qs(u.query), body)
                if code != 200:
                    return self._send(code, {"success": False, "errors": [{"code": 7000, "message": str(result)}]})
                self._send(200, {"success": True, "errors": [], "messages": [], "result": result})

            def _send(self, code, obj):
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = _do

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:%d/client/v4" % self.server.server_address[1]
        return self

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()

    # ---- what tests look at ----
    def writes(self):
        return [r for r in self.requests if r[0] != "GET"]

    def token_by_name(self, name):
        return next((t for t in self.tokens.values() if t["name"] == name), None)

    def policy_by_name(self, name):
        return next((p for p in self.policies.values() if p["name"] == name), None)

    def app_by_name(self, name):
        return next(a for a in self.apps.values() if a["name"] == name)

    def add_token(self, name):
        tid = "tok-" + secrets.token_hex(4)
        sec = "cfsecret-SENTINEL-" + secrets.token_hex(16)
        self.issued.append(sec)
        self.tokens[tid] = {"id": tid, "name": name, "client_id": secrets.token_hex(16) + ".access", "secret": sec}
        return self.tokens[tid]

    # ---- the API ----
    def route(self, method, path, q, body):
        p = path[len("/client/v4"):].strip("/").split("/")
        if method == "DELETE":
            return 405, "DELETE is not allowed in this stub"
        if p == ["accounts"]:
            return 200, [{"id": ACCOUNT, "name": "Owner's account"}]
        if p == ["zones"]:
            return 200, [{"id": ZONE, "name": "milovonklis.cc"}] if q.get("name", [""])[0] in ("", "milovonklis.cc") else []
        if len(p) == 4 and p[0] == "zones" and p[2:] == ["dns_records"]:
            name = q.get("name", [""])[0]
            if name in self.dns:
                return 200, [{"id": "dns-" + name, "type": "CNAME", "name": name, "content": self.dns[name]}]
            return 200, []
        if len(p) < 3 or p[0] != "accounts" or p[1] != ACCOUNT:
            return 404, "not found: " + path
        r = p[2:]
        if r == ["access", "organizations"]:
            return 200, {"name": TEAM.split(".")[0], "auth_domain": TEAM}
        if r == ["access", "apps"]:
            return 200, [self._app_out(a) for a in self.apps.values()]
        if r[:2] == ["access", "apps"] and len(r) == 3:
            a = self.apps.get(r[2])
            if not a:
                return 404, "no app"
            if method == "PUT":
                for k in ("name", "domain", "type"):
                    if k not in body:
                        return 400, "missing " + k
                pols = []
                for e in body.get("policies", []):
                    pid = e["id"] if isinstance(e, dict) else e
                    if pid not in self.policies:
                        return 400, "unknown policy " + pid
                    prec = e.get("precedence") if isinstance(e, dict) else None
                    pols.append({"id": pid, "name": self.policies[pid]["name"],
                                 "decision": self.policies[pid]["decision"], "precedence": prec or len(pols) + 1})
                for k, v in body.items():
                    if k not in ("id", "aud", "created_at", "updated_at", "policies"):
                        a[k] = v
                a["policies"] = pols
            return 200, self._app_out(a)
        if r == ["access", "service_tokens"]:
            if method == "POST":
                t = self.add_token(body["name"])
                return 200, {"id": t["id"], "name": t["name"], "client_id": t["client_id"], "client_secret": t["secret"]}
            return 200, [{"id": t["id"], "name": t["name"], "client_id": t["client_id"]} for t in self.tokens.values()]
        if r[:2] == ["access", "service_tokens"] and len(r) == 4 and r[3] == "rotate" and method == "POST":
            t = self.tokens.get(r[2])
            if not t:
                return 404, "no token"
            t["secret"] = "cfsecret-SENTINEL-" + secrets.token_hex(16)
            self.issued.append(t["secret"])
            return 200, {"id": t["id"], "name": t["name"], "client_id": t["client_id"], "client_secret": t["secret"]}
        if r == ["access", "policies"]:
            if method == "POST":
                if body.get("decision") not in ("allow", "deny", "non_identity", "bypass") or not body.get("include"):
                    return 400, "bad policy"
                pid = "pol-" + secrets.token_hex(4)
                self.policies[pid] = {"id": pid, "name": body["name"], "decision": body["decision"],
                                      "include": body["include"]}
                return 200, self.policies[pid]
            return 200, list(self.policies.values())
        if r[0] == "cfd_tunnel" and len(r) >= 2:
            t = self.tunnels.get(r[1])
            if not t:
                return 404, "no tunnel"
            if r[2:] == ["configurations"]:
                return 200, {"tunnel_id": r[1], "config": {"ingress": self.ingress.get(r[1], [])}}
            if len(r) == 2:
                return 200, t
        if r == ["email", "routing", "addresses"]:
            if method == "POST":
                a = {"id": "addr%d" % len(self.addresses), "email": body["email"], "verified": None}
                self.addresses.append(a)
                return 200, a
            return 200, self.addresses
        return 404, "not found: " + path

    def _app_out(self, a):
        return json.loads(json.dumps(a))
