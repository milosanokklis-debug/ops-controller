"""Stubs for the setup.sh tests: every outside tool the script calls, on a PATH with no real tool on it.

make(tmp) builds tmp/bin (one stub per tool, this file run by name), tmp/sys (symlinks to plain system tools only)
and returns an env with a temp HOME. Every stub call is logged to $FAKE_LOG as a JSON line [tool, cwd, args...]
(argv only: what a tool reads on stdin is never logged). Stub state lives in $FAKE_DIR (outside HOME), except what
the real tool writes under HOME (~/.claude.json, clones, the Canvas session, mailboxes, ops-qol-agents files).
Knobs, as files in $FAKE_DIR:
  keyring       "hang" (secret-tool sleeps), "fail" (no Secret Service, exits 1 at once); absent: a working keyring
  fail.json     list of argv prefixes that exit 1, e.g. [["gh", "repo", "clone"]]
  hidden.json   repos (OWNER/NAME) the gh account can't see
  token         what `claude setup-token` prints (default TOKEN_TEXT)
  env_example   the personal-planner .env.example a clone gets (default ENV_EXAMPLE)
  units.json    the enabled units, user and system alike (default: the PC's SYSTEM_UNITS)
Stubs read stdin one byte at a time, so each one takes only its own line.
The Cloudflare API is not a PATH tool: tests/setup/cfstub.py serves it, and make() points the script at a dead
local port so nothing can reach the live API.
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SCRIPT = os.path.join(ROOT, "setup.sh")
TOOLS = ("git", "gh", "node", "npm", "npx", "docker", "secret-tool", "claude", "loginctl", "systemctl", "curl",
         "xdg-open", "ops-hub")
SYS = ("bash", "sh", "env", "cat", "grep", "sed", "mkdir", "chmod", "stat", "date", "head", "tail", "cut", "tr",
       "uname", "mktemp", "mv", "rm", "cp", "touch", "timeout", "dirname", "basename", "ls", "wc", "sort", "id",
       "printf", "awk", "sleep", "true", "false", "test", "[", "tee", "paste", "readlink", "realpath", "sha256sum",
       "od", "openssl", "xargs", "cmp", "base64", "kill", "uniq", "comm", "find", "ln")
SYSTEM_UNITS = ["containerd.service", "cloudflared.service", "docker.service"]
TOKEN_TEXT = "sk-ant-oat01-SENTINELclaude" + "x" * 80
PUBKEY = "PUBKEY-FAKE-0001"
SHA = "1" * 40
OWNER = "milosanokklis-debug"
ENV_EXAMPLE = """# Copy to .env and fill in. Never commit .env.
# DATABASE_PATH=
APP_URL=
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
# Optional: Google Docs import only.
GOOGLE_PICKER_API_KEY=
# Generate with: openssl rand -base64 32.
TOKEN_ENCRYPTION_KEY=
ALLOWED_EMAILS=
# Optional: planner assistant only
ANTHROPIC_API_KEY=
"""
# Read-only calls; every other logged call changes something.
READONLY = (("git", "config", "--global", "--get"), ("git", "config", "--global", "--get-all"), ("git", "rev-parse"),
            ("gh", "auth", "status"), ("gh", "repo", "view"), ("secret-tool", "lookup"), ("systemctl", "is-enabled"),
            ("systemctl", "is-active"), ("loginctl", "show-user"), ("docker", "ps"), ("docker", "inspect"),
            ("npx", "wrangler", "whoami"), ("opsctl", "status"), ("ops-pc", "device", "show"),
            ("ops-pc", "concierge", "status"), ("node", "--version"), ("claude", "--version"), ("xdg-open",))
WRITE_FLAGS = ("--method", "-X", "--request", "-f", "-F", "--field", "--raw-field", "--input", "-d", "--data",
               "--data-binary", "-T", "--upload-file")


def make(tmp, user="tester"):
    bindir, sysdir, fake, home = (os.path.join(tmp, n) for n in ("bin", "sys", "fake", "home"))
    for d in (bindir, sysdir, fake, home):
        os.makedirs(d, exist_ok=True)
    for t in TOOLS:
        _shim(os.path.join(bindir, t), t)
    for t in SYS:
        p = shutil.which(t)
        if p and not os.path.exists(os.path.join(sysdir, t)):
            os.symlink(p, os.path.join(sysdir, t))
    if not os.path.exists(os.path.join(sysdir, "python3")):
        os.symlink(sys.executable, os.path.join(sysdir, "python3"))
    if not os.path.exists(os.path.join(fake, "units.json")):
        _save(fake, "units.json", SYSTEM_UNITS)
    return {"HOME": home, "USER": user, "LOGNAME": user, "PATH": bindir + os.pathsep + sysdir, "LANG": "C.UTF-8",
            "FAKE_DIR": fake, "FAKE_LOG": os.path.join(tmp, "calls.jsonl"), "TERM": "dumb",
            "OPS_SETUP_CF_API": "http://127.0.0.1:9/client/v4", "OPS_SETUP_KEYRING_TIMEOUT": "2"}


def run(env, *args, stdin="", script=SCRIPT, timeout=120, cwd=None):
    """Run setup.sh under env with no terminal; stdin is what the owner would type."""
    return subprocess.run(["bash", script] + list(args), env=env, capture_output=True, text=True, timeout=timeout,
                          input=stdin, cwd=cwd or env["HOME"], start_new_session=True)


def _shim(path, tool):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("#!%s\nimport sys\nsys.path.insert(0, %r)\nimport fakes\nfakes.main(%r)\n" % (sys.executable, HERE, tool))
    os.chmod(path, 0o755)


def calls(env):
    log = env["FAKE_LOG"]
    if not os.path.exists(log):
        return []
    with open(log) as f:
        return [json.loads(line) for line in f if line.strip()]


def argv(c):
    """A logged call as [tool, args...] without -C <dir> and --user."""
    out, a, skip = [c[0]], c[2:], False
    for x in a:
        if skip:
            skip = False
            continue
        if x == "-C":
            skip = True
            continue
        if x != "--user":
            out.append(x)
    return out


def changing(cs):
    out = []
    for c in cs:
        a = argv(c)
        if any(a[:len(k)] == list(k) for k in READONLY):
            continue
        if (a[:2] == ["gh", "api"] or a[:1] == ["curl"]) and not any(
                x in WRITE_FLAGS or x.split("=", 1)[0] in WRITE_FLAGS for x in a):
            continue  # a plain GET
        out.append(c)
    return out


def tree(home):
    """Every path under home with its size, mtime and mode."""
    out = {}
    for root, dirs, files in os.walk(home):
        for n in dirs + files:
            p = os.path.join(root, n)
            st = os.lstat(p)
            out[os.path.relpath(p, home)] = (st.st_size, st.st_mtime_ns, st.st_mode)
    return out


def set_knob(env, name, value):
    with open(os.path.join(env["FAKE_DIR"], name), "w") as f:
        f.write(value if isinstance(value, str) else json.dumps(value))


def keychain(env):
    return _load(env["FAKE_DIR"], "keychain.json", {})


def wrangler_secrets(env):
    return _load(env["FAKE_DIR"], "wrangler_secrets.json", {})


def hub_settings(env):
    """The hub's D1 kv 'settings' row as a dict ({} when absent)."""
    import sqlite3
    path = os.path.join(env["FAKE_DIR"], "d1.sqlite")
    if not os.path.exists(path):
        return json.loads(_load(env["FAKE_DIR"], "d1_kv.json", {}).get("settings", "{}"))
    row = sqlite3.connect(path).execute("SELECT value FROM kv WHERE key='settings'").fetchone()
    return json.loads(row[0]) if row else {}


