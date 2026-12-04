"""Cloudflare for setup.sh: read the account, zone, Access team and app AUDs, check the tunnel routes, and create the
Access service tokens and their Service Auth policies by name. Standard library only.

The API token is the first line of stdin (never argv, never printed). New or rotated client secrets go straight to
their target (the website .env, or `ops-pc concierge setup-token` on stdin) and are never printed. Nothing here
deletes a Cloudflare resource or writes DNS or tunnel settings. OPS_SETUP_CF_API overrides the API base (tests).

  cf.py verify                                         the token works (lists an account)
  cf.py read --cache C                                 facts into C (0600), tunnel report on stdout
  cf.py tokens --cache C --planner-env P --pca D --store S     one line per token: NAME missing|stored|unstored
  cf.py apply --cache C --planner-env P --pca D --store S [--rotate A,B] [--opsctl BIN]
                                                       create missing tokens, rotate A,B, deliver, policies, attach
                                                       (opsctl-planner: its id goes to ACCESS_SERVICE_CLIENT_IDS, its secret
                                                       to `BIN planner-token set` on stdin)
  cf.py email --cache C [--add EMAIL]                  Email Routing destinations: exit 0 when one is verified
  cf.py cached --cache C [--aud NAME]                  (no token) exit 0 when C is complete; prints one AUD
"""
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import envfill  # noqa: E402

API = os.environ.get("OPS_SETUP_CF_API", "https://api.cloudflare.com/client/v4").rstrip("/")
if not (API.startswith("https://") or API.startswith("http://127.0.0.1:")):
    sys.exit("cf.py: OPS_SETUP_CF_API must be https:// (or http://127.0.0.1 for tests)")
DOMAIN = os.environ.get("OPS_DOMAIN") or "example.com"  # your Cloudflare zone; setup.sh exports OPS_DOMAIN
APPS = ("golem", "ops-hub", "ops-pc concierge", "ops-pc tts")
ROUTES = {"golem": "http://localhost:3000", "concierge": "http://localhost:8788", "tts": "http://localhost:8880"}
# token name -> the Access apps its Service Auth policy (same name) is attached to
TOKENS = {"planner-concierge": ("ops-pc concierge", "ops-pc tts"), "ops-pc-concierge": ("ops-hub",),
          "planner-hub": ("ops-hub",), "opsctl-planner": ("golem",)}
# the tokens the website uses: name -> its client id and secret names in the planner's .env
WEB_ENV = {"planner-concierge": ("CONCIERGE_ACCESS_CLIENT_ID", "CONCIERGE_ACCESS_CLIENT_SECRET"),
           "planner-hub": ("OPS_HUB_ACCESS_CLIENT_ID", "OPS_HUB_ACCESS_CLIENT_SECRET")}


IDS_VAR = "ACCESS_SERVICE_CLIENT_IDS"   # the website's allowed service-token ids (comma list)


class CFError(Exception):
    pass


class CF:
    def __init__(self, token):
        self.token = token

    def call(self, method, path, body=None, query=None):
        url = API + path + ("?" + urllib.parse.urlencode(query) if query else "")
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", "Bearer " + self.token)
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                out = json.load(r)
        except urllib.error.HTTPError as e:
            try:
                out = json.load(e)
            except ValueError:
                raise CFError("%s %s: HTTP %d" % (method, path, e.code))
        except (urllib.error.URLError, OSError) as e:
            raise CFError("could not reach the Cloudflare API (%s)" % getattr(e, "reason", e))
        if not out.get("success"):
            msgs = "; ".join(str(x.get("message")) for x in out.get("errors") or []) or "failed"
            raise CFError("%s %s: %s" % (method, path, msgs))
        return out.get("result")

    def get(self, path, **query):
        return self.call("GET", path, query=query or None)

    def list(self, path):
        return self.get(path, per_page=1000) or []


def load(path):
    return envfill.load_cache(path)


def save(path, data):
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(tmp, path)


