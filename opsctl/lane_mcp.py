"""MCP servers attached to this instance's lane only: `opsctl job connection` (Devops), `opsctl console connections
attach|remove` (owner turns) and `opsctl connections key` (the owner, on the PC).

The lane's profile is the folder `mcp` next to settings.json. Its mcp.json (0600) is the `--mcp-config` file of the
lane's Builders; "opsctl" in it keeps each server's address and how it is signed in to: login (OAuth), key (a bearer
key) or open. A login or open server is also registered in Claude Code for that folder, which is where `claude mcp
login` signs in; Claude Code keeps those tokens itself. A key server enters "mcpServers" with its key, and is never
registered: a key would show in claude's argv.
"""
import argparse
import contextlib
import fcntl
import getpass
import http.client
import io
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from opsctl import settings
from opsctl.proof import Refused

TIMEOUT = 15
CLAUDE_TIMEOUT = 60
ANSWER_MAX = 1 << 20
_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,30}\Z")
# Claude Code expands ${VAR} in a config file, so no `$` or brace may get in: https://code.claude.com/docs/en/mcp
_URL = re.compile(r"https://(?:\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+)(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~%@:+/-]*)?\Z")
# IPv6 ranges Python calls global that can still lead to a private address: site-local, NAT64, IPv4-compatible, 6to4.
_INSIDE = [ipaddress.ip_network(n) for n in ("fec0::/10", "64:ff9b::/96", "::/96", "2002::/16")]
KEY = re.compile(r"[!-~]{1,4096}\Z")


def folder(env):
    return os.path.join(os.path.dirname(os.path.abspath(settings.path(env))), "mcp")


def config_path(env):
    return os.path.join(folder(env), "mcp.json")


def deny_paths(env):
    """The profile folder of each of this OS user's instances that has a server."""
    from opsctl import instance
    return [folder(e) for e in [env] + instance.sibling_envs(env) if os.path.exists(config_path(e))]


def _load(env):
    try:
        with open(config_path(env)) as f:
            return json.load(f)
    except FileNotFoundError:
        return {"mcpServers": {}, "opsctl": {}}


def servers(env):
    """{full name: {"url", "auth"}} of this instance's lane."""
    return _load(env)["opsctl"]


def ready(env):
    """The full names a session of this lane can start with: a key server is one of them once it has its key."""
    return sorted(_load(env)["mcpServers"])


def _save(env, d):
    if d["opsctl"]:
        settings.write_atomic(config_path(env), json.dumps(d, indent=1) + "\n")
    else:
        os.remove(config_path(env))