def hooks(env):
    return _load(env["FAKE_DIR"], "hooks.json", {})


def state_text(env):
    try:
        with open(os.path.join(env["HOME"], ".config", "ops", "setup.state")) as f:
            return f.read()
    except FileNotFoundError:
        return ""


def state(env):
    return dict(ln.split("=", 1) for ln in state_text(env).splitlines() if "=" in ln)


def leak_texts(env, proc_outputs):
    """Everything that must never hold a secret: the outputs given, the call log and the state file."""
    texts = list(proc_outputs)
    if os.path.exists(env["FAKE_LOG"]):
        with open(env["FAKE_LOG"]) as f:
            texts.append(f.read())
    texts.append(state_text(env))
    return texts


def host():
    import re
    return re.sub(r"[^a-z0-9-]+", "-", socket.gethostname().split(".")[0].lower()).strip("-") or "device"


def code(env, *p):
    return os.path.join(env["HOME"], "code", *p)


def mode(path):
    return os.stat(path).st_mode & 0o777


# ---- the stubs ----------------------------------------------------------------------------------------------------

def _load(d, name, default):
    try:
        with open(os.path.join(d, name)) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return default


def _save(d, name, value):
    with open(os.path.join(d, name), "w") as f:
        json.dump(value, f)


def _knob(d, name):
    try:
        with open(os.path.join(d, name)) as f:
            return f.read().strip()
    except FileNotFoundError:
        return ""