def account(cf):
    zones = cf.get("/zones", name=DOMAIN) or []
    if not zones:
        raise CFError("the token can't see the zone %s (tick Zone %s: DNS Read)" % (DOMAIN, DOMAIN))
    acc = (zones[0].get("account") or {}).get("id")
    if not acc:
        accs = cf.get("/accounts") or []
        if not accs:
            raise CFError("the token can't see an account")
        acc = accs[0]["id"]
    return acc, zones[0]["id"]


def read(cf, cache):
    acc, zone = account(cf)
    base = "/accounts/%s" % acc
    org = cf.get(base + "/access/organizations") or {}
    apps = {a.get("name"): a for a in cf.list(base + "/access/apps")}
    missing = [n for n in APPS if n not in apps]
    if missing:
        raise CFError("no Access application named %s; the names must be exactly: %s" % (", ".join(missing), ", ".join(APPS)))
    c = load(cache)
    c.update({"account_id": acc, "zone_id": zone, "team_domain": org.get("auth_domain", ""),
              "app_ids": {n: apps[n]["id"] for n in APPS}, "auds": {n: apps[n]["aud"] for n in APPS}})
    if not c["team_domain"]:
        raise CFError("the Access organization has no team domain")
    save(cache, c)
    print("  account, zone, Access team %s and the AUD of %s read" % (c["team_domain"], ", ".join(APPS)))
    tunnel_report(cf, base, zone)


def tunnel_report(cf, base, zone):
    """Says whether golem, concierge and tts point at one tunnel that routes them to the local ports; changes nothing."""
    seen, ingress_of = {}, {}
    for h, want in ROUTES.items():
        name = "%s.%s" % (h, DOMAIN)
        recs = cf.get("/zones/%s/dns_records" % zone, type="CNAME", name=name) or []
        content = recs[0]["content"] if recs else ""
        if not content.endswith(".cfargotunnel.com"):
            print("  mismatch: %s has no CNAME to a tunnel (%s); fix it in the dashboard" % (name, content or "none"))
            continue
        tid = content[:-len(".cfargotunnel.com")]
        seen[h] = tid
        if tid not in ingress_of:
            try:
                t = cf.get(base + "/cfd_tunnel/%s" % tid) or {}
                conf = cf.get(base + "/cfd_tunnel/%s/configurations" % tid) or {}
                ingress_of[tid] = (t.get("name", tid), (conf.get("config") or {}).get("ingress") or [])
            except CFError as e:
                ingress_of[tid] = (tid, [])
                print("  mismatch: %s points at tunnel %s, which this token can't read (%s)" % (name, tid, e))
        tname, ingress = ingress_of[tid]
        svc = next((r.get("service") for r in ingress if r.get("hostname") == name), None)
        if svc == want:
            print("  tunnel: %s -> %s -> %s" % (name, tname, svc))
        else:
            print("  mismatch: %s on tunnel %s goes to %s, expected %s; fix the route in the dashboard"
                  % (name, tname, svc or "no route", want))
    if len(set(seen.values())) > 1:
        print("  mismatch: golem, concierge and tts point at different tunnels (%s); they should all be this PC's"
              % ", ".join("%s=%s" % kv for kv in sorted(seen.items())))


def pc_env(store):
    env = dict(os.environ)
    if store == "file":
        env["OPS_PC_SECRET_STORE"] = "file"
    return env


def stored(name, tok, a):
    """Whether the token's secret is already at its target on this PC."""
    if name == "opsctl-planner":  # its secret is in a listener user's keyring; the website only knows the id
        return tok.get("client_id") in envfill.read(a["planner_env"]).get(IDS_VAR, "").split(",")
    if name in WEB_ENV:
        e = envfill.read(a["planner_env"])
        id_name, secret_name = WEB_ENV[name]
        return e.get(id_name) == tok.get("client_id") and bool(e.get(secret_name))
    ops_pc = os.path.join(a["pca"], "bin", "ops-pc")
    if not os.path.exists(ops_pc):
        return False
    r = subprocess.run([ops_pc, "concierge", "status"], cwd=a["pca"], env=pc_env(a["store"]), stdin=subprocess.DEVNULL,
                       capture_output=True, text=True)
    return "access token: set" in r.stdout