@contextlib.contextmanager
def _locked(env):
    os.makedirs(folder(env), mode=0o700, exist_ok=True)
    with open(os.path.join(folder(env), "lock"), "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _full_name(env, name):
    from opsctl.connections import scrub
    lane = settings.load(env)["lane"]
    if not lane:
        raise Refused("this device has no lane yet (opsctl setup)")
    if not _NAME.match(name):
        raise Refused("a server name is 1 to 31 of a-z, 0-9 and -, not %r" % name)
    full = "%s-%s" % (lane, name)
    if scrub(full) != full:
        raise Refused("the name %s is too long: the report would drop it as a token" % full)
    return full


def check_url(url):
    """url, when it is a plain https address of a public server."""
    if not _URL.match(url):
        raise Refused("the address must be https://<host>[:port][/path], with no user, password, query or fragment; "
                      "a command (stdio server) is never attached")
    try:
        u = urlsplit(url)
        found = {a[4][0] for a in socket.getaddrinfo(u.hostname, u.port or 443, type=socket.SOCK_STREAM)}
    except (OSError, ValueError) as e:
        raise Refused("the address does not resolve: %s" % e)
    for a in found:
        ip = ipaddress.ip_address(a.split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global or ip.is_multicast or any(ip in n for n in _INSIDE):
            raise Refused("%s is not a public address" % u.hostname)
    return url


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


def _open(request):
    return urllib.request.build_opener(_NoRedirect).open(request, timeout=TIMEOUT)


def _is_mcp_answer(r):
    """Whether the response (JSON, or an event stream that may stay open) holds an MCP initialize result."""
    end, text = time.monotonic() + TIMEOUT, b""
    while time.monotonic() < end and len(text) < ANSWER_MAX:
        more = r.read1(65536)
        text += more
        for line in [text] + text.splitlines():
            try:
                d = json.loads(line.removeprefix(b"data:"))
            except ValueError:
                continue
            if isinstance(d, dict) and isinstance(d.get("result"), dict) and "protocolVersion" in d["result"]:
                return True
        if not more:
            return False
    return False


def _has_oauth(url):
    """Whether the server's own host publishes OAuth metadata (RFC 9728, RFC 8414)."""
    u = urlsplit(url)
    base = "%s://%s/.well-known/" % (u.scheme, u.netloc)
    for path in ("oauth-protected-resource" + u.path.rstrip("/"), "oauth-protected-resource", "oauth-authorization-server"):
        try:
            with _open(urllib.request.Request(base + path, headers={"User-Agent": "opsctl"})) as r:
                if isinstance(json.loads(r.read(ANSWER_MAX)), dict):
                    return True
        except (OSError, ValueError, http.client.HTTPException):
            continue
    return False


def probe(url, key=None):
    """How the server lets us in (open, login or key), from one MCP initialize; Refused when it is no MCP server."""
    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "opsctl", "version": "1"}}}
    head = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "User-Agent": "opsctl"}
    if key:
        head["Authorization"] = "Bearer " + key
    host = urlsplit(url).hostname
    try:
        with _open(urllib.request.Request(url, json.dumps(body).encode(), head)) as r:
            if _is_mcp_answer(r):
                return "open"
        raise Refused("%s did not answer as an MCP server" % host)
    except urllib.error.HTTPError as e:
        e.close()
        if 300 <= e.code < 400:
            raise Refused("%s answers with a redirect: attach the address it moved to" % host)
        if e.code not in (401, 403):
            raise Refused("%s answered %d" % (host, e.code))
        return "login" if "resource_metadata" in (e.headers.get("WWW-Authenticate") or "") or _has_oauth(url) else "key"
    except (OSError, http.client.HTTPException) as e:
        raise Refused("%s did not answer: %s" % (host, getattr(e, "reason", e)))


def key_state(env, full):
    """(state, why) of a key server, for the connections list."""
    d = _load(env)
    auth = d["mcpServers"].get(full, {}).get("headers", {}).get("Authorization")
    if not auth:
        return "expired", "needs a key"
    try:
        ok = probe(d["opsctl"][full]["url"], auth.removeprefix("Bearer ")) == "open"
    except Refused as e:
        return "failing", str(e)
    return ("connected", None) if ok else ("expired", "the server refused the key")


