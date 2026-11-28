"""NAME=value files for setup.sh: the website .env, secrets.env, concierge.env. Standard library only.

Values come in on stdin (NAME=value lines) and go only into the files; this prints names, never values.
Existing non-empty values are kept unless --overwrite. A file that changes is backed up first when --backup is given
(<file>.bak-<date>, 0600). Files are written 0600.

  envfill.py names --example E                       names in E and whether each is optional
  envfill.py missing --example E --env V [--all] [--skip A,B] [--cache C]
                                                     names that still need a value (with --all: the known ones too)
  envfill.py fill --example E --env V --cache C --secrets S
                                                     website .env: the known values, plus stdin NAME=value lines
  envfill.py set --file F [--overwrite] [--backup]   stdin NAME=value lines into F
  envfill.py has --file F NAME...                    exit 0 when every NAME has a value
  envfill.py gen --file F NAME...                    make a random 64-hex value for each NAME without one
  envfill.py pending --file F --cache C --sent T NAME...   hub secrets whose value changed since sent (names)
  envfill.py value --file F --cache C NAME           one value on stdout, for a pipe into wrangler only
  envfill.py mark --file F --cache C --sent T NAME   remember that NAME was sent (a hash, not the value)
  envfill.py webhook-json --file F --url U           the GitHub webhook body (with the secret) on stdout, for gh api --input -
  envfill.py sha --file F                            sha256 of F
"""
import base64
import hashlib
import json
import os
import re
import sys
import time

NAME = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
DOMAIN = os.environ.get("OPS_DOMAIN") or "example.com"  # your Cloudflare zone; setup.sh exports OPS_DOMAIN
WEB_URL = "https://golem." + DOMAIN
CONCIERGE_URL = "https://concierge." + DOMAIN
HUB_URL = "https://hub." + DOMAIN
KNOWN = ("APP_URL", "ACCESS_TEAM_DOMAIN", "ACCESS_AUD", "CONCIERGE_URL", "CONCIERGE_ACCESS_CLIENT_ID",
         "CONCIERGE_ACCESS_CLIENT_SECRET", "OPS_HUB_URL", "OPS_HUB_ACCESS_CLIENT_ID", "OPS_HUB_ACCESS_CLIENT_SECRET",
         "REPLAN_SECRET", "TOKEN_ENCRYPTION_KEY")


def read(path):
    """{NAME: value} of the uncommented NAME=value lines; {} when the file is missing."""
    out = {}
    try:
        with open(path) as f:
            for ln in f.read().splitlines():
                m = NAME.match(ln)
                if m:
                    out[m.group(1)] = m.group(2).strip()
    except FileNotFoundError:
        pass
    return out


def example_names(path):
    """[(NAME, optional)] for each uncommented NAME= line; optional when the comment just above says so."""
    out, prev = [], ""
    with open(path) as f:
        for ln in f.read().splitlines():
            m = NAME.match(ln)
            if m:
                out.append((m.group(1), "optional" in prev.lower()))
                prev = ""
            elif ln.lstrip().startswith("#"):
                prev = ln
            else:
                prev = ""
    return out


def backup(path):
    base = path + ".bak-" + time.strftime("%Y%m%d-%H%M%S")
    dest, i = base, 0
    while os.path.exists(dest):
        i += 1
        dest = "%s-%d" % (base, i)
    with open(path, "rb") as src:
        data = src.read()
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.chmod(dest, 0o600)
    return dest


def set_values(path, values, overwrite=False, make_backup=False):
    """Write values into path, keeping existing non-empty ones unless overwrite. Returns the changed names."""
    try:
        with open(path) as f:
            lines = f.read().splitlines()
        exists = True
    except FileNotFoundError:
        lines, exists = [], False
    have = read(path)
    todo = {k: v for k, v in values.items() if v != "" and (overwrite or not have.get(k)) and have.get(k) != v}
    if not todo:
        if exists:
            os.chmod(path, 0o600)
        return []
    out, done = [], set()
    for ln in lines:
        m = NAME.match(ln)
        if m and m.group(1) in todo and m.group(1) not in done:
            out.append("%s=%s" % (m.group(1), todo[m.group(1)]))
            done.add(m.group(1))
        else:
            out.append(ln)
    out += ["%s=%s" % (k, v) for k, v in todo.items() if k not in done]
    if exists and make_backup:
        backup(path)
    d = os.path.dirname(path) or "."
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, ".%s.tmp%d" % (os.path.basename(path), os.getpid()))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(out) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    return sorted(todo)


