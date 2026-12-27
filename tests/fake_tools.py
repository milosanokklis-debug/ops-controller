"""Fake PC tools for the per-user setup tests: git, gh, claude, npm, secret-tool, systemctl, loginctl, ops-hub, uv.

make_bin(dir) writes one script per tool (this file, run by name). Every call is logged to $FAKE_LOG as a JSON line
[tool, user, args...]. State lives in $HOME/.fake (so two temp HOMEs are two users):
  gh_user       the gh active login (absent: not logged in)
  claude_token  the keychain's Claude token (absent: none stored)
  enabled       systemd --user units enabled, one per line
  linger        "yes" once enable-linger ran
  head          git's HEAD sha (default SHA); head_time its commit time (default: now)
  mainpid       opsctl-listen's MainPID (default 4242); a start writes listener-rev.json with it and head
  active_enter_mono  opsctl-listen's ActiveEnterTimestampMonotonic (default empty: unknown)
Hub jobs for `ops-hub call GET ...` come from $FAKE_JOBS (a JSON file), default [].
"""
import hashlib
import json
import os
import sys
import time

TOOLS = ("git", "gh", "claude", "npm", "secret-tool", "systemctl", "loginctl", "ops-hub", "uv")
SHA = "1" * 40
LIGHTPANDA = b"#!/bin/sh\necho 1.0.11\n"  # what the fake release holds: not the recorded SHA-256
CHANGING = (("git", "clone"), ("gh", "repo"), ("gh", "release"), ("npm",), ("claude", "plugin", "install"),
            ("claude", "plugin", "marketplace", "add"), ("claude", "plugin", "marketplace", "update"),
            ("claude", "plugin", "marketplace", "remove"),
            ("claude", "plugin", "update"), ("claude", "plugin", "enable"),
            ("setup.sh",), ("ops-hub", "keygen"), ("ops-hub", "set-device"), ("systemctl", "daemon-reload"),
            ("systemctl", "enable"), ("systemctl", "try-restart"), ("loginctl", "enable-linger"), ("uv", "tool", "install"))


def make_bin(d):
    os.makedirs(d, exist_ok=True)
    for t in TOOLS:
        p = os.path.join(d, t)
        with open(p, "w") as f:
            f.write("#!%s\nimport sys\nsys.path.insert(0, %r)\nimport fake_tools\nfake_tools.main(%r)\n"
                    % (sys.executable, os.path.dirname(os.path.abspath(__file__)), t))
        os.chmod(p, 0o755)
    make_cli(d, "agent-browser", "agent-browser 0.45.1")
    make_cli(d, "lightpanda", "1.0.11")
    return d


def make_old_kit(d):
    """The folder of the old setup: a plugin marketplace and a setup.sh (logs its run if anything calls it)."""
    os.makedirs(os.path.join(d, ".claude-plugin"), exist_ok=True)
    with open(os.path.join(d, ".claude-plugin", "marketplace.json"), "w") as f:
        f.write("{}\n")
    with open(os.path.join(d, "setup.sh"), "w") as f:
        f.write("#!/bin/sh\nprintf '[\"setup.sh\", \"%s\"]\\n' \"$USER\" >> \"$FAKE_LOG\"\n")
    os.chmod(os.path.join(d, "setup.sh"), 0o755)
    return d


def make_clone(d):
    os.makedirs(os.path.join(d, ".git"), exist_ok=True)
    return d


def calls(log):
    if not os.path.exists(log):
        return []
    with open(log) as f:
        return [json.loads(line) for line in f if line.strip()]


def changing(cs):
    """The calls that would change something (the rest only read)."""
    out = []
    for c in cs:
        argv = [c[0]] + [a for a in c[2:] if a not in ("--user", "-C") and not a.startswith("/")]
        if any(argv[:len(k)] == list(k) for k in CHANGING):
            out.append(c)
    return out


def _state(name):
    return os.path.join(os.environ["HOME"], ".fake", name)


def _read(name):
    try:
        with open(_state(name)) as f:
            return f.read().strip()
    except FileNotFoundError:
        return None


