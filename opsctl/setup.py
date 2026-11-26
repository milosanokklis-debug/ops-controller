"""`opsctl setup` (and install.sh): set up this OS user for the coding setup. The unit is a user, not a PC: one PC
can hold several users, each with its own Claude and GitHub logins, lane and device key. A new PC is its first user.

    opsctl setup --lane personal|work [--user-only] [--kit <dir>] [--github owner/*=login ...] [--dry-run]

Each step checks first and is skipped when already done, so a re-run changes nothing. Everything is written under
this user's home (config, keychain, systemd --user units, checkouts); the one system-wide change is
`loginctl enable-linger <user>`. Interactive sign-ins (Claude, GitHub) and the device registration are printed as
the exact next command for the user to run: setup never handles a password or a token.
--user-only adds a user to a PC that is already set up: machine prerequisites are only checked.
"""
import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile

from opsctl import config, device, kit, settings

KIT_REPO = "milosanokklis-debug/new_ai_setup"
CLIENT_TAG, CLIENT_TGZ = "client-v0.4.0", "ops-hub-client-0.4.0.tgz"
REQUIRED = ("python3", "git", "gh", "claude", "npm", "secret-tool", "systemctl", "loginctl")
OTHER = ("docker", "cloudflared")  # the other PC pieces (ops-pc-agents: Kokoro, the tunnel)
ENABLE = ("opsctl-listen.service", "opsctl-watchdog.timer", "opsctl-clean.timer")
TOKEN_ATTRS = ["service", "claude-code", "account", "oauth-token"]
PROBE_TIMEOUT = 20


