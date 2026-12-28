"""`opsctl setup` (and install.sh): set up this OS user for the coding setup. The unit is a user, not a PC: one PC
can hold several users, each with its own Claude and GitHub logins, lane and device key. A new PC is its first user.

    opsctl setup --lane personal|work|hub [--user-only] [--github owner/*=login ...] [--dry-run]

Each step checks first and is skipped when already done, so a re-run changes nothing. Everything is written under
this user's home (config, keychain, systemd --user units, checkouts); the one system-wide change is
`loginctl enable-linger <user>`. Interactive sign-ins (Claude, GitHub) and the device registration are printed as
the exact next command for the user to run: setup never handles a password or a token.
--user-only adds a user to a PC that is already set up: machine prerequisites are only checked.
The prune step drops plugin registry entries that point into /tmp scratch dirs.
The plugins step registers the kit's marketplace (agent-kit, this checkout's plugins/) and enables the kit's Claude
plugins the hub Builders use (kit-code, with kit-core and agent-skills, and the design plugins) at user
scope; the guard step checks that nothing the hub uses still points into the kit's former repo; the tools step
installs the kit's CLI tools (semgrep with uv, CodeGraph with npm); the web-tools step installs agent-browser and
Lightpanda (`opsctl web`) under ~/.local; the skills step copies this repo's skills/<name>/ to
~/.claude/skills/<name>/; the agents and skills steps also remove the RETIRED copies. Nothing else needs to be
installed or cloned: opsctl clones each job's repo itself when the job starts. A home set up by an earlier version is
migrated (the `migrate` step): the listener is stopped, the old state is moved, and the units step starts it again; the old setup's folder is left as it is.
"""
import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import tempfile

from opsctl import claude, codemap, config, device, imagegen, instance, revision, settings, state

CLIENT_VERSION = "0.61.0"  # has sealed-receive (credential.py); tests/client_usage.txt holds its commands
CLIENT_TAG, CLIENT_TGZ = "client-v" + CLIENT_VERSION, "ops-hub-client-%s.tgz" % CLIENT_VERSION
REQUIRED = ("python3", "git", "gh", "claude", "npm", "secret-tool", "systemctl", "loginctl")
OTHER = ("docker", "cloudflared")  # the other PC pieces (ops-qol-agents: Kokoro, the tunnel)
ENABLE = ("opsctl-listen.service", "opsctl-watchdog.timer", "opsctl-clean.timer", "opsctl-update.timer")
# a named instance (opsctl/instance.py) runs the template units; the update timer is one per user (shared checkout)
INSTANCE_ENABLE = ("opsctl-listen@%s.service", "opsctl-watchdog@%s.timer", "opsctl-clean@%s.timer")


def enabled_units(env):
    """The user units of the instance env names (OPSCTL_INSTANCE); ValueError for an instance opsctl does not know."""
    inst = instance.name(env)
    return tuple(u % inst for u in INSTANCE_ENABLE) + ENABLE[3:] if inst else ENABLE
# The hub Builders load and call the kit's skills, subagents and MCP servers (agents/*builder.md), so the kit's
# plugins are enabled at user scope: headless `claude -p` in a job's worktree sees no project plugins.
KIT_MARKET = "agent-kit"  # this checkout's own marketplace (.claude-plugin/marketplace.json, docs/kit.md)
KIT_MARKETPLACES = (("addy-agent-skills", "addyosmani/agent-skills"), ("hallmark", "Nutlope/hallmark"),
                    ("design-plugins", "0xdesign/design-plugin"))
KIT_LOCAL = ("kit-core", "kit-code", "kit-design")  # plugins/<name>/ in this checkout; updated when its version moves
KIT_PLUGINS = ("agent-skills@addy-agent-skills", "kit-core@agent-kit", "kit-code@agent-kit", "kit-design@agent-kit",
               "hallmark@hallmark", "design-and-refine@design-plugins", "taste-skill@agent-kit",
               "vercel-react-skills@agent-kit")
# what installing each root pulls in (its dependencies in the kit's marketplace.json)
KIT_INSTALL = {"kit-code@agent-kit": ("agent-skills@addy-agent-skills", "kit-core@agent-kit"),
               "kit-design@agent-kit": ("agent-skills@addy-agent-skills", "kit-core@agent-kit", "hallmark@hallmark",
                                        "design-and-refine@design-plugins", "taste-skill@agent-kit"),
               "vercel-react-skills@agent-kit": ()}
RETIRED = {"agents": ("ui-builder.md", "ui-forge.md", "ui-forge-director.md", "ui-forge-assets.md",
                      "ui-forge-builder.md", "ui-forge-critic.md", "ui-forge-fx.md"),
           "skills": ("ui-change", "ui-forge")}