def _claude(env, *args):
    """(ok, what claude said) of `claude mcp <args>` in the lane's folder."""
    from opsctl import claude
    try:
        p = subprocess.run(["claude", "mcp", *args], cwd=folder(env), env=claude.with_oauth_token(env),
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=CLAUDE_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    return p.returncode == 0, (p.stderr or p.stdout or "").strip()


def attach(env, name, url):
    """Attaches the server and returns its full name; the same name and address again changes nothing."""
    from opsctl.connections import scrub
    full = _full_name(env, name)
    url = check_url(url)
    with _locked(env):
        d = _load(env)
        had = d["opsctl"].get(full)
        if had and had["url"] != url:
            raise Refused("%s is attached with another address: remove it first" % full)
        if had:
            return full
        auth = probe(url)
        if auth != "key":
            _claude(env, "remove", "-s", "local", full)  # left by an attach that stopped half way
            ok, said = _claude(env, "add", "-s", "local", "-t", "http", full, url)
            if not ok:
                raise Refused("claude did not add it: %s" % scrub(said))
            d["mcpServers"][full] = {"type": "http", "url": url}
        d["opsctl"][full] = {"url": url, "auth": auth}
        _save(env, d)
    return full


def remove(env, name):
    from opsctl.connections import scrub
    full = _full_name(env, name)
    with _locked(env):
        d = _load(env)
        if full not in d["opsctl"]:
            raise Refused("%s is not attached" % full)
        if d["opsctl"][full]["auth"] != "key":
            for args in (("logout", full), ("remove", "-s", "local", full)):  # logout needs the registration
                ok, said = _claude(env, *args)
                if not ok and "No MCP server named" not in said:
                    raise Refused("claude mcp %s failed, nothing removed: %s" % (args[0], scrub(said)))
        del d["opsctl"][full]
        d["mcpServers"].pop(full, None)
        _save(env, d)
    return full


def _fix(env, full):
    if servers(env)[full]["auth"] == "key":
        n = env.get("OPSCTL_INSTANCE")
        return "on this PC, run this and paste the key: %sopsctl connections key %s" % ("OPSCTL_INSTANCE=%s " % n if n else "", full)
    return "sign in to it from the site's Connections page"


def _rows(env, *args):
    """(exit code, what it warned about, this lane's servers) of `opsctl connections`."""
    from opsctl import connections
    out, err = io.StringIO(), io.StringIO()
    rc = connections.main(["--json", *args], env=env, out=out, err=err, run=subprocess.run)
    mine = servers(env)
    return rc, err.getvalue(), [i for i in json.loads(out.getvalue() or "[]") if i["name"] in mine]


def add_ops(sub):
    """The `attach` and `remove` subcommands, the same for Devops and the console."""
    a = sub.add_parser("attach", help="attach a public https MCP server as <lane>-<name>; prints the owner's step when it "
                       "needs a login or a key")
    a.add_argument("name", help="a-z, 0-9 and -, without the lane")
    a.add_argument("url", help="the vendor's official https address, with no query")
    sub.add_parser("remove", help="log out and detach it").add_argument("name", help="as it was attached, without the lane")


def command(a, env, out):
    """`connection attach|remove|list` once its caller has checked who runs it."""
    env = {k: v for k, v in env.items() if k != "OPS_CONSOLE_TOKEN"}
    if a.op == "list":
        for i in _rows(env)[2]:
            out.write("%-34s %-10s %s\n" % (i["name"], i["state"], " ".join(x for x in (i.get("detail"), i.get("last_error")) if x)))
        return 0
    full = attach(env, a.name, a.url) if a.op == "attach" else remove(env, a.name)
    rc, warned, rows = _rows(env, "--report")
    row = next((i for i in rows if i["name"] == full), None)
    if a.op == "remove":
        out.write("%s removed\n" % full)
    elif row is None or row["state"] == "connected":
        out.write("%s attached: %s\n" % (full, row["state"] if row else "state unknown"))
    elif row["state"] == "expired":
        out.write("%s attached: %s. The owner's step, as the helpmee reason:\nconnection %s: %s\n"
                  % (full, row["last_error"], full, _fix(env, full)))
    else:
        out.write("%s attached, but it is %s: %s\n" % (full, row["state"], row.get("last_error")))
    if rc:
        out.write("the site does not show it yet, the hourly report will: %s\n" % warned.strip())
    return 0


def _key_server(env, full):
    s = servers(env).get(full)
    if not s or s["auth"] != "key":
        raise Refused("%s is not a server of this lane that takes a key" % full)
    return s


def save_key(env, full, key):
    """Saves the key of an attached server once the server takes it. Returns why it does not (never with
    the key) or None."""
    have, key = _key_server(env, full), key.strip()
    if not KEY.match(key) or "${" in key:
        raise Refused("that is not a key: one word of printable characters")
    if probe(have["url"], key) != "open":
        return "%s refused the key; nothing saved" % urlsplit(have["url"]).hostname
    with _locked(env):
        d = _load(env)
        if d["opsctl"].get(full) != have:
            raise Refused("%s was changed meanwhile: try again" % full)
        d["mcpServers"][full] = {"type": "http", "url": have["url"], "headers": {"Authorization": "Bearer " + key}}
        _save(env, d)
    return None


def set_key(argv, env, out, err, run, hub):
    """`opsctl connections key <full name>`: the owner types the key into a hidden prompt; it is saved once the server
    takes it."""
    from opsctl import connections
    p = argparse.ArgumentParser(prog="opsctl connections key", description="type the key of an MCP server attached to this lane")
    p.add_argument("name", help="the full name, as the Connections page shows it")
    full = p.parse_args(argv).name
    try:
        _key_server(env, full)
        if not sys.stdin.isatty():
            raise Refused("run it in a terminal: the key is typed, never piped or passed")
        why = save_key(env, full, getpass.getpass("Key for %s (hidden): " % full))
        if why:
            err.write("opsctl connections: %s\n" % why)
            return 1
    except Refused as e:
        err.write("opsctl connections: refused: %s\n" % e)
        return 2
    out.write("%s: key saved\n" % full)
    return connections.main(["--report"], env=env, out=out, err=err, run=run, hub=hub)
