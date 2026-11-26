"""Stubs for the bootstrap.sh tests: every outside tool the script calls, on a PATH with no real tool on it.

make(tmp) builds tmp/bin (one stub per tool, this file run by name), tmp/sys (symlinks to plain coreutils only) and
returns an env with a temp HOME. Every stub call is logged to $FAKE_LOG as a JSON line [tool, cwd, args...]. Stub
state lives in $FAKE_DIR (outside HOME), except what the real tool writes under HOME (~/.claude.json, clones, the
Canvas session, mailboxes.json). Knobs, as files in $FAKE_DIR:
  fail.json     list of argv prefixes that exit 1, e.g. [["gh", "repo", "clone"]]
  hidden.json   repos (OWNER/NAME) the gh account can't see
  pc_install    present: the ops-pc-agents clone has an install.sh (the pc-agents-user layout)
  editor.json   {NAME: value} the fake $EDITOR writes into NAME= lines
  token         what `claude setup-token` prints (default TOKEN_TEXT)
Lines read from stdin are read one byte at a time, so each stub takes only its own line.
"""
import json
import os
import shutil
import socket
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = ("git", "gh", "node", "npm", "npx", "docker", "sqlite3", "secret-tool", "claude", "cloudflared", "loginctl",
         "systemctl", "curl", "xdg-open", "ops-hub", "fake-editor")
SYS = ("bash", "sh", "env", "cat", "grep", "sed", "mkdir", "chmod", "stat", "date", "head", "tail", "cut", "tr",
       "uname", "mktemp", "mv", "rm", "cp", "touch", "timeout", "dirname", "basename", "ls", "wc", "sort", "id",
       "printf", "awk", "sleep", "true", "false", "test", "[", "tee", "column", "paste", "seq", "readlink", "realpath")
TOKEN_TEXT = "sk-ant-oat01-SENTINEL-not-a-real-token"
PUBKEY = "PUBKEY-FAKE-0001"
SHA = "1" * 40
OWNER = "milosanokklis-debug"
# Read-only calls; every other logged call changes something.
READONLY = (("git", "config", "--global", "--get"), ("git", "config", "--global", "--get-all"), ("git", "rev-parse"),
            ("gh", "auth", "status"), ("gh", "repo", "view"), ("secret-tool", "lookup"), ("systemctl", "is-enabled"),
            ("systemctl", "is-active"), ("loginctl", "show-user"), ("docker", "ps"), ("npx", "wrangler", "whoami"),
            ("curl",), ("opsctl", "status"), ("ops-pc", "device", "show"), ("node", "--version"),
            ("claude", "--version"))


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
    env = {"HOME": home, "USER": user, "LOGNAME": user, "PATH": bindir + os.pathsep + sysdir, "LANG": "C.UTF-8",
           "FAKE_DIR": fake, "FAKE_LOG": os.path.join(tmp, "calls.jsonl"), "EDITOR": os.path.join(bindir, "fake-editor"),
           "TERM": "dumb"}
    return env


def run(env, *args, stdin=None, timeout=60):
    """Run bootstrap.sh from the repo root under env; stdin is the text the user would type (None: no terminal)."""
    import subprocess
    script = os.path.join(os.path.dirname(HERE), "bootstrap.sh")
    return subprocess.run(["bash", script] + list(args), env=env, capture_output=True, text=True, timeout=timeout,
                          input=stdin if stdin is not None else "", cwd=env["HOME"])


def _shim(path, tool):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("#!%s\nimport sys\nsys.path.insert(0, %r)\nimport fake_boot\nfake_boot.main(%r)\n"
                % (sys.executable, HERE, tool))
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
    for i, x in enumerate(a):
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
    return [c for c in cs if not any(argv(c)[:len(k)] == list(k) for k in READONLY)]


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


def host():
    import re
    return re.sub(r"[^a-z0-9-]+", "-", socket.gethostname().split(".")[0].lower()).strip("-") or "device"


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


def _line():
    b = b""
    while True:
        c = os.read(0, 1)
        if not c or c == b"\n":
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