OLD_KIT = "new_ai_setup"  # the kit's former repo (docs/kit.md): nothing the hub uses may point into it
OLD_KIT_REPO = "milosanokklis-debug/" + OLD_KIT
SEMGREP = "1.183.0"  # the reviewer's and verifier's MCP server; update on purpose
PROBE_TIMEOUT = 20
AUTOCOMPACT_WINDOW = 250000
AUTOCOMPACT_MODELS = ("claude-opus-5-6", "claude-sonnet-5-6", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")


class Stop(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def parser():
    p = argparse.ArgumentParser(prog="opsctl setup", description="set up this OS user (new PC = its first user)")
    p.add_argument("--lane", required=True, choices=settings.LANES, help="this user's lane")
    p.add_argument("--user-only", action="store_true",
                   help="add this user to a PC that is already set up (machine prerequisites only checked)")
    p.add_argument("--github", action="append", default=[], metavar="OWNER/REPO=LOGIN",
                   help="map repos to a GitHub login (owner/* for an owner); repeatable")
    p.add_argument("--dry-run", action="store_true", help="print the plan and change nothing")
    p.add_argument("--no-pull", action="store_true",
                   help="leave this checkout as it is (opsctl update pulls, and rolls back, by itself)")
    return p


def under(path, home):
    path, home = os.path.realpath(path), os.path.realpath(home)
    return path == home or path.startswith(home + os.sep)


def local_client_version(cli, env, here):
    """The version of the checkout's own node_modules client when cli is it, else None (not ours to upgrade)."""
    mods = os.path.join(here, "node_modules")
    if not os.path.realpath(shutil.which(cli, path=env.get("PATH")) or cli).startswith(os.path.realpath(mods) + os.sep):
        return None
    try:
        with open(os.path.join(mods, "@ops-hub", "client", "package.json")) as f:
            return json.load(f).get("version")
    except (OSError, ValueError):
        return None


class Setup:
    cap = None  # `opsctl status` only: a ceiling on each probe's timeout

    def __init__(self, args, env, out, here=config.HERE):
        self.a, self.env, self.out, self.here = args, dict(env), out, here
        # git and gh must never ask for a password: sign-ins are the user's own next commands
        self.env.update(GIT_TERMINAL_PROMPT="0", GH_PROMPT_DISABLED="1")
        if getattr(args, "lane", None) == "hub":  # the hub lane is always the second instance `hub`
            self.env["OPSCTL_INSTANCE"] = "hub"
        instance.apply(self.env)
        self.inst = instance.name(self.env)
        self.enable = enabled_units(self.env)
        self.dry = args.dry_run
        self.home = env.get("HOME") or os.path.expanduser("~")
        self.user = device.user_name(env)
        self.cfg = env.get("XDG_CONFIG_HOME") or os.path.join(self.home, ".config")
        self.state = self.env.get("OPSCTL_STATE_DIR") or os.path.join(
            env.get("XDG_STATE_HOME") or os.path.join(self.home, ".local", "state"), "opsctl")
        self.changes, self.todo, self.failed = 0, 0, []
        self.stopped = False  # the migrate step stopped the listener; the units step starts it again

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
        if self.cap:  # `opsctl status` only: never wait longer than its deadline
            timeout = min(timeout, self.cap)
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
        settings.write_atomic(path, text, mode)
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
        return self._json(os.path.join(self.hub_home(), "ops-hub", "config.json"))

    def hub_home(self):
        """The ops-hub CLI's config home: the instance's own, else this user's."""
        return instance.hub_env(self.env).get("XDG_CONFIG_HOME") or self.cfg

    def stamp(self, key, value=None):
        p = os.path.join(self.state, "setup.json")
        d = self._json(p)
        if value is None:
            return d.get(key)
        d[key] = value
        self.write("stamp", p, json.dumps(d, indent=1, sort_keys=True) + "\n", 0o600)

    def _run(self, argv, **kw):
        """probe() as a subprocess.run-like callable (opsctl/revision.py)."""
        rc, out = self.probe(argv)
        return subprocess.CompletedProcess(argv, rc, out, "")

    def checkout_sha(self):
        rc, sha = self.probe(["git", "-C", self.here, "rev-parse", "HEAD"])
        return sha if rc == 0 and sha else None

    # steps --------------------------------------------------------------------------------------------------------
    def main(self):
        mode = "user-only (this PC is already set up)" if self.a.user_only else "full (first user on this PC)"
        self.out.write("setup: user %s, lane %s, mode %s%s\n" % (self.user, self.a.lane, mode,
                                                               ", dry run: nothing changes" if self.dry else ""))
        try:
            self.check_lane()
            self.check_checkout()
            for step in (self.prereqs, self.checkout, self.client, self.agents, self.skills, self.claude, self.claude_settings, self.claude_token,
                         self.github, self.prune, self.plugins, self.guard, self.tools, self.web_tools, self.imagegen, self.config, self.secrets, self.migrate, self.units, self.linger, self.device):
                step()
        except Stop as e:
            self.out.write("setup: %s\n" % e)
            return e.code
        except settings.SettingsError as e:
            self.out.write("setup: %s\n" % e)
            return 1
        finally:
            if self.stopped:  # a step after migrate failed: never leave the listener stopped
                self.start_listener()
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
                self.say("prereqs", "todo: %s not found; the other PC pieces (ops-qol-agents) need them once per PC "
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

    def checkout(self):
        if getattr(self.a, "no_pull", False):
            self.say("checkout", "ok: %s left as it is (--no-pull)" % self.here)
            return
        self._update("checkout", self.here)

    def _local_client_version(self, cli):
        return local_client_version(cli, self.env, self.here)

    def client(self):
        cli = config.hub_cli(self.env)
        if os.path.isabs(cli) and os.access(cli, os.X_OK) or shutil.which(cli, path=self.env.get("PATH")):
            have = self._local_client_version(cli)
            if have in (None, CLIENT_VERSION):
                self.say("client", "ok: ops-hub client %s" % cli)
                return
            self.say("client", "client %s is %s, want %s" % (cli, have, CLIENT_VERSION))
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
        changed |= self.remove_retired("agents")
        if not changed:
            self.say("agents", "ok: %s" % d)

    def skills(self):
        """Every skills/<name>/ tree of this checkout to ~/.claude/skills/<name>/; other skills there are left alone,
        except RETIRED ones."""
        src, d = os.path.join(self.here, "skills"), os.path.join(self.home, ".claude", "skills")
        changed = False
        for root, dirs, files in os.walk(src):
            dirs.sort()
            for n in sorted(files):
                p = os.path.join(root, n)
                with open(p) as f:
                    changed |= self.write("skills", os.path.join(d, os.path.relpath(p, src)), f.read())
        changed |= self.remove_retired("skills")
        if not changed:
            self.say("skills", "ok: %s" % d)

    def remove_retired(self, step):
        """Remove this step's RETIRED copies from ~/.claude/<step>/. True when one was (or would be) removed."""
        found = [p for p in (os.path.join(self.home, ".claude", step, n) for n in RETIRED[step]) if os.path.lexists(p)]
        for p in found:
            if self.dry:
                self.say(step, "would remove: " + p)
                continue
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p)
            else:
                os.remove(p)
            self.say(step, "removed: " + p)
            self.changes += 1
        return bool(found)

    def _plugin_json(self, *args):
        rc, out = self.probe(["claude", "plugin"] + list(args) + ["--json"], timeout=120)
        try:
            return json.loads(out) if rc == 0 else None
        except ValueError:
            return None

    def is_here(self, market):
        """True when a `marketplace list` entry is a directory source at this checkout."""
        return bool(market) and market.get("source") == "directory" and \
            os.path.realpath(market.get("path") or "/") == os.path.realpath(self.here)

    def scratch(self, path):
        """A path under /tmp, outside this home and this checkout (tests run in a temp home)."""
        path = os.path.normpath(path) if isinstance(path, str) else ""
        return (path == "/tmp" or path.startswith("/tmp/")) and \
            not under(path, self.home) and not under(path, self.here)

    def prune(self):
        """Plugin registry entries that point into /tmp scratch dirs are dropped, so no session loads a plugin from
        one: marketplaces with a /tmp directory source (`claude plugin marketplace remove`) and installed_plugins.json
        entries whose projectPath is under /tmp (the CLI cannot uninstall for a project dir that is gone). Only the
        registry entries go; no file under /tmp is deleted."""
        d = os.path.join(self.home, ".claude")
        extra = self._json(os.path.join(d, "settings.json")).get("extraKnownMarketplaces")
        sources = [(n, (e or {}).get("source")) for n, e in (extra.items() if isinstance(extra, dict) else ())
                   if isinstance(e, dict)]
        sources += [(m.get("name"), m) for m in self._plugin_json("marketplace", "list") or () if isinstance(m, dict)]
        gone = sorted({n for n, s in sources if isinstance(n, str) and isinstance(s, dict) and
                       s.get("source") == "directory" and self.scratch(s.get("path"))})
        for n in gone:
            self.run("prune", ["claude", "plugin", "marketplace", "remove", n])
        path = os.path.join(d, "plugins", "installed_plugins.json")
        try:
            with open(path) as f:
                reg = json.load(f)
            mode = stat.S_IMODE(os.stat(path).st_mode)
        except FileNotFoundError:
            reg, mode = {"plugins": {}}, None
        except (OSError, ValueError):
            reg = None
        plugins = reg.get("plugins") if isinstance(reg, dict) else None
        if not (isinstance(plugins, dict) and all(isinstance(v, list) for v in plugins.values())):
            self.owner("prune", "fix %s (not valid JSON, or not a plugins map of lists): setup drops its /tmp entries "
                                "only from the expected shape" % path)
            return
        dropped = []
        for pid, entries in list(plugins.items()):
            keep = [e for e in entries if not (isinstance(e, dict) and self.scratch(e.get("projectPath")))]
            dropped += ["%s %s" % (pid, e["projectPath"]) for e in entries if e not in keep]
            if not keep:
                del plugins[pid]
            elif len(keep) < len(entries):
                plugins[pid] = keep
        if dropped and self.dry:
            self.say("prune", "would drop from %s: %s" % (path, ", ".join(dropped)))
        elif dropped:
            settings.write_atomic(path, json.dumps(reg, indent=2) + "\n", mode)
            self.changes += 1
            self.say("prune", "dropped from %s: %s" % (path, ", ".join(dropped)))
        elif not gone:
            self.say("prune", "ok: no plugin entry points into /tmp")

    def plugins(self):
        """The kit's plugins enabled at user scope, with agent-kit registered from this checkout. Any other
        marketplace already known (any source) is never added again: `marketplace add` would repoint it."""
        rows = self._plugin_json("list")
        if not isinstance(rows, list):
            self.owner("plugins", "`claude plugin list` did not answer; check that `claude` runs, then run setup again")
            return
        markets = self._plugin_json("marketplace", "list")
        if not isinstance(markets, list):  # unknown: adding could repoint a marketplace the user already has
            self.owner("plugins", "`claude plugin marketplace list` did not answer; check that `claude` runs, then "
                                  "run setup again")
            return
        known = {m.get("name"): m for m in markets if isinstance(m, dict)}
        kit = known.get(KIT_MARKET)
        if not self.is_here(kit):
            if kit:
                self.say("plugins", "%s points at %s, not this checkout" % (
                    KIT_MARKET, kit.get("path") or kit.get("repo") or kit.get("url") or kit.get("source")))
            if not (self.run("plugins", ["claude", "plugin", "marketplace", "add", self.here]) and
                    self.run("plugins", ["claude", "plugin", "marketplace", "update", KIT_MARKET])):
                return
        for name, repo in KIT_MARKETPLACES:
            if name in known:
                continue
            if not self.run("plugins", ["claude", "plugin", "marketplace", "add", repo]):
                self.failed.remove("plugins")  # network or GitHub, not a fault in setup: the owner's step
                self.owner("plugins", "github.com/%s (a public marketplace) could not be added; check the network "
                                      "and GitHub, then run setup again" % repo)
                return
        user = [r for r in rows if isinstance(r, dict) and r.get("scope") == "user"]
        have = {r.get("id"): bool(r.get("enabled")) for r in user}
        installed = {r.get("id"): r.get("version") for r in user}
        for name in KIT_LOCAL:
            pid = "%s@%s" % (name, KIT_MARKET)
            want = self._json(os.path.join(self.here, "plugins", name, ".claude-plugin", "plugin.json")).get("version")
            if installed.get(pid) and installed[pid] != want:
                self.say("plugins", "%s %s, this checkout has %s" % (pid, installed[pid], want))
                self.run("plugins", ["claude", "plugin", "update", pid, "--scope", "user"])
        if all(have.get(p) for p in KIT_PLUGINS):
            self.say("plugins", "ok: %s enabled for this user" % ", ".join(KIT_PLUGINS))
            return
        missing = [p for p in KIT_PLUGINS if p not in have]
        roots = [p for p in missing if p in KIT_INSTALL]
        pulled = {d for r in roots for d in KIT_INSTALL[r]}
        for p in roots + [p for p in missing if p not in KIT_INSTALL and p not in pulled]:
            if not self.run("plugins", ["claude", "plugin", "install", p, "--scope", "user"]):
                return
        for p in KIT_PLUGINS:
            if p in have and not have[p]:
                self.run("plugins", ["claude", "plugin", "enable", p, "--scope", "user"])

    def _old_kit(self, src):
        """The path or repo a marketplace source dict points at when that is in the kit's former repo, else None."""
        if not isinstance(src, dict):
            return None
        if src.get("repo") == OLD_KIT_REPO or OLD_KIT_REPO in (src.get("url") or ""):
            return src.get("repo") or src["url"]
        return src.get("path") if self._in_old_kit(src.get("path")) else None

    def _in_old_kit(self, path):
        return isinstance(path, str) and OLD_KIT in os.path.realpath(path).split(os.sep)

    def guard(self):
        """Nothing the hub uses points into the kit's former repo: agent-kit's source, the user-scope kit plugins'
        install paths, and symlinks in ~/.claude/agents and ~/.claude/skills. Other marketplaces there: info only."""
        d = os.path.join(self.home, ".claude")
        known_p = os.path.join(d, "plugins", "known_marketplaces.json")
        settings_p = os.path.join(d, "settings.json")
        found = []
        for name, entry in sorted(self._json(known_p).items()):
            hit = self._old_kit(entry.get("source") if isinstance(entry, dict) else None)
            if hit and name == KIT_MARKET:
                found.append("%s source in %s: %s" % (name, known_p, hit))
            elif hit:
                self.say("guard", "info: marketplace %s points at %s (not used by the hub)" % (name, hit))
        extra = self._json(settings_p).get("extraKnownMarketplaces")
        entry = extra.get(KIT_MARKET) if isinstance(extra, dict) else None
        hit = self._old_kit(entry.get("source") if isinstance(entry, dict) else None)
        if hit:
            found.append("%s in extraKnownMarketplaces in %s: %s" % (KIT_MARKET, settings_p, hit))
        installed = self._json(os.path.join(d, "plugins", "installed_plugins.json")).get("plugins")
        for pid in KIT_PLUGINS:
            for e in (installed.get(pid) if isinstance(installed, dict) else None) or []:
                if isinstance(e, dict) and e.get("scope") == "user" and self._in_old_kit(e.get("installPath")):
                    found.append("%s installPath: %s" % (pid, e["installPath"]))
        for sub in ("agents", "skills"):
            top = os.path.join(d, sub)
            links = [top] + [os.path.join(top, n) for n in (sorted(os.listdir(top)) if os.path.isdir(top) else [])]
            found += ["symlink %s -> %s" % (p, os.path.realpath(p)) for p in links
                      if os.path.islink(p) and self._in_old_kit(p)]
        if not found:
            self.say("guard", "ok: nothing the hub uses points into %s" % OLD_KIT)
            return
        for f in found:
            note = " (a real run repoints agent-kit first)" if self.dry and f.startswith(KIT_MARKET + " ") else ""
            self.say("guard", "%s points into %s%s" % (f, OLD_KIT, note))
        if not self.dry:
            self.failed.append("guard")

    def tools(self):
        """The kit's CLI tools at their pinned versions: semgrep (a uv tool; without uv, the owner's step) and
        CodeGraph (npm, for the codebase map)."""
        if self.has("semgrep", SEMGREP):
            self.say("tools", "ok: semgrep " + SEMGREP)
        elif shutil.which("uv", path=self.env.get("PATH")):
            self.run("tools", ["uv", "tool", "install", "semgrep==" + SEMGREP])
        else:
            self.owner("tools", "install uv (https://docs.astral.sh/uv/), then run setup again: it installs semgrep==%s"
                       % SEMGREP)
        if os.path.exists(codemap.binary(self.home)) and self.has(codemap.tool(self.home), codemap.VERSION):
            self.say("tools", "ok: codegraph " + codemap.VERSION)
        elif not self.run("tools", ["npm", "install", "--ignore-scripts", "--prefix", codemap.prefix(self.home),
                                    "%s@%s" % (codemap.PACKAGE, codemap.VERSION)]):
            self.failed.remove("tools")  # network or npm, not a fault in setup: work goes on without a map
            self.owner("tools", "CodeGraph (the codebase map) could not be installed; check the network and npm, then "
                                "run setup again")
            return
        try:
            self.write("tools", codemap.tool(self.home), codemap.shim(self.home), 0o755)
        except OSError as e:
            self.owner("tools", "the codegraph command could not be written (%s); fix that, then run setup again" % e)

    def has(self, cmd, version):
        rc, out = self.probe([cmd, "--version"], timeout=60)
        return rc == 0 and version in out.split()

    def web_tools(self):
        """agent-browser and Lightpanda for `opsctl web`, at their pins under ~/.local. A failure only warns: agents
        fall back to Chrome or WebFetch."""
        from opsctl import web  # web -> jobcli -> footprint -> setup
        step, local = "web-tools", os.path.join(self.home, ".local")
        have_ab = web.AGENT_BROWSER in self.probe(["agent-browser", "--version"])[1].split()
        have_lp = web.LIGHTPANDA in self.probe(["env", "LIGHTPANDA_DISABLE_TELEMETRY=true", "lightpanda", "version"])[1].split()
        if have_ab and have_lp:
            self.say(step, "ok: agent-browser %s, lightpanda %s" % (web.AGENT_BROWSER, web.LIGHTPANDA))
        if not have_ab:
            self.run_optional(step, ["npm", "install", "--global", "--prefix", local, "agent-browser@" + web.AGENT_BROWSER])
        if not have_lp:
            try:
                self.lightpanda(step, os.path.join(local, "bin"), web.LIGHTPANDA, web.LIGHTPANDA_ASSETS)
            except OSError as e:
                self.say(step, "warn: Lightpanda not installed: %s" % e)

    def lightpanda(self, step, bin_dir, version, assets):
        if platform.machine() not in assets:
            self.say(step, "warn: no pinned Lightpanda for %s; pages are read with Chrome" % platform.machine())
            return
        asset, sha = assets[platform.machine()]
        fetch = ["gh", "release", "download", version, "-R", "lightpanda-io/browser", "-p", asset, "-D"]
        if self.dry:
            self.run_optional(step, fetch + [bin_dir])
            return
        os.makedirs(bin_dir, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=bin_dir, prefix=".lightpanda-") as d:
            if not self.run_optional(step, fetch + [d]):
                return
            got = os.path.join(d, asset)
            with open(got, "rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != sha:
                    self.say(step, "warn: %s does not have the recorded SHA-256; not installed" % asset)
                    return
            os.chmod(got, 0o755)
            os.replace(got, os.path.join(bin_dir, "lightpanda"))

    def run_optional(self, step, argv):
        """run(), but a failure warns and does not fail setup."""
        ok = self.run(step, argv)
        if not ok:
            self.failed.remove(step)
            self.say(step, "warn: not installed; `opsctl web` falls back until a later setup installs it")
        return ok

    def imagegen(self):
        """The hosted image generator (opsctl/imagegen.py), for a job that needs Figma image generation: optional."""
        st = imagegen.state(lambda: self.probe(["claude", "mcp", "list"], timeout=60))
        if st == "signed-in":
            self.say("imagegen", "ok: Figma image generation signed in")
        elif st == "unknown":
            self.say("imagegen", "could not check (`claude mcp list` failed); optional")
        else:
            self.say("imagegen", "optional, for a job that needs Figma image generation: open %s and %s"
                     % (imagegen.SIGNIN_URL, imagegen.STEP))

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

    def claude_settings(self):
        """The standard Claude settings for every lane user, merged into ~/.claude/settings.json: advisor off, one
        auto-compact window. Every other key stays; an unreadable or oddly shaped file is left for the owner."""
        path = os.path.join(self.home, ".claude", "settings.json")
        mode = 0o600
        try:
            with open(path) as f:
                d = json.load(f)
            mode = stat.S_IMODE(os.stat(path).st_mode)
        except FileNotFoundError:
            d = {}
        except (OSError, ValueError):
            d = None
        old = json.dumps(d)
        if isinstance(d, dict):
            d.pop("advisorModel", None)
            env = d.setdefault("env", {})
            ms = d.setdefault("modelSettings", {})
            entries = [ms.setdefault(m, {}) for m in AUTOCOMPACT_MODELS] if isinstance(ms, dict) else []
            if all(isinstance(x, dict) for x in (env, ms, *entries)):
                env["CLAUDE_CODE_DISABLE_ADVISOR_TOOL"] = "1"
                for e in entries:
                    e["autoCompactWindow"] = AUTOCOMPACT_WINDOW
                if json.dumps(d) == old:
                    self.say("claude-settings", "ok: " + path)
                else:
                    self.write("claude-settings", path, json.dumps(d, indent=2) + "\n", mode)
                return
        self.owner("claude-settings", "fix %s (not valid JSON, or env/modelSettings is not an object), then run setup "
                                      "again" % path)

    def has_token(self):
        """True: stored; False: none (exit 1); None: the keychain did not answer (a locked keyring hangs)."""
        rc = self.probe(claude.TOKEN_LOOKUP, quiet=True, timeout=claude.TOKEN_TIMEOUT)[0]
        return None if rc == 124 else rc == 0

    def token_text(self):
        t = self.has_token()
        if t:
            return "token in keychain"
        if claude.read_token_file(self.env):
            return "token found (file)"
        if t is None:
            return "keychain did not answer (locked? unlock it, or log in once)"
        return "no token in keychain"

    def claude_token(self):
        t = self.has_token()
        if t:
            self.say("claude-token", "ok: a Claude token is in this user's keychain")
        elif claude.read_token_file(self.env):
            self.say("claude-token", "ok: a Claude token is in %s" % claude.token_file(self.env))
        elif t is None:
            self.owner("claude-token", "unlock this user's keychain (log in to the desktop once), then run setup again")
        else:
            self.owner("claude-token", "run `claude setup-token`, then `secret-tool store --label=claude %s` and "
                                      "paste the token at its prompt (this user's keychain)" % " ".join(claude.TOKEN_LOOKUP[2:]))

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
        if self.inst:
            want["work_root"] = "~/code-" + self.inst
        p = settings.path(self.env)
        if all(cur[k] == v for k, v in want.items()) and os.path.exists(p):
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

    def old_folder(self):
        """The folder of the old setup this checkout sits in (<folder>/projects/ops-controller, with a plugin
        marketplace), when it is under this home; else None."""
        cand = os.path.dirname(os.path.dirname(self.here))
        if os.path.isfile(os.path.join(cand, ".claude-plugin", "marketplace.json")) and under(cand, self.home):
            return cand
        return None

    def migrate(self):
        """An earlier version's leftovers: its setup stamps and a run of the removed v1 loop in state.json. The
        listener is stopped first (it writes state.json too) and started again by the units step."""
        stamps_p = os.path.join(self.state, "setup.json")
        stamps = self._json(stamps_p)
        old_stamps = [k for k in ("kit_setup", "plugins") if k in stamps]
        st = self._json(os.path.join(self.state, state.FILE))
        v1 = st.get("run") if isinstance(st.get("run"), dict) else None
        folder = self.old_folder()
        if folder:
            self.say("migrate", "ok: %s (the old setup's folder) is no longer needed by opsctl and is left as it "
                                "is, but this checkout inside it is what the units run: to free the folder, clone "
                                "ops-controller to ~/code/ops-controller and run ./install.sh there (the plugins "
                                "step keeps the kit's plugins the Builders use)"
                     % folder)
        if not old_stamps and not v1:
            if not folder:
                self.say("migrate", "ok: nothing from an earlier version")
            return
        if self.dry:
            self.say("migrate", "would stop opsctl-listen.service, drop the old setup stamps%s, then start it again"
                     % (" and park the v1 run of job %s" % (v1.get("job") or {}).get("id") if v1 else ""))
            return
        if self.probe(["systemctl", "--user", "is-active", self.enable[0]])[1] in ("active", "activating", "reloading"):
            if not self.run("migrate", ["systemctl", "--user", "stop", self.enable[0]]):
                raise Stop(1, "could not stop %s, so nothing was migrated (it writes state.json too); stop it "
                              "with `systemctl --user stop %s`, then run setup again" % (self.enable[0], self.enable[0]))
            self.stopped = True
        if old_stamps:
            for k in old_stamps:
                del stamps[k]
            self.write("migrate", stamps_p, json.dumps(stamps, indent=1, sort_keys=True) + "\n", 0o600)
        if v1:
            jid = (v1.get("job") or {}).get("id")
            cur = state.load(self.state)
            cur["v1_run"] = cur.pop("run", None) or v1
            state.save(self.state, cur)
            self.changes += 1
            self.say("migrate", "moved: the v1 run of job %s (opsctl run is gone). Its hub lease expires and the "
                                "hub retries or fails it; to finish the work, create it again as a coding job on "
                                "the website" % jid)

    def units(self):
        d = os.path.join(self.cfg, "systemd", "user")
        opsctl = os.path.join(self.here, "bin", "opsctl")
        written = False
        src = os.path.join(self.here, "systemd")
        for n in sorted(os.listdir(src)):
            if ("@" in n) != bool(self.inst) and not (n.startswith("opsctl-update.") and not os.path.exists(os.path.join(d, n))):
                continue  # each instance writes its own units; a named one also the update units when missing
            with open(os.path.join(src, n)) as f:
                text = f.read().replace("@OPSCTL@", opsctl).replace("@PATH@", self.env.get("PATH", ""))
            written |= self.write("units", os.path.join(d, n), text)
        sha = self.checkout_sha()
        new_code = bool(sha) and self.stamp("checkout") != sha
        was_on = self.probe(["systemctl", "--user", "is-active", self.enable[0]])[0] == 0
        stale, why = False, ""
        if was_on and sha and not (written or new_code):  # the stamp is no proof: the process may predate HEAD
            stale, why = revision.stale(self.state, sha, revision.head(self.here, self._run)[1], self._run,
                                        unit=self.enable[0])
        ok = True
        if written:
            self.run("units", ["systemctl", "--user", "daemon-reload"])
        off = list(self.enable) if written else [
            u for u in self.enable if self.probe(["systemctl", "--user", "is-enabled", u])[0] != 0]
        if off:
            ok = self.run("units", ["systemctl", "--user", "enable", "--now"] + off)
        if self.stopped:
            ok = self.start_listener() and ok
        elif was_on and (written or new_code or stale):
            if stale:
                self.say("units", "restart: opsctl-listen runs %s, HEAD is %s" % (why, sha[:12]))
            ok = self.run("units", ["systemctl", "--user", "try-restart", self.enable[0]]) and ok  # agents keep running
        elif not off:
            self.say("units", "ok: %s enabled in %s" % (" ".join(self.enable), d))
        if new_code and ok and not self.dry:
            self.stamp("checkout", sha)

    def start_listener(self):
        """Start the listener the migrate step stopped (also when a later step failed)."""
        self.stopped = False
        return self.run("units", ["systemctl", "--user", "start", self.enable[0]])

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
                self.say("device", "would run: ops-hub keygen (the private key goes to %s)" % (
                    "a 0600 file under " + self.hub_home() if self.inst else "this user's keychain"))
            else:
                self.say("device", "run: ops-hub keygen")
                self.changes += 1
                rc, pub, err, exists = device.keygen(cli, self.env)
                if exists:
                    self.owner("device", "a key exists but setup never saw its public key: run `ops-hub keygen "
                                        "--force` (the device is not registered yet), then run setup again")
                    return
                if rc != 0:
                    self.say("device", "failed: ops-hub keygen: %s" % (err or "exit %d" % rc))
                    self.failed.append("device")
                    return
                if not pub:
                    self.say("device", "failed: ops-hub keygen gave no public key")
                    self.failed.append("device")
                    return
        if pub:
            text = json.dumps({"name": name, "lane": self.a.lane, "public_key": pub}, indent=1, sort_keys=True)
            self.write("device", df, text + "\n", 0o600)
        url = self.env.get("OPS_HUB_URL") or self.hub_config().get("url") or "<hub url>"
        prefix = "XDG_CONFIG_HOME=%s OPS_HUB_KEY_STORE=file " % self.hub_home() if self.inst else ""
        self.owner("device", "register this user's device on the website (Devices): name %s, lane %s, public key %s; "
                            "then run `%sops-hub set-device <device id> --url %s`"
                  % (name, self.a.lane, pub or "<from ops-hub keygen>", prefix, url))


def main(argv, env=os.environ, out=None):
    import sys
    args = parser().parse_args(argv)
    return Setup(args, env, out or sys.stdout).main()


def user_status(env=os.environ, deadline=None):
    """This OS user's setup, from local files and read-only checks only (no hub call; no token value).


    With a deadline (`opsctl status`) the probes run concurrently, each capped at the deadline; one that has not
    answered shows as unknown. Without it (setup) they run one after the other with their usual timeouts."""
    from opsctl import footprint, status
    s = Setup(argparse.Namespace(lane=None, user_only=False, github=[], dry_run=True), env, None)
    try:
        conf = settings.load(env)
        lane = conf["lane"] or "not set"
    except settings.SettingsError as e:
        conf, lane = settings.DEFAULTS, "unreadable (%s)" % e
    name, reg = device.device_name(env), s.hub_config().get("device_id")
    gh = conf["github"]
    maps = ", ".join("%s=%s" % kv for kv in sorted(gh["accounts"].items()))
    if deadline:
        s.cap = deadline
    jobs = [lambda: s.claude_account(), lambda: s.token_text(), lambda: s.gh_user(),
            lambda: s.probe(["loginctl", "show-user", s.user, "--property=Linger", "--value"])]
    jobs += [(lambda u=u: s.probe(["systemctl", "--user", "is-active", u])) for u in s.enable]
    jobs.append(lambda: footprint.scan(s))
    if deadline:
        res = status.par(jobs, deadline)
    else:
        res = [j() for j in jobs]
    acct, token, who, linger = res[:4]
    token = token or "keychain did not answer"
    units = []
    for u, r in zip(s.enable, res[4:-1]):
        rc, st = r or (None, "")
        units.append("%s %s" % (u, st or ("active" if rc == 0 else "unknown")))
    rc, linger = linger or (None, "")
    outside, personal = res[-1] or (["unknown (the scan failed or timed out)"], [])
    return "\n".join([
        "user: %s" % s.user,
        "lane: %s" % lane,
        "device: %s" % ("%s registered as %s" % (name, reg) if reg else "not registered (%s; run opsctl setup)" % name),
        "claude: %s, %s" % (acct or "not signed in", token),
        "github: %s (default for unmapped repos: %s%s)" % (who or "not signed in", gh["default"] or "none",
                                                          "; " + maps if maps else ""),
        "units: %s" % ", ".join(units),
        "linger: %s" % ("on" if rc == 0 and linger == "yes" else "off"),
        "outside: %s" % ("; ".join(outside) or "none"),
        "personal: %s (not used by the hub)" % "; ".join(personal) if personal else "personal: none",
    ])