def _line():
    b = b""
    while True:
        c = os.read(0, 1)
        if not c or c == b"\n":
            return b.decode()
        b += c


def _all_stdin():
    b = b""
    while True:
        c = os.read(0, 65536)
        if not c:
            return b.decode()
        b += c


def main(tool):
    args = sys.argv[1:]
    with open(os.environ["FAKE_LOG"], "a") as f:
        f.write(json.dumps([tool, os.getcwd()] + args) + "\n")
    d = os.environ["FAKE_DIR"]
    a = argv([tool, ""] + args)
    for k in _load(d, "fail.json", []):
        if a[:len(k)] == k:
            sys.stderr.write("%s: failed (fake)\n" % tool)
            sys.exit(1)
    fn = globals().get("_" + tool.replace("-", "_"))
    sys.exit((fn(a[1:], d) if fn else 0) or 0)


def _home(*p):
    return os.path.join(os.environ["HOME"], *p)


def _git(a, d):
    conf = _load(d, "gitconfig.json", {})
    if a[:3] == ["config", "--global", "--get"] or a[:3] == ["config", "--global", "--get-all"]:
        if a[3] in conf:
            print(conf[a[3]])
            return 0
        return 1
    if a[:2] == ["config", "--global"] and len(a) == 4:
        conf[a[2]] = a[3]
        _save(d, "gitconfig.json", conf)
    elif a[:1] == ["rev-parse"]:
        print(SHA)
    elif a[:2] in (["config", "--get"], ["remote", "set-url"]):  # a clone's origin lives in .git/origin_url here
        cwd = sys.argv[sys.argv.index("-C") + 1] if "-C" in sys.argv else os.getcwd()
        f = os.path.join(cwd, ".git", "origin_url")
        if a[0] == "remote":
            with open(f, "w") as fh:
                fh.write(a[3] + "\n")
        elif a[2] == "remote.origin.url" and os.path.exists(f):
            with open(f) as fh:
                print(fh.read().strip())
        else:
            return 1


def _make_repo(name, dest):
    os.makedirs(os.path.join(dest, ".git"), exist_ok=True)
    scripts = {"ops-controller": {"install.sh": name + "-install", "bin/opsctl": "opsctl"},
               "ops-qol-agents": {"install.sh": name + "-install", "bin/ops-pc": "ops-pc"},
               "ops-hub": {"scripts/install-backup-timer.sh": "ops-hub-backup-install"}}.get(name, {})
    for s, tool in scripts.items():
        _shim(os.path.join(dest, s), tool)
    if name == "personal-planner":
        ex = _knob(os.environ["FAKE_DIR"], "env_example") or ENV_EXAMPLE
        with open(os.path.join(dest, ".env.example"), "w") as f:
            f.write(ex if ex.endswith("\n") else ex + "\n")


def _gh(a, d):
    if a[:2] == ["auth", "status"]:
        return 0 if os.path.exists(os.path.join(d, "gh_user")) else 1
    if a[:2] == ["auth", "login"]:
        open(os.path.join(d, "gh_user"), "w").close()
    elif a[:2] == ["auth", "setup-git"]:
        conf = _load(d, "gitconfig.json", {})
        conf["credential.https://github.com.helper"] = "!gh auth git-credential"
        _save(d, "gitconfig.json", conf)
    elif a[:2] == ["repo", "view"]:
        return 1 if a[2] in _load(d, "hidden.json", []) else 0
    elif a[:2] == ["repo", "clone"]:
        if a[2] in _load(d, "hidden.json", []):
            return 1
        _make_repo(a[2].split("/")[-1], a[3])
    elif a[:1] == ["api"]:
        path = a[1]
        hs = _load(d, "hooks.json", {})
        if path.startswith("repos/") and path.endswith("/hooks"):
            repo = path[len("repos/"):-len("/hooks")]
            if "--method" in a and a[a.index("--method") + 1] == "POST":
                body = json.loads(_all_stdin())
                body["id"] = len(hs.get(repo, [])) + 1
                hs.setdefault(repo, []).append(body)
                _save(d, "hooks.json", hs)
                print(json.dumps({"id": body["id"]}))
            else:
                print(json.dumps([{"id": h["id"], "config": {"url": h["config"]["url"]}} for h in hs.get(repo, [])]))