def _write(name, text):
    os.makedirs(os.path.dirname(_state(name)), exist_ok=True)
    with open(_state(name), "w") as f:
        f.write(text)


def main(tool):
    args = sys.argv[1:]
    with open(os.environ["FAKE_LOG"], "a") as f:
        f.write(json.dumps([tool, os.environ.get("USER")] + args) + "\n")
    sys.exit(globals()["_" + tool.replace("-", "_")](args) or 0)


def _git(a):
    if a[:1] == ["clone"]:
        make_clone(a[-1])
    elif "rev-parse" in a:
        print(_read("head") or SHA)
    elif "log" in a:
        print(_read("head_time") or int(time.time()))


def _gh(a):
    if a[:2] == ["repo", "clone"]:
        make_clone(a[3])
    elif a[:2] == ["config", "get"]:
        print(_read("gh_user") or "")
    elif a[:2] == ["auth", "token"]:
        if not _read("gh_user"):
            return 1
        print("gho_FAKE")
    elif a[:2] == ["release", "download"] and "lightpanda-io/browser" in a:
        if _read("lightpanda_release") == "gone":
            return 1
        with open(os.path.join(a[a.index("-D") + 1], a[a.index("-p") + 1]), "wb") as f:
            f.write(LIGHTPANDA)


MARKETPLACES = {"addyosmani/agent-skills": "addy-agent-skills", "Nutlope/hallmark": "hallmark",
                "0xdesign/design-plugin": "design-plugins"}
KIT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # this checkout: agent-kit's home
CODE_KIT = ("agent-skills@addy-agent-skills", "kit-core@agent-kit", "kit-code@agent-kit")
DESIGN_KIT = ("kit-design@agent-kit", "hallmark@hallmark", "design-and-refine@design-plugins", "taste-skill@agent-kit",
              "vercel-react-skills@agent-kit")
KIT = CODE_KIT + DESIGN_KIT
PULLS_IN = {"kit-code@agent-kit": CODE_KIT,
            "kit-design@agent-kit": ("kit-design@agent-kit", "kit-core@agent-kit", "agent-skills@addy-agent-skills",
                                     "hallmark@hallmark", "design-and-refine@design-plugins", "taste-skill@agent-kit")}


def github(repo):
    return {"source": "github", "repo": repo}


def directory(path):
    return {"source": "directory", "path": path}


ALL_SOURCES = dict({n: github(r) for r, n in MARKETPLACES.items()}, **{"agent-kit": directory(KIT_ROOT)})


def _known_path(home=None):
    return os.path.join(home or os.environ["HOME"], ".claude", "plugins", "known_marketplaces.json")


def known(home=None):
    """name -> source dict, as Claude Code keeps them in ~/.claude/plugins/known_marketplaces.json."""
    try:
        with open(_known_path(home)) as f:
            return {k: v["source"] for k, v in json.load(f).items()}
    except FileNotFoundError:
        return {}


def set_markets(home, sources, settings=True):
    """Write ~/.claude/plugins/known_marketplaces.json and (settings) the user settings' extraKnownMarketplaces, as
    `claude plugin marketplace add --scope user` leaves them."""
    p = _known_path(home)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        json.dump({k: {"source": v, "installLocation": v.get("path") or "/cache/" + k} for k, v in sources.items()}, f)
    if not settings:
        return
    sp = os.path.join(home, ".claude", "settings.json")
    try:
        with open(sp) as f:
            d = json.load(f)
    except FileNotFoundError:
        d = {}
    d["extraKnownMarketplaces"] = {k: {"source": v} for k, v in sources.items()}
    with open(sp, "w") as f:
        json.dump(d, f, indent=2)


def _kit_version(sources, plugin):
    """A local kit plugin's version in the agent-kit directory source (what an install or update caches)."""
    name, _, market = plugin.partition("@")
    src = sources.get(market) or {}
    try:
        with open(os.path.join(src.get("path", ""), "plugins", name, ".claude-plugin", "plugin.json")) as f:
            return json.load(f)["version"]
    except (OSError, ValueError, KeyError):
        return "1.0.0"


