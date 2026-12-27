"""`opsctl connections [--json] [--report [--command ID]]`: this device's logins and OAuth connections (hub v3.66).

Probes, each with a timeout (a timed-out probe is unknown):
- claude_login: `claude auth status --json` (loggedIn, loginExpiresAt; no token in it).
- claude.ai connectors and remote (HTTP/SSE) MCP servers: `claude mcp list`. Local stdio servers (the plugins'
  mcp-gate.sh) are not OAuth and are left out; URLs and command lines are never kept.
- the MCP servers attached to this lane (opsctl/lane_mcp.py), each with `lane <login|key|open>: <host>` as its detail.
- planner-access: the website's access token this device keeps in the keyring (opsctl/attachments.py), asked by one GET.
- github: each login of the settings github map, checked as a job's account is (opsctl/accounts.py); the token
  stays inside that check.
Every error is scrubbed of token-like text and URLs and cut to 300 characters. Nothing here ever runs a login: each
fix is an owner step the hub shows. Each item names its `account` when known (hub v3.71): the Claude email for the
login and, from the same probe env, its connectors and MCP servers; the login for github. --report posts the list
to the hub (POST /connections), then runs `ops-pc connections --report` when ops-pc is on PATH (best effort, its
failure does not change the exit code); exit 3 means the hub has no such route, 4 the hub's D1 read limit (503
d1_quota).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

from opsctl import lane_mcp

AUTH_TIMEOUT = 30
MCP_TIMEOUT = 90  # `claude mcp list` starts every MCP server
PC_TIMEOUT = 60
EXPIRING_SEC = 3 * 86400
ERROR_MAX = 300
RC_NO_ROUTE, RC_QUOTA = 3, 4

_SECRETS = [re.compile(p, re.I) for p in (
    r"https?://\S+",
    r"gh[opsu]_\w+",
    r"github_pat_\w+",
    r"sk-ant-\S+",
    r"Bearer\s+\S+",
    r"token[\"']?\s*[=:]\s*[\"']?[^\s\"',}]+",
    r"[A-Za-z0-9+/=_-]{32,}",
)]
_LINE = re.compile(r"^(?P<name>\S.*?): (?P<target>.+?) - (?P<status>(?:✔|✘|⚠|!|✗|×).*|.*Needs authentication.*)$")
_REMOTE = re.compile(r"^https?://\S+(?: \((?:HTTP|SSE)\))?$")
_SKIP = ("Checking MCP server health", "No MCP servers configured")


def scrub(s):
    """s with tokens, URLs and long base64/hex runs replaced by [redacted], cut to 300 characters."""
    s = " ".join(str(s).split())
    for p in _SECRETS:
        s = p.sub("[redacted]", s)
    return s[:ERROR_MAX]


def _utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _item(name, kind, state, at, detail=None, error=None, account=None):
    i = {"name": name, "kind": kind, "state": state, "checked_at": at}
    if detail:
        i["detail"] = scrub(detail)[:200]
    if account:
        i["account"] = scrub(account)[:200]
    if error:
        i["last_error"] = scrub(error)
    return i


def _is_object(s):
    try:
        return isinstance(json.loads(s or ""), dict)
    except ValueError:
        return False


def _run(run, argv, timeout, env, json_on_error=False, **kw):
    """(stdout, None) or (None, why). json_on_error: a JSON object on stdout is an answer whatever the exit code
    (`claude auth status` exits 1 when it is signed out)."""
    try:
        p = run(argv, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout, **kw)
    except subprocess.TimeoutExpired:
        return None, "%s timed out after %d s" % (" ".join(argv[:3]), timeout)
    except OSError as e:
        return None, "%s did not start: %s" % (" ".join(argv[:3]), e)
    if p.returncode != 0 and not (json_on_error and _is_object(p.stdout)):
        return None, "%s exit %s: %s" % (" ".join(argv[:3]), p.returncode, p.stderr or p.stdout)
    return p.stdout or "", None


def claude_login(run, env, now):
    at = _utc(now)
    out, why = _run(run, ["claude", "auth", "status", "--json"], AUTH_TIMEOUT, env, json_on_error=True)
    if why:
        return _item("claude-login", "claude_login", "unknown", at, error=why)
    return login_item(out, now)


def login_item(out, now):
    """The claude-login item of what `claude auth status --json` printed."""
    at = _utc(now)
    try:
        d = json.loads(out)
    except ValueError:
        return _item("claude-login", "claude_login", "unknown", at, error="claude auth status: not JSON")
    if not isinstance(d, dict):
        return _item("claude-login", "claude_login", "unknown", at, error="claude auth status: not an object")
    who = d.get("email") if isinstance(d.get("email"), str) else None
    if d.get("loggedIn") is not True:
        return _item("claude-login", "claude_login", "expired", at, who, "not logged in", who)
    exp = d.get("loginExpiresAt")
    try:
        left = datetime.fromisoformat(str(exp).replace("Z", "+00:00")).timestamp() - now if exp else None
    except ValueError:
        left = None
    if left is not None and left <= 0:
        return _item("claude-login", "claude_login", "expired", at, who, "the login expired at %s" % exp, who)
    if left is not None and left <= EXPIRING_SEC:
        return _item("claude-login", "claude_login", "expiring", at, who, "the login expires at %s" % exp, who)
    return _item("claude-login", "claude_login", "connected", at, who, account=who)


def mcp_servers(run, env, now, remembered=(), **kw):
    """(items, warnings): the claude.ai connectors and remote MCP servers of `claude mcp list`. When it fails, the
    remembered items (name, kind, account) come back as unknown, so the hub's full replace keeps their rows."""
    at = _utc(now)
    out, why = _run(run, ["claude", "mcp", "list"], MCP_TIMEOUT, env, **kw)
    if why:
        return [_item(r["name"], r["kind"], "unknown", at, error="claude mcp list: %s" % why, account=r.get("account"))
                for r in remembered], ["claude mcp list: %s" % scrub(why)]
    items, unknown = [], 0
    for line in out.splitlines():
        line = line.strip()
        if not line or line.startswith(_SKIP):
            continue
        m = _LINE.match(line)
        if not m:
            unknown += 1
            continue
        name, target, status = m.group("name"), m.group("target"), m.group("status")
        if name.startswith("claude.ai "):
            kind = "claude_ai_connector"
        elif _REMOTE.match(target):
            kind = "mcp_server"
        else:
            continue  # a local stdio server: not OAuth
        if "Needs authentication" in status:
            items.append(_item(name, kind, "expired", at, error="needs authentication"))
        elif status.startswith("✔"):
            items.append(_item(name, kind, "connected", at))
        elif "Failed" in status or status.startswith(("✘", "✗", "×")):
            items.append(_item(name, kind, "failing", at, error=re.sub(r"^\W*", "", status)))
        else:
            items.append(_item(name, kind, "unknown", at, error=status))
    warnings = ["claude mcp list: unknown format in %d line(s); they were left out" % unknown] if unknown else []
    return items, warnings