def _claude(a, d):
    if a[:2] == ["auth", "login"]:
        with open(_home(".claude.json"), "w") as f:
            json.dump({"oauthAccount": {"emailAddress": "tester@example.com"}}, f)
    elif a[:1] == ["setup-token"]:
        print("Your OAuth token (valid for 1 year):\n\n%s\n" % (_knob(d, "token") or TOKEN_TEXT))
    elif a[:1] == ["--version"]:
        print("2.0.0 (Claude Code)")


def _secret_tool(a, d):
    k = _knob(d, "keyring")
    if k == "hang":
        time.sleep(60)
        return 1
    if k == "fail":
        sys.stderr.write("secret-tool: Failed to activate service 'org.freedesktop.secrets': timed out\n")
        return 1
    kc = _load(d, "keychain.json", {})
    attrs = []
    skip = False
    for x in a[1:]:
        if skip:
            skip = False
            continue
        if x == "--label":
            skip = True
            continue
        if not x.startswith("--label="):
            attrs.append(x)
    key = "/".join(attrs)
    if a[:1] == ["lookup"]:
        if key in kc:
            sys.stdout.write(kc[key])
            return 0
        return 1
    if a[:1] == ["store"]:
        kc[key] = _all_stdin().rstrip("\n")
        _save(d, "keychain.json", kc)
    elif a[:1] == ["clear"]:
        kc.pop(key, None)
        _save(d, "keychain.json", kc)


def _npm(a, d):
    if a[:1] in (["install"], ["ci"]):
        os.makedirs("node_modules", exist_ok=True)


def _npx(a, d):
    if a[:1] != ["wrangler"]:
        return 0
    a = a[1:]
    if a[:1] == ["whoami"]:
        return 0 if os.path.exists(os.path.join(d, "wrangler_user")) else 1
    if a[:1] == ["login"]:
        open(os.path.join(d, "wrangler_user"), "w").close()
    elif a[:2] == ["secret", "put"]:
        s = _load(d, "wrangler_secrets.json", {})
        s[a[2]] = _all_stdin().strip()
        _save(d, "wrangler_secrets.json", s)
    elif a[:2] == ["d1", "execute"] and "--command" in a:
        return _d1_execute(a[a.index("--command") + 1], d)
    elif a[:2] == ["d1", "export"] and "--output" in a:
        with open(a[a.index("--output") + 1], "w") as f:
            f.write("-- fake dump\n")