def _claude(a):
    """`claude plugin ...` against the fake home: $HOME/.fake/plugins.json (user-scope [{id, scope, enabled,
    version}]), the marketplaces in ~/.claude/plugins/known_marketplaces.json (set_markets), marketplace_add_fails
    (sources, one per line, whose `marketplace add` exits 1; "*" = every source), marketplace_list_fails (any content:
    `marketplace list` exits 1). As the real CLI: `marketplace add` of a known name repoints it (logged in
    marketplace_repointed), and installing an installed plugin is a no-op (exit 0)."""
    if a[:2] == ["mcp", "list"]:  # $HOME/.fake/mcp_list, default: the Figma connector signed in
        out = _read("mcp_list")
        print(out if out is not None else "claude.ai Figma: https://mcp.figma.com/mcp - \u2714 Connected")
        return 0
    if a[:1] != ["plugin"]:
        return 0
    plugins = json.loads(_read("plugins.json") or "[]")
    markets = known()
    if a[1:3] == ["list", "--json"]:
        print(json.dumps(plugins))
    elif a[1:4] == ["marketplace", "list", "--json"]:
        if _read("marketplace_list_fails") is not None:
            return 1
        print(json.dumps([dict(v, name=k) for k, v in markets.items()]))
    elif a[1:3] == ["marketplace", "add"]:
        fails = (_read("marketplace_add_fails") or "").split()
        if a[3] in fails or "*" in fails:
            sys.stderr.write("git clone failed: repository not found\n")
            return 1
        if a[3] in MARKETPLACES:
            name, src = MARKETPLACES[a[3]], github(a[3])
        else:
            with open(os.path.join(a[3], ".claude-plugin", "marketplace.json")) as f:
                name, src = json.load(f)["name"], directory(a[3])
        if name in markets:
            _write("marketplace_repointed", name)
        set_markets(os.environ["HOME"], dict(markets, **{name: src}))
    elif a[1:3] == ["marketplace", "remove"]:
        if a[3] not in markets:
            return 1
        set_markets(os.environ["HOME"], {k: v for k, v in markets.items() if k != a[3]})
    elif a[1:3] == ["marketplace", "update"]:
        return 0 if a[3] in markets else 1
    elif a[1:2] == ["install"] and a[3:] == ["--scope", "user"] and a[2] in KIT:
        if not set(ALL_SOURCES) <= set(markets):
            return 1
        have = {p["id"] for p in plugins if p.get("scope") == "user"}
        if a[2] in have:
            print("already installed")
            return 0
        want = PULLS_IN.get(a[2], (a[2],))  # kit-code and kit-design pull in their dependencies
        plugins += [{"id": p, "scope": "user", "enabled": True, "version": _kit_version(markets, p)}
                    for p in want if p not in have]
        _write("plugins.json", json.dumps(plugins))
    elif a[1:2] == ["update"] and a[3:] == ["--scope", "user"]:
        for p in plugins:
            if p["id"] == a[2] and p.get("scope") == "user":
                p["version"] = _kit_version(markets, a[2])
        _write("plugins.json", json.dumps(plugins))
    elif a[1:2] == ["enable"] and a[3:] == ["--scope", "user"]:
        for p in plugins:
            if p["id"] == a[2]:
                p["enabled"] = True
        _write("plugins.json", json.dumps(plugins))
    else:
        return 2
    return 0


def make_cli(d, name, version_line):
    """A CLI in d whose --version prints version_line."""
    p = os.path.join(d, name)
    with open(p, "w") as f:
        f.write("#!/bin/sh\necho %s\n" % version_line)
    os.chmod(p, 0o755)


def _uv(a):
    """`uv tool install [--force] <pkg>==<version>` puts the tool's CLI next to the fakes (semgrep prints its version)."""
    if a[:2] != ["tool", "install"]:
        return 2
    pkg, _, ver = a[-1].partition("==")
    d = os.path.dirname(os.path.abspath(sys.argv[0]))
    if pkg == "semgrep":
        make_cli(d, "semgrep", ver)
    else:
        return 2