def stdin_values():
    vals = {}
    for ln in sys.stdin.read().splitlines():
        m = NAME.match(ln)
        if m:
            vals[m.group(1)] = m.group(2)
    return vals


def load_cache(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def known_values(env, cache, secrets):
    c = load_cache(cache)
    s = read(secrets)
    have = read(env)
    vals = {"APP_URL": WEB_URL, "CONCIERGE_URL": CONCIERGE_URL, "OPS_HUB_URL": HUB_URL, "ACCESS_TEAM_DOMAIN": c.get("team_domain", ""),
            "ACCESS_AUD": c.get("auds", {}).get("golem", ""), "REPLAN_SECRET": s.get("REPLAN_SECRET", "")}
    if not have.get("TOKEN_ENCRYPTION_KEY") or have.get("TOKEN_ENCRYPTION_KEY") == "changeme":
        vals["TOKEN_ENCRYPTION_KEY"] = base64.b64encode(os.urandom(32)).decode()
    return vals


def hub_value(file, cache, name):
    if name == "ACCESS_AUD":
        return load_cache(cache).get("auds", {}).get("ops-hub", "")
    return read(file).get(name, "")


def digest(v):
    return hashlib.sha256(v.encode()).hexdigest()[:24]


def opt(args, flag, default=None):
    if flag in args:
        return args[args.index(flag) + 1]
    return default


def positional(args):
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in ("--example", "--env", "--file", "--cache", "--secrets", "--sent", "--skip", "--url"):
            skip = True
        elif not a.startswith("--"):
            out.append(a)
    return out


def main(argv):
    cmd, args = argv[0], argv[1:]
    if cmd == "names":
        for n, o in example_names(opt(args, "--example")):
            print(n, "optional" if o else "required")
    elif cmd == "missing":
        have = read(opt(args, "--env"))
        skip = set(filter(None, (opt(args, "--skip") or "").split(",")))
        names = [(n, o) for n, o in example_names(opt(args, "--example")) if n not in KNOWN]
        if "--all" in args:
            names += [(n, False) for n in KNOWN]
        for n, o in names:
            if not have.get(n) and n not in skip:
                print(n, "optional" if o else "required")
    elif cmd == "fill":
        env = opt(args, "--env")
        vals = known_values(env, opt(args, "--cache"), opt(args, "--secrets"))
        vals.update(stdin_values())
        if read(env).get("TOKEN_ENCRYPTION_KEY") == "changeme":   # the .env.example placeholder is not a key
            set_values(env, {"TOKEN_ENCRYPTION_KEY": vals.pop("TOKEN_ENCRYPTION_KEY")}, overwrite=True, make_backup=True)
            print("  set TOKEN_ENCRYPTION_KEY")
        for n in set_values(env, vals, make_backup=True):
            print("  set " + n)
    elif cmd == "set":
        for n in set_values(opt(args, "--file"), stdin_values(), overwrite="--overwrite" in args,
                            make_backup="--backup" in args):
            print("  set " + n)
    elif cmd == "has":
        have = read(opt(args, "--file"))
        return 0 if all(have.get(n) for n in positional(args)) else 1
    elif cmd == "gen":
        for n in set_values(opt(args, "--file"), {n: os.urandom(32).hex() for n in positional(args)}):
            print("  made " + n)
    elif cmd == "pending":
        sent = read(opt(args, "--sent"))
        for n in positional(args):
            v = hub_value(opt(args, "--file"), opt(args, "--cache"), n)
            if not v:
                print(n, "missing")
            elif sent.get(n) != digest(v):
                print(n, "send")
    elif cmd == "value":
        sys.stdout.write(hub_value(opt(args, "--file"), opt(args, "--cache"), positional(args)[0]))
    elif cmd == "mark":
        n = positional(args)[0]
        set_values(opt(args, "--sent"), {n: digest(hub_value(opt(args, "--file"), opt(args, "--cache"), n))},
                   overwrite=True)
    elif cmd == "webhook-json":
        secret = read(opt(args, "--file")).get("GITHUB_WEBHOOK_SECRET", "")
        if not secret:
            sys.stderr.write("GITHUB_WEBHOOK_SECRET has no value in %s\n" % opt(args, "--file"))
            return 1
        json.dump({"name": "web", "active": True, "events": ["pull_request"],
                   "config": {"url": opt(args, "--url"), "content_type": "json", "secret": secret,
                              "insecure_ssl": "0"}}, sys.stdout)
    elif cmd == "sha":
        try:
            with open(opt(args, "--file"), "rb") as f:
                print(hashlib.sha256(f.read()).hexdigest())
        except FileNotFoundError:
            print("none")
    else:
        sys.stderr.write(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