def lane_items(env, lane, listed, now):
    """The items of the servers attached to this lane. listed: the rows of `claude mcp list` in the lane's folder,
    by name. A key server is asked here: Claude Code does not know it."""
    out = []
    for name, s in lane.items():
        auth, i = s["auth"], listed.get(name)
        if auth == "key":
            state, why = lane_mcp.key_state(env, name)
            i = _item(name, "mcp_server", state, _utc(now), error=why)
        elif i is None:
            i = _item(name, "mcp_server", "failing", _utc(now),
                      error="Claude Code does not know it: remove it and attach it again")
        elif i["state"] == "expired":
            auth = "login"
        out.append(dict(i, detail="lane %s: %s" % (auth, urlsplit(s["url"]).hostname)))
    return out


def github_logins(github):
    if not isinstance(github, dict):
        return []
    logins = [github.get("default")] + list((github.get("accounts") or {}).values())
    return sorted({x for x in logins if isinstance(x, str) and x})


def github_items(github, env, now, run):
    from opsctl.accounts import GitHub
    gh, at = GitHub(github, env, run=run), _utc(now)
    out = []
    for login in github_logins(github):
        err = gh.check(login)
        out.append(_item("github:%s" % login, "github", "failing" if err else "connected", at, login, err, login))
    return out


def planner_item(base, env, now, run):
    from opsctl import attachments
    state, why = attachments.access_state(base, attachments.creds(env, run))
    return _item(attachments.ROW, "device_credential", state, _utc(now), urlsplit(base).hostname, why)


def probe(github, env, now, run=subprocess.run, claude_env=None, remembered=(), lane=None, site=""):
    """(items, warnings) for this device: the hub's POST /connections items. claude_env (default env) is the env of
    the claude probes only: the agents' Claude credentials, never given to gh or the hub CLI. remembered: the last
    known connector/MCP items, re-emitted as unknown when `claude mcp list` fails. lane: the servers attached to this
    lane (lane_mcp.servers); they belong to no Claude account. site: the website's address when this device keeps an
    access token for it (attachments.access_site)."""
    cenv = env if claude_env is None else claude_env
    lane = lane or {}
    servers, warnings = mcp_servers(run, cenv, now, remembered)
    servers, listed = [i for i in servers if i["name"] not in lane], {}
    if any(s["auth"] != "key" for s in lane.values()):
        rows, more = mcp_servers(run, cenv, now, [{"name": n, "kind": "mcp_server"} for n in lane], cwd=lane_mcp.folder(env))
        listed, warnings = {i["name"]: i for i in rows}, warnings + more
    login = claude_login(run, cenv, now)
    if login.get("account"):
        for s in servers:
            s["account"] = login["account"]
    items = [login] + servers + lane_items(env, lane, listed, now) + github_items(github, env, now, run)
    if site:
        items.append(planner_item(site, env, now, run))
    kept = [i for i in items if scrub(i["name"]) == i["name"]]
    if len(kept) < len(items):
        warnings.append("%d item(s) left out: the name looks like a token" % (len(items) - len(kept)))
    return kept, warnings