def _npm(a):
    """`npm install --ignore-scripts --prefix <dir> <CodeGraph>@<version>` puts a fake CodeGraph under <dir>; every
    other npm command does nothing."""
    pkg, _, ver = a[-1].rpartition("@")
    if pkg != "@colbymchenry/codegraph":
        return 0
    if _read("npm_fails"):
        return 1
    d = os.path.join(a[a.index("--prefix") + 1], "node_modules", ".bin")
    os.makedirs(d, exist_ok=True)
    make_cli(d, "codegraph", ver)


def _secret_tool(a):
    tok = _read("claude_token")
    if a[:1] == ["lookup"] and tok:
        print(tok)
        return 0
    return 1


def _systemctl(a):
    a = [x for x in a if x != "--user"]
    on = (_read("enabled") or "").split()
    if a[:1] == ["is-enabled"]:
        print("enabled" if a[1] in on else "disabled")
        return 0 if a[1] in on else 1
    stopped = (_read("stopped") or "").split()
    if a[:1] == ["is-active"]:
        up = a[1] in on and a[1] not in stopped
        print("active" if up else "inactive")
        return 0 if up else 3
    if a[:1] == ["stop"] and _read("stop_fails"):
        return 1
    if a[:1] == ["try-restart"] and _read("restart_fails"):
        return 1
    if a[:1] == ["stop"]:
        _write("stopped", " ".join(sorted(set(stopped) | set(a[1:]))))
    if a[:1] in (["start"], ["try-restart"], ["restart"]):
        _write("stopped", " ".join(sorted(set(stopped) - set(a[1:]))))
    if a[:1] == ["enable"]:
        _write("enabled", " ".join(sorted(set(on) | {x for x in a[1:] if not x.startswith("-")})))
    if a[:3] == ["show", "-p", "MainPID"]:
        print(_read("mainpid") or "4242")
    elif a[:3] == ["show", "-p", "ActiveEnterTimestampMonotonic"]:
        print(_read("active_enter_mono") or "")
    elif LISTEN in a[1:] and (a[:1] in (["start"], ["try-restart"], ["restart"]) or a[:2] == ["enable", "--now"]):
        _listener_started()


LISTEN = "opsctl-listen.service"


def _listener_started():
    """What a real listener does when it starts: record its pid and HEAD (opsctl/revision.py)."""
    home = os.environ["HOME"]
    d = os.environ.get("OPSCTL_STATE_DIR") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.join(home, ".local", "state"), "opsctl")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "listener-rev.json"), "w") as f:
        json.dump({"pid": int(_read("mainpid") or "4242"), "sha": _read("head") or SHA, "here": None,
                   "started_at": None}, f)


def _loginctl(a):
    if a[:1] == ["show-user"]:
        print(_read("linger") or "no")
    elif a[:1] == ["enable-linger"]:
        _write("linger", "yes")


def _ops_hub(a):
    cfg = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.environ["HOME"], ".config"), "ops-hub")
    if a[:1] == ["keygen"]:
        key = os.path.join(cfg, "device-key")
        if os.path.exists(key):
            sys.stderr.write("ops-hub: a device key already exists; pass --force to replace it\n")
            return 1
        os.makedirs(cfg, exist_ok=True)
        fd = os.open(key, os.O_WRONLY | os.O_CREAT, 0o600)
        os.write(fd, b"FAKE-PRIVATE-KEY" + (b" store=" + os.environ["OPS_HUB_KEY_STORE"].encode()
                                            if os.environ.get("OPS_HUB_KEY_STORE") else b""))
        os.close(fd)
        print("public key: PUB" + hashlib.sha256(os.environ["HOME"].encode()).hexdigest()[:16])
        print("private key stored in: " + key)
        return 0
    if a[:1] == ["call"]:
        jobs = []
        if os.environ.get("FAKE_JOBS"):
            with open(os.environ["FAKE_JOBS"]) as f:
                jobs = json.load(f)
        sys.stderr.write("200 OK\n")
        sys.stdout.write(json.dumps(jobs))
        return 0
    return 2