class Stop(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def parser():
    p = argparse.ArgumentParser(prog="opsctl setup", description="set up this OS user (new PC = its first user)")
    p.add_argument("--lane", required=True, choices=settings.LANES, help="this user's lane")
    p.add_argument("--user-only", action="store_true",
                   help="add this user to a PC that is already set up (machine prerequisites only checked)")
    p.add_argument("--kit", help="the new_ai_setup checkout (default: the kit this checkout sits in, if under your "
                                 "home, else ~/code/new_ai_setup)")
    p.add_argument("--github", action="append", default=[], metavar="OWNER/REPO=LOGIN",
                   help="map repos to a GitHub login (owner/* for an owner); repeatable")
    p.add_argument("--dry-run", action="store_true", help="print the plan and change nothing")
    return p


def under(path, home):
    path, home = os.path.realpath(path), os.path.realpath(home)
    return path == home or path.startswith(home + os.sep)


class Setup:
    def __init__(self, args, env, out, here=config.HERE):
        self.a, self.env, self.out, self.here = args, dict(env), out, here
        # git and gh must never ask for a password: sign-ins are the user's own next commands
        self.env.update(GIT_TERMINAL_PROMPT="0", GH_PROMPT_DISABLED="1")
        self.dry = args.dry_run
        self.home = env.get("HOME") or os.path.expanduser("~")
        self.user = device.user_name(env)
        self.cfg = env.get("XDG_CONFIG_HOME") or os.path.join(self.home, ".config")
        self.state = env.get("OPSCTL_STATE_DIR") or os.path.join(
            env.get("XDG_STATE_HOME") or os.path.join(self.home, ".local", "state"), "opsctl")
        self.kit = os.path.abspath(args.kit or env.get("OPSCTL_KIT") or self._default_kit())
        self.changes, self.todo, self.failed = 0, 0, []

    def _default_kit(self):
        cand = os.path.dirname(os.path.dirname(self.here))
        if os.path.isfile(os.path.join(cand, "agent-kit.sh")) and under(cand, self.home):
            return cand
        return os.path.join(self.home, "code", "new_ai_setup")

    # output -------------------------------------------------------------------------------------------------------
    def say(self, step, msg):
        self.out.write("[%s] %s\n" % (step, msg))

    def owner(self, step, msg):
        self.todo += 1
        self.say(step, "next: " + msg)

    def run(self, step, argv, cwd=None):
        """A changing command: printed under --dry-run, else run. True when it ran and exited 0."""
        cmd = " ".join(argv)
        if self.dry:
            self.say(step, "would run: " + cmd)
            return True
        self.say(step, "run: " + cmd)
        self.changes += 1
        try:
            p = subprocess.run(argv, cwd=cwd, env=self.env, stdin=subprocess.DEVNULL, timeout=1800)
        except (OSError, subprocess.SubprocessError) as e:
            self.say(step, "failed: %s" % e)
            self.failed.append(step)
            return False
        if p.returncode != 0:
            self.say(step, "failed: exit %d" % p.returncode)
            self.failed.append(step)
        return p.returncode == 0

    def probe(self, argv, cwd=None, timeout=PROBE_TIMEOUT, quiet=False):
        """A read-only check, also under --dry-run: (rc, stdout). Its output is never printed; quiet drops it
        unread (for commands that print a secret, where the exit code is the answer)."""
        out = subprocess.DEVNULL if quiet else subprocess.PIPE
        try:
            p = subprocess.run(argv, cwd=cwd, env=self.env, stdin=subprocess.DEVNULL, stdout=out,
                               stderr=subprocess.DEVNULL, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return 124, ""
        except (OSError, subprocess.SubprocessError):
            return 127, ""
        return p.returncode, (p.stdout or "").strip()

    def write(self, step, path, text, mode=0o644):
        """Write a file under home when its content differs. True when it (would have) changed."""
        try:
            with open(path) as f:
                if f.read() == text:
                    return False
        except OSError:
            pass
        if self.dry:
            self.say(step, "would write: " + path)
            return True
        d = os.path.dirname(path)
        os.makedirs(d, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".opsctl-")
        try:
            with os.fdopen(fd, "w") as f:
                f.write(text)
            os.chmod(tmp, mode)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        self.say(step, "wrote: " + path)
        self.changes += 1
        return True

    # state --------------------------------------------------------------------------------------------------------
    def _json(self, path):
        try:
            with open(path) as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def device_file(self):
        return os.path.join(os.path.dirname(settings.path(self.env)), "device.json")

    def hub_config(self):
        return self._json(os.path.join(self.cfg, "ops-hub", "config.json"))

    def stamp(self, key, value=None):
        p = os.path.join(self.state, "setup.json")
        d = self._json(p)
        if value is None:
            return d.get(key)
        d[key] = value
        self.write("stamp", p, json.dumps(d, indent=1, sort_keys=True) + "\n", 0o600)

    def kit_sha(self):
        rc, sha = self.probe(["git", "-C", self.kit, "rev-parse", "HEAD"])
        return sha if rc == 0 and sha else None

    # steps --------------------------------------------------------------------------------------------------------
    def main(self):
        mode = "user-only (this PC is already set up)" if self.a.user_only else "full (first user on this PC)"
        self.out.write("setup: user %s, lane %s, mode %s%s\n" % (self.user, self.a.lane, mode,
                                                               ", dry run: nothing changes" if self.dry else ""))
        try:
            self.check_lane()
            self.check_checkout()
            for step in (self.prereqs, self.kit_checkout, self.kit_setup, self.client, self.agents, self.plugins,
                         self.claude, self.claude_token, self.github, self.config, self.secrets, self.units,
                         self.linger, self.device):
                step()
        except Stop as e:
            self.out.write("setup: %s\n" % e)
            return e.code
        except settings.SettingsError as e:
            self.out.write("setup: %s\n" % e)
            return 1
        self.out.write("setup: %s: %d change%s, %d step%s for you (listed above)%s\n" % (
            "dry run" if self.dry else "done", self.changes, "" if self.changes == 1 else "s", self.todo,
            "" if self.todo == 1 else "s", "; failed: " + ", ".join(self.failed) if self.failed else ""))
        return 1 if self.failed else 0

    def check_lane(self):
        """A registered device keeps its lane: changing it means registering a new device."""
        try:
            cur = settings.load(self.env)
        except settings.SettingsError as e:
            raise Stop(2, str(e))
        lane = self._json(self.device_file()).get("lane") or cur["lane"]
        if lane and lane != self.a.lane and self.hub_config().get("device_id"):
            raise Stop(2, "this user is registered as lane %s (device %s); a new lane needs a new device: "
                          "`ops-hub keygen --force`, register it, then run setup with --lane %s"
                       % (lane, self.hub_config()["device_id"], self.a.lane))
        for m in self.a.github:
            k, _, v = m.partition("=")
            if not (settings._REPO_KEY.match(k.strip()) and settings._LOGIN.match(v.strip())):
                raise Stop(2, "--github takes OWNER/REPO=LOGIN or OWNER/*=LOGIN, not %r" % m)

    def check_checkout(self):
        if os.stat(self.here).st_uid != os.getuid():
            raise Stop(2, "this checkout (%s) belongs to another user; clone ops-controller under your own home"
                       % self.here)
        if not under(self.here, self.home):
            self.say("checkout", "warn: %s is outside your home; a per-user setup runs from a checkout under %s"
                     % (self.here, self.home))
        if re.search(r'[\s%"\\]', self.here):  # the unit files quote neither
            raise Stop(2, "move the checkout to a path without spaces, %, quotes or backslashes")
        if re.search(r'[%"\\\n]', self.env.get("PATH", "")):
            raise Stop(2, "PATH holds %, a quote or a backslash; fix it first")

    def prereqs(self):
        have = [t for t in REQUIRED + OTHER if shutil.which(t, path=self.env.get("PATH"))]
        self.say("prereqs", "ok: " + " ".join(have))
        missing = [t for t in REQUIRED if t not in have]
        other = [t for t in OTHER if t not in have]
        if self.a.user_only:
            if other:
                self.say("prereqs", "check: %s not found (machine-wide, for the other PC pieces; the PC's first "
                                    "user sets them up)" % " ".join(other))
            if missing:
                self.say("prereqs", "check: %s not found; this PC is not set up yet: its first user runs the "
                                    "full setup" % " ".join(missing))
        else:
            if other:
                self.say("prereqs", "todo: %s not found; the other PC pieces (ops-pc-agents) need them once per PC "
                                    "(docs/owner-steps.md)" % " ".join(other))
            if missing:
                self.owner("prereqs", "install %s (machine-wide, once per PC; docs/owner-steps.md), then run setup "
                                     "again" % " ".join(missing))
        if missing and not self.dry:
            raise Stop(1, "missing %s" % " ".join(missing))

    def _update(self, step, d):
        """git pull --ff-only (up to date: nothing changes); local changes or another branch are left alone."""
        if self.dry:
            self.say(step, "ok: %s (a real run pulls it with --ff-only)" % d)
            return
        before = self.probe(["git", "-C", d, "rev-parse", "HEAD"])[1]
        rc, _ = self.probe(["git", "-C", d, "pull", "--ff-only", "--quiet"], timeout=300)
        after = self.probe(["git", "-C", d, "rev-parse", "HEAD"])[1]
        if rc != 0:
            self.say(step, "warn: %s not updated (local changes, another branch or offline); left as it is" % d)
        elif after != before:
            self.changes += 1
            self.say(step, "updated: %s to %s" % (d, after[:12]))
        else:
            self.say(step, "ok: %s up to date" % d)

    def kit_checkout(self):
        if any(os.path.isfile(os.path.join(self.kit, f)) for f in ("agent-kit.sh", ".claude-plugin/marketplace.json")):
            self._update("kit", self.kit)
        elif os.path.exists(self.kit) and os.listdir(self.kit):
            raise Stop(2, "%s exists but is not a new_ai_setup checkout; pass --kit" % self.kit)
        else:
            self.run("kit", ["gh", "repo", "clone", KIT_REPO, self.kit])
        if not under(self.kit, self.home):
            self.say("kit", "warn: the kit %s is outside your home" % self.kit)
        self._update("checkout", self.here)

    def kit_setup(self):
        sha = self.kit_sha()
        if not sha and not self.dry:
            self.say("kit-setup", "warn: %s is not a git checkout; ./setup.sh runs on every setup" % self.kit)
        if sha and self.stamp("kit_setup") == sha:
            self.say("kit-setup", "ok: ./setup.sh already ran for kit %s" % sha[:12])
            return
        if self.run("kit-setup", ["bash", os.path.join(self.kit, "setup.sh")], cwd=self.kit) and not self.dry:
            self.stamp("kit_setup", self.kit_sha() or "")

    def client(self):
        cli = config.hub_cli(self.env)
        if os.path.isabs(cli) and os.access(cli, os.X_OK) or shutil.which(cli, path=self.env.get("PATH")):
            self.say("client", "ok: ops-hub client %s" % cli)
            return
        if self.run("client", ["gh", "release", "download", CLIENT_TAG, "-R", "milosanokklis-debug/ops-hub",
                               "-p", "ops-hub-client-*.tgz", "--clobber", "-D", self.here]):
            self.run("client", ["npm", "install", "--prefix", self.here, "--no-save",
                                os.path.join(self.here, CLIENT_TGZ)])

    def agents(self):
        d = os.path.join(self.home, ".claude", "agents")
        changed = False
        for n in sorted(os.listdir(os.path.join(self.here, "agents"))):
            if n.endswith(".md"):
                with open(os.path.join(self.here, "agents", n)) as f:
                    changed |= self.write("agents", os.path.join(d, "ops-builder.md" if n == "builder.md" else n),
                                          f.read())
        if not changed:
            self.say("agents", "ok: %s" % d)

    def plugins(self):
        sha = self.kit_sha()
        if sha and self.stamp("plugins") == sha:
            self.say("plugins", "ok: kit-core and kit-code installed at user scope (kit %s)" % sha[:12])
            return
        ok = True
        for argv in (["claude", "plugin", "marketplace", "add", self.kit, "--scope", "user"],
                     ["claude", "plugin", "install", "kit-core@agent-kit", "--scope", "user"],
                     ["claude", "plugin", "install", "kit-code@agent-kit", "--scope", "user"]):
            ok = self.run("plugins", argv) and ok
        if ok and not self.dry:
            self.stamp("plugins", self.kit_sha() or "")

    def claude_account(self):
        d = self.env.get("CLAUDE_CONFIG_DIR") or self.home
        acct = self._json(os.path.join(d, ".claude.json")).get("oauthAccount")
        return (acct.get("emailAddress") or "signed in") if isinstance(acct, dict) else None

    def claude(self):
        who = self.claude_account()
        if who:
            self.say("claude", "ok: Claude Code signed in as %s" % who)
        else:
            self.owner("claude", "run `claude`, then type /login and sign in with this user's Claude account")

    def has_token(self):
        """True: stored; False: none (exit 1); None: the keychain did not answer (a locked keyring hangs)."""
        rc = self.probe(["secret-tool", "lookup"] + TOKEN_ATTRS, quiet=True, timeout=kit.TOKEN_TIMEOUT)[0]
        return None if rc == 124 else rc == 0

    def token_text(self):
        t = self.has_token()
        if t is None:
            return "keychain did not answer (locked? unlock it, or log in once)"
        return "token in keychain" if t else "no token in keychain"

    def claude_token(self):
        t = self.has_token()
        if t:
            self.say("claude-token", "ok: a Claude token is in this user's keychain")
        elif t is None:
            self.owner("claude-token", "unlock this user's keychain (log in to the desktop once), then run setup again")
        else:
            self.owner("claude-token", "run `claude setup-token`, then `secret-tool store --label=claude %s` and "
                                      "paste the token at its prompt (this user's keychain)" % " ".join(TOKEN_ATTRS))

    def gh_user(self):
        rc, who = self.probe(["gh", "config", "get", "-h", "github.com", "user"])
        return who if rc == 0 and settings._LOGIN.match(who) else None

    def github(self):
        for k in ("GH_TOKEN", "GITHUB_TOKEN"):
            if self.env.get(k):
                self.say("github", "warn: %s is set in this shell; unset it, jobs use this user's gh logins" % k)
        who = self.gh_user()
        if who:
            self.say("github", "ok: gh signed in as %s" % who)
        else:
            self.owner("github", "run `gh auth login --hostname github.com --git-protocol https --web` with this "
                                "user's GitHub account")
        for m in self.a.github:
            login = m.split("=", 1)[1]
            if self.probe(["gh", "auth", "token", "--hostname", "github.com", "--user", login], quiet=True)[0] != 0:
                self.owner("github", "run `gh auth login --hostname github.com --git-protocol https --web` as %s"
                          % login)

    def config(self):
        cur = settings.load(self.env)
        gh = {"default": cur["github"]["default"] or self.gh_user(), "accounts": dict(cur["github"]["accounts"])}
        for m in self.a.github:
            k, v = m.split("=", 1)
            gh["accounts"][k.strip()] = v.strip()
        want = {"lane": self.a.lane, "github": gh}
        p = settings.path(self.env)
        if cur["lane"] == want["lane"] and cur["github"] == gh and os.path.exists(p):
            self.say("settings", "ok: %s (lane %s, github default %s)" % (p, self.a.lane, gh["default"] or "none"))
        elif self.dry:
            self.say("settings", "would write: %s (lane %s, github default %s)"
                     % (p, self.a.lane, gh["default"] or "none"))
        else:
            settings.save(self.env, **want)
            self.changes += 1
            self.say("settings", "wrote: %s (lane %s, github default %s)" % (p, self.a.lane, gh["default"] or "none"))

    def secrets(self):
        d = os.path.join(self.cfg, "ops")
        p = os.path.join(d, "secrets.env")
        if os.path.exists(p):  # never read; only its mode is looked at
            if stat.S_IMODE(os.stat(p).st_mode) & 0o077:
                self.say("secrets", "warn: %s is readable by others: chmod 600 it" % p)
            self.say("secrets", "ok: %s (this user's own)" % p)
            return
        if self.dry:
            self.say("secrets", "would write: %s (empty, 0600)" % p)
            return
        os.makedirs(d, mode=0o700, exist_ok=True)
        os.chmod(d, 0o700)
        os.close(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        self.changes += 1
        self.say("secrets", "wrote: %s (empty, 0600; put this user's secrets in it)" % p)

    def units(self):
        d = os.path.join(self.cfg, "systemd", "user")
        opsctl = os.path.join(self.here, "bin", "opsctl")
        written = False
        src = os.path.join(self.here, "systemd")
        for n in sorted(os.listdir(src)):
            with open(os.path.join(src, n)) as f:
                text = f.read().replace("@OPSCTL@", opsctl).replace("@PATH@", self.env.get("PATH", ""))
            written |= self.write("units", os.path.join(d, n), text)
        if written:
            was_on = self.probe(["systemctl", "--user", "is-active", ENABLE[0]])[0] == 0
            self.run("units", ["systemctl", "--user", "daemon-reload"])
            self.run("units", ["systemctl", "--user", "enable", "--now"] + list(ENABLE))
            if was_on:
                self.run("units", ["systemctl", "--user", "try-restart", ENABLE[0]])
            return
        off = [u for u in ENABLE if self.probe(["systemctl", "--user", "is-enabled", u])[0] != 0]
        if off:
            self.run("units", ["systemctl", "--user", "enable", "--now"] + off)
        else:
            self.say("units", "ok: %s enabled in %s" % (" ".join(ENABLE), d))

    def linger(self):
        rc, v = self.probe(["loginctl", "show-user", self.user, "--property=Linger", "--value"])
        if rc == 0 and v == "yes":
            self.say("linger", "ok: linger on for %s (units keep running after logout)" % self.user)
            return
        if self.dry:
            self.say("linger", "would run: loginctl enable-linger %s (the one system-wide change; if it asks for a "
                               "password: sudo loginctl enable-linger %s)" % (self.user, self.user))
            return
        self.say("linger", "run: loginctl enable-linger %s" % self.user)
        try:
            p = subprocess.run(["loginctl", "enable-linger", self.user, "--no-ask-password"], env=self.env,
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=PROBE_TIMEOUT)
            ok = p.returncode == 0
        except (OSError, subprocess.SubprocessError):
            ok = False
        if ok:
            self.changes += 1
        else:
            self.owner("linger", "run `sudo loginctl enable-linger %s` (it needs a password here)" % self.user)

    def device(self):
        name = device.device_name(self.env)
        reg = self.hub_config().get("device_id")
        if reg:
            self.say("device", "ok: %s registered as device %s (lane %s)" % (name, reg, self.a.lane))
            return
        df = self.device_file()
        dev = self._json(df)
        pub = dev.get("public_key")
        if not pub:
            cli = config.hub_cli(self.env)
            if self.dry:
                self.say("device", "would run: ops-hub keygen (the private key goes to this user's keychain)")
            else:
                self.say("device", "run: ops-hub keygen")
                self.changes += 1
                rc, out, err = self._keygen(cli)
                if rc != 0 and device.EXISTS in err:
                    self.owner("device", "a key exists but setup never saw its public key: run `ops-hub keygen "
                                        "--force` (the device is not registered yet), then run setup again")
                    return
                if rc != 0:
                    self.say("device", "failed: ops-hub keygen: %s" % (err or "exit %d" % rc))
                    self.failed.append("device")
                    return
                pub = next((ln.split(":", 1)[1].strip() for ln in out.splitlines() if ln.startswith("public key:")),
                           None)
                if not pub:
                    self.say("device", "failed: ops-hub keygen gave no public key")
                    self.failed.append("device")
                    return
        if pub:
            text = json.dumps({"name": name, "lane": self.a.lane, "public_key": pub}, indent=1, sort_keys=True)
            self.write("device", df, text + "\n", 0o600)
        url = self.env.get("OPS_HUB_URL") or self.hub_config().get("url") or "<hub url>"
        self.owner("device", "register this user's device on the website (Devices): name %s, lane %s, public key %s; "
                            "then run `ops-hub set-device <device id> --url %s`"
                  % (name, self.a.lane, pub or "<from ops-hub keygen>", url))

    def _keygen(self, cli):
        try:
            p = subprocess.run([cli, "keygen"], env=self.env, stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as e:
            return 127, "", str(e)
        return p.returncode, p.stdout or "", " ".join((p.stderr or "").split())[:300]


def main(argv, env=os.environ, out=None):
    import sys
    args = parser().parse_args(argv)
    return Setup(args, env, out or sys.stdout).main()


def user_status(env=os.environ):
    """This OS user's setup, from local files and read-only checks only (no hub call; no token value)."""
    s = Setup(argparse.Namespace(lane=None, user_only=False, kit=None, github=[], dry_run=True), env, None)
    try:
        conf = settings.load(env)
        lane = conf["lane"] or "not set"
    except settings.SettingsError as e:
        conf, lane = settings.DEFAULTS, "unreadable (%s)" % e
    name, reg = device.device_name(env), s.hub_config().get("device_id")
    gh = conf["github"]
    maps = ", ".join("%s=%s" % kv for kv in sorted(gh["accounts"].items()))
    units = []
    for u in ENABLE:
        rc, state = s.probe(["systemctl", "--user", "is-active", u])
        units.append("%s %s" % (u, state or ("active" if rc == 0 else "unknown")))
    rc, linger = s.probe(["loginctl", "show-user", s.user, "--property=Linger", "--value"])
    return "\n".join([
        "user: %s" % s.user,
        "lane: %s" % lane,
        "device: %s" % ("%s registered as %s" % (name, reg) if reg else "not registered (%s; run opsctl setup)" % name),
        "claude: %s, %s" % (s.claude_account() or "not signed in",
                            s.token_text()),
        "github: %s (default for unmapped repos: %s%s)" % (s.gh_user() or "not signed in", gh["default"] or "none",
                                                          "; " + maps if maps else ""),
        "units: %s" % ", ".join(units),
        "linger: %s" % ("on" if rc == 0 and linger == "yes" else "off"),
    ])