_MCP_KINDS = ("claude_ai_connector", "mcp_server")


def load_remembered(path):
    """The items saved by save_remembered; [] when the file is missing or unusable."""
    try:
        with open(path) as f:
            d = json.load(f)
        return [{k: r[k] for k in ("name", "kind", "account") if isinstance(r.get(k), str)}
                for r in d if isinstance(r, dict) and isinstance(r.get("name"), str) and r.get("kind") in _MCP_KINDS]
    except (OSError, ValueError, TypeError):
        return []


def save_remembered(path, items):
    """Atomically keep the name, kind and account of the connector/MCP items; best effort."""
    keep = [{k: i[k] for k in ("name", "kind", "account") if k in i} for i in items if i["kind"] in _MCP_KINDS]
    try:
        with open(path + ".tmp", "w") as f:
            json.dump(keep, f)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def report(hub, items, command_id=None):
    """(rc, why): 0 sent, RC_NO_ROUTE (hub before v3.66), RC_QUOTA (503 d1_quota) or 1 another failure."""
    from opsctl.hub import HubError
    try:
        hub.report_connections(items, command_id)
    except HubError as e:
        known = [i for i in items if i["kind"] != "device_credential"]
        if e.status == 400 and len(known) < len(items):  # a hub before v3.110 refuses the whole list for that kind
            return report(hub, known, command_id)
        if e.status == 404:
            return RC_NO_ROUTE, "the hub has no /connections route"
        return (RC_QUOTA, "hub D1 daily read limit") if e.quota else (1, scrub(e))
    return 0, None


def parser():
    p = argparse.ArgumentParser(prog="opsctl connections", description=__doc__.split("\n")[0],
                                epilog="`opsctl connections key NAME` takes the key of an MCP server attached to this lane.")
    p.add_argument("--json", action="store_true", help="print the list as JSON")
    p.add_argument("--report", action="store_true", help="post the list to the hub (the listener runs this hourly)")
    p.add_argument("--command", help="with --report: the hub connections command this run answers")
    return p


def main(argv, github=None, env=None, now=None, run=subprocess.run, out=None, err=None, hub=None, token=None):
    """token: the CLAUDE_CODE_OAUTH_TOKEN opsctl took from its env (opsctl/cli.py), for the claude probes only."""
    from opsctl import attachments, claude
    from opsctl.checks import connections_file
    from opsctl.settings import write_atomic
    out, err = out or sys.stdout, err or sys.stderr
    env = dict(os.environ if env is None else env)
    if argv[:1] == ["key"]:
        return lane_mcp.set_key(argv[1:], env, out, err, run, hub)
    a = parser().parse_args(argv)
    token = env.pop("CLAUDE_CODE_OAUTH_TOKEN", None) or token
    conf = None
    if github is None:
        from opsctl import settings
        try:
            conf = settings.load(env)
            github = conf["github"]
        except settings.SettingsError as e:
            err.write("opsctl connections: %s\n" % e)
            return 1
    state_dir = env.get("OPSCTL_STATE_DIR")
    cache = os.path.join(state_dir, "connections-mcp.json") if a.report and state_dir else None
    items, warnings = probe(github, env, time.time() if now is None else now, run=run,
                            claude_env=claude.with_oauth_token(env, token=token),
                            remembered=load_remembered(cache) if cache else (), lane=lane_mcp.servers(env),
                            site=attachments.access_site(env, conf))
    if cache:
        save_remembered(cache, items)
        write_atomic(connections_file(state_dir), json.dumps(items) + "\n")
    for w in warnings:
        err.write("opsctl connections: %s\n" % w)
    if a.json:
        out.write(json.dumps(items, indent=2, ensure_ascii=False) + "\n")
    else:
        for i in items:
            out.write("%-34s %-20s %-10s %s\n" % (i["name"], i["kind"], i["state"],
                                                   " ".join(x for x in (i.get("detail"), i.get("last_error")) if x)))
    if not a.report:
        return 0
    if hub is None:
        from opsctl import config
        from opsctl.hub import CliHub
        hub = CliHub(cli=config.hub_cli(env), env=env)
    rc, why = report(hub, items, a.command)
    if rc:
        err.write("opsctl connections: report not sent (%s)\n" % why)
    _report_personal_agents(run, env, err)
    return rc


def _report_personal_agents(run, env, err):
    """Best effort: `ops-pc connections --report` refreshes this OS user's personal-agent rows (source ops-pc)."""
    import shutil
    if not shutil.which("ops-pc", path=env.get("PATH")):
        return
    _, why = _run(run, ["ops-pc", "connections", "--report"], PC_TIMEOUT, env)
    if why:
        err.write("opsctl connections: personal agents not reported (%s)\n" % scrub(why))