def deliver_planner(client_id, secret, a):
    path = a["planner_env"]
    ids = [i for i in envfill.read(path).get(IDS_VAR, "").split(",") if i]
    if client_id not in ids:
        envfill.set_values(path, {IDS_VAR: ",".join(ids + [client_id])}, overwrite=True, make_backup=True)
    print("  added opsctl-planner to %s in %s" % (IDS_VAR, path))
    if a.get("opsctl"):
        r = subprocess.run([a["opsctl"], "planner-token", "set"], input="%s\n%s\n" % (client_id, secret), text=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode == 0:
            print("  stored opsctl-planner in this user's keyring with opsctl planner-token set")
            return
    print("  next: run `opsctl planner-token set` as each listener user (client id %s; the secret was not kept: "
          "rotate opsctl-planner in Zero Trust -> Access -> Service Auth if you need it again)" % client_id)


def deliver(name, client_id, secret, a):
    if name == "opsctl-planner":
        return deliver_planner(client_id, secret, a)
    if name in WEB_ENV:
        id_name, secret_name = WEB_ENV[name]
        envfill.set_values(a["planner_env"], {id_name: client_id, secret_name: secret}, overwrite=True, make_backup=True)
        print("  stored %s in %s" % (name, a["planner_env"]))
        return
    pca = a["pca"]
    if not os.path.exists(os.path.join(pca, "bin", "ops-pc")):
        raise CFError("ops-qol-agents is not cloned at %s, so %s has nowhere to go; run setup with --only repos" % (pca, name))
    if os.path.exists(os.path.join(pca, "package.json")) and not os.path.isdir(os.path.join(pca, "node_modules")):
        if subprocess.run(["npm", "ci"], cwd=pca, stdin=subprocess.DEVNULL, stdout=sys.stderr).returncode != 0:
            raise CFError("npm ci failed in %s, so %s was not stored; run cd %s && npm ci, then run setup again"
                          " and answer y to rotate it" % (pca, name, pca))
    r = subprocess.run([os.path.join(pca, "bin", "ops-pc"), "concierge", "setup-token"], cwd=pca, env=pc_env(a["store"]),
                       input="%s\n%s\n" % (client_id, secret), text=True, stdout=subprocess.DEVNULL)
    if r.returncode != 0:
        raise CFError("ops-pc concierge setup-token failed for %s" % name)
    print("  stored %s with ops-pc concierge setup-token" % name)


def tokens_by_name(cf, base):
    return {t.get("name"): t for t in cf.list(base + "/access/service_tokens")}


def token_status(cf, a):
    base = "/accounts/%s" % load(a["cache"])["account_id"]
    toks = tokens_by_name(cf, base)
    for n in TOKENS:
        if n not in toks:
            print(n, "missing")
        else:
            print(n, "stored" if stored(n, toks[n], a) else "unstored")


def apply(cf, a, rotate):
    c = load(a["cache"])
    base = "/accounts/%s" % c["account_id"]
    toks = tokens_by_name(cf, base)
    unstored, manual = [], []
    for n in TOKENS:
        t = toks.get(n)
        if t is None:
            t = cf.call("POST", base + "/access/service_tokens", {"name": n, "duration": "forever"})
            print("  created service token %s" % n)
            deliver(n, t["client_id"], t["client_secret"], a)
            toks[n] = t
        elif n in rotate:
            r = cf.call("POST", base + "/access/service_tokens/%s/rotate" % t["id"], {})
            print("  rotated service token %s" % n)
            deliver(n, r.get("client_id") or t["client_id"], r["client_secret"], a)
        elif not stored(n, t, a):
            unstored.append(n)
    pols = {p.get("name"): p for p in cf.list(base + "/access/policies")}
    for n, apps in TOKENS.items():
        p = pols.get(n)
        if p is None:
            p = cf.call("POST", base + "/access/policies", {
                "name": n, "decision": "non_identity", "include": [{"service_token": {"token_id": toks[n]["id"]}}]})
            print("  created Service Auth policy %s" % n)
        for app_name in apps:
            if not attach(cf, base, c["app_ids"][app_name], app_name, p):
                manual.append((app_name, n))
    for app_name, n in manual:
        print("  needs you: %s has an app-only (legacy) policy, so this script does not rewrite its policy list; in"
              " Zero Trust -> Access -> Applications -> %s -> Policies, add the existing policy %s" % (app_name, app_name, n))
    if manual:
        return 5
    if unstored:
        print("  needs you: %s exists but its secret is not on this PC; run again and answer y to rotate it"
              % ", ".join(unstored))
        return 4
    return 0


def attach(cf, base, app_id, app_name, policy):
    app = cf.get(base + "/access/apps/%s" % app_id)
    have = sorted(app.get("policies") or [], key=lambda p: p.get("precedence") or 0)
    if any(p.get("id") == policy["id"] for p in have):
        return True
    if any(p.get("reusable") is False for p in have):
        return False   # a legacy app-owned policy left out of a PUT would be deleted: leave the app to the owner
    body = {k: v for k, v in app.items() if k not in ("id", "aud", "created_at", "updated_at", "policies")}
    body["policies"] = [{"id": p["id"], "precedence": i + 1} for i, p in enumerate(have)]
    body["policies"].append({"id": policy["id"], "precedence": len(have) + 1})
    cf.call("PUT", base + "/access/apps/%s" % app_id, body)
    print("  attached policy %s to %s (its other policies kept)" % (policy["name"], app_name))
    return True


def email(cf, a, add):
    base = "/accounts/%s" % load(a["cache"])["account_id"]
    addrs = cf.list(base + "/email/routing/addresses")
    if add and not any(x.get("email") == add for x in addrs):
        cf.call("POST", base + "/email/routing/addresses", {"email": add})
        print("  added %s; Cloudflare sends it a verification email" % add)
        addrs = cf.list(base + "/email/routing/addresses")
    for x in addrs:
        print("  %s %s" % ("verified" if x.get("verified") else "pending", x.get("email")))
    return 0 if any(x.get("verified") for x in addrs) else 1


def main(argv):
    cmd, args = argv[0], argv[1:]
    if cmd == "cached":  # no token needed: is the cache complete; --aud NAME prints that app's AUD (not a secret)
        c = load(args[args.index("--cache") + 1])
        ok = c.get("account_id") and c.get("team_domain") and all(c.get("auds", {}).get(n) for n in APPS)
        if ok and "--aud" in args:
            print(c["auds"].get(args[args.index("--aud") + 1], ""))
        return 0 if ok else 1
    token = sys.stdin.readline().strip()
    if not token:
        sys.stderr.write("cf.py: no API token on stdin\n")
        return 2
    cf = CF(token)
    o = lambda f, d=None: args[args.index(f) + 1] if f in args else d
    a = {"cache": o("--cache"), "planner_env": o("--planner-env"), "pca": o("--pca"), "store": o("--store", "keyring"),
         "opsctl": o("--opsctl")}
    try:
        if cmd == "verify":
            accounts(cf)
        elif cmd == "read":
            read(cf, a["cache"])
        elif cmd == "tokens":
            token_status(cf, a)
        elif cmd == "apply":
            return apply(cf, a, set(filter(None, (o("--rotate") or "").split(","))))
        elif cmd == "email":
            return email(cf, a, o("--add"))
        else:
            sys.stderr.write(__doc__)
            return 2
    except CFError as e:
        print("  cloudflare: %s" % e)
        return 1
    return 0


def accounts(cf):
    if not cf.get("/accounts"):
        raise CFError("the token can't see an account")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