def _d1_execute(sql, d):
    """The hub's D1 kv table, run for real in sqlite3: the stub executes the SQL setup.sh sends."""
    import sqlite3
    db = sqlite3.connect(os.path.join(d, "d1.sqlite"))
    db.execute("CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    pre = _load(d, "d1_kv.json", {})   # a test's preset rows
    for k, v in pre.items():
        db.execute("INSERT OR REPLACE INTO kv VALUES (?, ?)", (k, v))
    os.remove(os.path.join(d, "d1_kv.json")) if pre else None
    try:
        cur = db.execute(sql)
        rows = [{c[0]: v for c, v in zip(cur.description, r)} for r in cur.fetchall()] if cur.description else []
        db.commit()
    except sqlite3.Error as e:
        sys.stderr.write("fake d1: %s\n" % e)
        return 1
    print(json.dumps([{"results": rows, "success": True}]))
    return 0


def _docker(a, d):
    names = _load(d, "containers.json", [])
    if a[:1] == ["ps"]:
        print("\n".join(names))
    elif a[:1] == ["inspect"]:
        if a[-1] not in names:
            return 1
        print("sha256:" + "a" * 64)
    elif a[:1] == ["run"] and "--name" in a:
        names.append(a[a.index("--name") + 1])
        _save(d, "containers.json", names)
    elif a[:2] == ["compose", "up"]:
        if "personal-planner-planner-1" not in names:
            names.append("personal-planner-planner-1")
            _save(d, "containers.json", names)


# `curl -w %{http_code}` answers from a table (knob http.json: URL part -> code, overriding the defaults): the concierge
# answers 401 once ops-pc-concierge was restarted, golem gives the Access redirect, the website's health is 200.
def _curl(a, d):
    if "-w" not in a:
        print('{"ok":true}')
        return
    url = a[-1]
    table = {"127.0.0.1:8788": 401 if os.path.exists(os.path.join(d, "concierge-restarted")) else 0,
             "golem.example.com": 302, "/api/health": 200}
    table.update(_load(d, "http.json", {}))
    for part, code in table.items():
        if part in url:
            print("%03d" % int(code), end="")
            return
    print("000", end="")


def _systemctl(a, d):
    on = _load(d, "units.json", [])
    if a[:1] in (["is-enabled"], ["is-active"]):
        return 0 if a[1] in on else 1
    if a[:1] == ["restart"]:
        if "ops-pc-concierge" in a[1:]:
            open(os.path.join(d, "concierge-restarted"), "w").close()
        return
    if a[:1] == ["enable"]:
        _save(d, "units.json", sorted(set(on) | {x for x in a[1:] if not x.startswith("-")}))


def _loginctl(a, d):
    if a[:1] == ["show-user"]:
        print("yes" if os.path.exists(os.path.join(d, "linger")) else "no")
    elif a[:1] == ["enable-linger"]:
        open(os.path.join(d, "linger"), "w").close()


def _ops_hub(a, d):
    if a[:1] == ["set-device"]:
        with open(os.path.join(d, "device_id"), "w") as f:
            f.write(a[1])


def _ops_hub_backup_install(a, d):
    _systemctl(["enable", "--now", "ops-hub-backup.timer"], d)


def _ops_controller_install(a, d):
    p = _home(".config", "opsctl", "device.json")
    if not os.path.exists(p):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            json.dump({"name": "x", "lane": a[a.index("--lane") + 1], "public_key": PUBKEY}, f, indent=1)
    s = _home(".config", "ops", "secrets.env")
    if not os.path.exists(s):
        os.makedirs(os.path.dirname(s), exist_ok=True)
        open(s, "w").close()
        os.chmod(s, 0o600)
    _systemctl(["enable", "opsctl-listen.service"], d)


def _opsctl(a, d):
    if a[:1] == ["status"]:
        try:
            with open(os.path.join(d, "device_id")) as f:
                print("device: %s@%s registered as %s" % (os.environ["USER"], host(), f.read()))
        except FileNotFoundError:
            print("device: not registered (%s@%s; run opsctl setup)" % (os.environ["USER"], host()))


def _pc_file(acct):
    return _home(".config", "ops-qol-agents", "secrets", acct)


def _pc_get(d, acct):
    if os.environ.get("OPS_PC_SECRET_STORE") != "file" and not _knob(d, "keyring"):
        kc = _load(d, "keychain.json", {})  # like the real ops-pc: the pre-rename service is read too
        v = kc.get("service/ops-qol-agents/account/" + acct) or kc.get("service/ops-pc-agents/account/" + acct)
        if v:
            return v
    try:
        with open(_pc_file(acct)) as f:
            return f.read().strip() or None
    except FileNotFoundError:
        return None


def _pc_set(d, acct, value):
    if os.environ.get("OPS_PC_SECRET_STORE") != "file" and not _knob(d, "keyring"):
        kc = _load(d, "keychain.json", {})
        kc["service/ops-qol-agents/account/" + acct] = value
        _save(d, "keychain.json", kc)
        return
    os.makedirs(os.path.dirname(_pc_file(acct)), exist_ok=True)
    with open(_pc_file(acct), "w") as f:
        f.write(value + "\n")
    os.chmod(_pc_file(acct), 0o600)


def _ops_pc(a, d):
    if a[:2] == ["device", "show"]:
        return 0 if os.path.exists(os.path.join(d, "pc_device")) else 1
    if a[:2] == ["concierge", "status"]:
        ok = _pc_get(d, "access-client-id") and _pc_get(d, "access-client-secret")
        print("access token: %s" % ("set" if ok else "not set (`ops-pc concierge setup-token`)"))
    elif a[:2] == ["concierge", "setup-token"]:
        _pc_set(d, "access-client-id", _line())
        _pc_set(d, "access-client-secret", _line())
    elif a[:2] == ["canvas", "login"]:
        p = _home(".local", "share", "ops-qol-agents", "canvas-session.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").close()
    elif a[:2] == ["email", "setup-client"]:
        _pc_set(d, "google-client", _line() + "/" + _line())
    elif a[:2] == ["email", "login"]:
        p = _home(".config", "ops-qol-agents", "mailboxes.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        boxes = _load(os.path.dirname(p), "mailboxes.json", [])
        boxes.append(a[2])
        _save(os.path.dirname(p), "mailboxes.json", boxes)


def _ops_qol_agents_install(a, d):
    os.makedirs("node_modules", exist_ok=True)
    open(os.path.join(d, "pc_device"), "w").close()
    p = _home(".config", "ops-qol-agents", "concierge.env")
    if not os.path.exists(p):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write("OPS_PC_ACCESS_TEAM=team-test\nOPS_PC_CONCIERGE_AUD=\n")
    _systemctl(["enable", "ops-pc-canvas.timer"], d)