def _make_repo(name, dest):
    os.makedirs(os.path.join(dest, ".git"), exist_ok=True)
    scripts = {"new_ai_setup": ["setup.sh"], "ops-controller": ["install.sh", "bin/opsctl"],
               "ops-pc-agents": ["bin/ops-pc"] + (["install.sh"] if os.path.exists(
                   os.path.join(os.environ["FAKE_DIR"], "pc_install")) else [])}.get(name, [])
    for s in scripts:
        tool = {"setup.sh": "kit-setup", "install.sh": name + "-install"}.get(s, os.path.basename(s))
        _shim(os.path.join(dest, s), tool)
    if name == "new_ai_setup":
        os.makedirs(os.path.join(dest, "projects"), exist_ok=True)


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


def _claude(a, d):
    if a[:2] == ["auth", "login"]:
        with open(_home(".claude.json"), "w") as f:
            json.dump({"oauthAccount": {"emailAddress": "tester@example.com"}}, f)
    elif a[:1] == ["setup-token"]:
        try:
            with open(os.path.join(d, "token")) as f:
                tok = f.read().strip()
        except FileNotFoundError:
            tok = TOKEN_TEXT
        print("Your OAuth token (valid for 1 year):\n\n%s\n" % tok)
    elif a[:1] == ["--version"]:
        print("2.0.0 (Claude Code)")


def _secret_tool(a, d):
    kc = _load(d, "keychain.json", {})
    attrs = [x for x in a[1:] if not x.startswith("--label")]
    key = "/".join(attrs)
    if a[:1] == ["lookup"]:
        if key in kc:
            sys.stdout.write(kc[key])
            return 0
        return 1
    if a[:1] == ["store"]:
        kc[key] = _line()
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
        s[a[2]] = sys.stdin.read().strip()
        _save(d, "wrangler_secrets.json", s)


def _docker(a, d):
    names = _load(d, "containers.json", [])
    if a[:1] == ["ps"]:
        print("\n".join(names))
    elif a[:1] == ["run"] and "--name" in a:
        names.append(a[a.index("--name") + 1])
        _save(d, "containers.json", names)


def _curl(a, d):
    print('{"ok":true}')


def _units(d):
    return _load(d, "units.json", [])


def _systemctl(a, d):
    on = _units(d)
    if a[:1] in (["is-enabled"], ["is-active"]):
        return 0 if a[1] in on else 1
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


def _ops_pc(a, d):
    kc = _load(d, "keychain.json", {})
    if a[:2] == ["device", "show"]:
        return 0 if os.path.exists(os.path.join(d, "pc_device")) else 1
    if a[:2] == ["device", "init"]:
        print("public key: PC-PUBKEY\ndevice name: ops-pc-agents@%s" % host())
    elif a[:2] == ["device", "set"]:
        open(os.path.join(d, "pc_device"), "w").close()
    elif a[:2] == ["canvas", "login"]:
        p = _home(".local", "share", "ops-pc-agents", "canvas-session.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").close()
    elif a[:2] == ["email", "setup-client"]:
        kc["service/ops-pc-agents/account/google-client"] = _line() + "\n" + _line()
    elif a[:2] == ["email", "login"]:
        p = _home(".config", "ops-pc-agents", "mailboxes.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        boxes = _load(os.path.dirname(p), "mailboxes.json", [])
        boxes.append(a[2])
        _save(os.path.dirname(p), "mailboxes.json", boxes)
    elif a[:2] == ["concierge", "setup-token"]:
        kc["service/ops-pc-agents/account/access-client-id"] = _line()
        kc["service/ops-pc-agents/account/access-client-secret"] = _line()
    elif a[:2] == ["timers", "install"]:
        _systemctl(["enable", "ops-pc-canvas.timer", "ops-pc-email.timer"], d)
    _save(d, "keychain.json", kc)


def _ops_pc_agents_install(a, d):
    os.makedirs("node_modules", exist_ok=True)
    open(os.path.join(d, "pc_device"), "w").close()


def _fake_editor(a, d):
    fill = _load(d, "editor.json", {})
    with open(a[-1]) as f:
        lines = f.read().splitlines()
    out = []
    for ln in lines:
        name = ln.split("=", 1)[0]
        out.append("%s=%s" % (name, fill[name]) if ln.endswith("=") and name in fill else ln)
    with open(a[-1], "w") as f:
        f.write("\n".join(out) + "\n")

