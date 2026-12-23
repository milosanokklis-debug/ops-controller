"""`opsctl browser setup|check|allow|off`: the Chrome profile the owner lets this lane's Devops drive.

The owner's choice lives in `browser.json` (0600) next to this instance's settings.json. No file: the lane has no
browser. Only the owner runs these commands; they refuse inside an agent's session. Devops drives the profile with
`opsctl job browser` (opsctl/browser_session.py).
"""
import argparse
import json
import os
import re
import shlex
import sys

from opsctl import instance, settings

SITES = ("github.com",)
# Page assets only (GET, never a page of their own).
ASSETS = {"github.com": ("github.githubassets.com", "avatars.githubusercontent.com", "camo.githubusercontent.com")}
# Read 2026-12-21: https://www.anthropic.com/legal/consumer-terms section 3, https://www.cloudflare.com/terms/ 2.2.1(e)
BARRED = {
    "claude.ai": "Anthropic's Consumer Terms (section 3) bar access through automated means",
    "claude.com": "Anthropic's Consumer Terms (section 3) bar access through automated means",
    "cloudflare.com": "Cloudflare's Self-Serve Agreement (2.2.1(e)) bars scripts that generate automated requests",
}
_HOST = re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]\Z")
_PROFILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,63}\Z")
DESKTOP = ("XDG_CURRENT_DESKTOP", "DESKTOP_SESSION", "KDE_SESSION_VERSION", "KDE_FULL_SESSION")


class Unusable(Exception):
    """Why the lane's browser cannot be used: a state name, a sentence and the owner's fix step."""

    def __init__(self, state, text, fix):
        super().__init__("%s Fix: %s" % (text, fix))
        self.state, self.text, self.fix = state, text, fix


def path(env=os.environ):
    return os.path.join(os.path.dirname(settings.path(env)), "browser.json")


def command(env, args):
    """`opsctl browser <args>` as the owner's plain shell must run it to act on env's instance."""
    n = instance.name(env)
    return ("OPSCTL_INSTANCE=%s " % n if n else "") + "opsctl browser " + args


def load(env=os.environ):
    """This lane's {user_data_dir, profile, sites, desktop}, or None when the owner set none. Unusable when the file
    cannot be trusted."""
    try:
        with open(path(env)) as f:
            c = json.load(f)
        sound = (isinstance(c, dict) and isinstance(c["user_data_dir"], str) and os.path.isabs(c["user_data_dir"])
                 and isinstance(c["profile"], str) and _PROFILE.match(c["profile"])
                 and isinstance(c["sites"], list) and not any(site_problem(s) for s in c["sites"])
                 and isinstance(c["desktop"], dict)
                 and all(k in DESKTOP and isinstance(v, str) for k, v in c["desktop"].items()))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError):
        sound = False
    if not sound:
        raise Unusable("config-unreadable", "The lane's browser.json cannot be read.",
                       "run `%s`, then `%s` again." % (command(env, "off"), command(env, "setup")))
    return c


def sites(config):
    """The hosts whose pages the automated session may open."""
    return list(SITES) + [s for s in config["sites"] if s not in SITES]


def site_problem(host):
    """Why host cannot be on the allowlist, or None."""
    if not isinstance(host, str) or not _HOST.match(host):
        return "not a plain host name such as example.com"
    return next(("its terms do not allow it: %s" % why for d, why in BARRED.items()
                 if host == d or host.endswith("." + d)), None)


def _overlap(a, b):
    a, b = os.path.realpath(a), os.path.realpath(b)
    return os.path.commonpath([a, b]) in (a, b)


def _default_dirs(env):
    home = env.get("HOME") or os.path.expanduser("~")
    bases = {os.path.join(home, ".config"), env.get("XDG_CONFIG_HOME"), env.get("CHROME_CONFIG_HOME")} - {None, ""}
    names = ("google-chrome", "google-chrome-beta", "google-chrome-unstable", "chromium")
    return [os.path.join(b, n) for b in sorted(bases) for n in names] + [
        os.path.join(home, "snap", "chromium", "common", "chromium")]


def sign_in_step(env):
    """The fix for a profile Chrome will not automate: a data dir of the lane's own, signed in to once."""
    home = env.get("HOME") or os.path.expanduser("~")
    try:
        lane = settings.load(env)["lane"]
    except settings.SettingsError:
        lane = None
    d = os.path.join(home, ".local", "share", "opsctl-browser", lane or instance.name(env) or "default")
    return ("run `mkdir -p %s && google-chrome --user-data-dir=%s`, sign in to the sites once, close that Chrome, then "
            "run `%s`." % (shlex.quote(d), shlex.quote(d),
                           command(env, "setup --user-data-dir %s --profile-name Default" % shlex.quote(d))))


def usable_dir(env, config):
    """Raise Unusable unless the configured profile is this lane's alone, not Chrome's default and this user's own."""
    d, name = config["user_data_dir"], config["profile"]
    used = (d, os.path.join(d, name))
    for e in instance.sibling_envs(env):
        try:
            other = load(e)
        except Unusable:
            raise Unusable("config-unreadable", "The browser.json of another lane (instance %s) cannot be read."
                           % (instance.name(e) or "default"), "repair that lane's browser setup first.")
        if other and any(_overlap(u, other["user_data_dir"]) for u in used):
            raise Unusable("other-lane", "That Chrome data dir belongs to another lane.",
                           "give each lane a data dir of its own: " + sign_in_step(env))
    if any(_overlap(u, x) for u in used for x in _default_dirs(env)):
        raise Unusable("default-dir", "Chrome refuses automation on its default data dir (since Chrome 136).",
                       sign_in_step(env))
    try:
        owners = {os.stat(p).st_uid for p in used}
    except PermissionError:
        owners = {None}
    except OSError:
        raise Unusable("no-profile", "The Chrome data dir or the profile folder in it does not exist.",
                       "check both on chrome://version (Profile Path), or " + sign_in_step(env))
    if owners != {os.getuid()}:
        raise Unusable("other-user", "That Chrome profile belongs to another OS user.",
                       "use a profile of this OS user (file permissions stay as they are): " + sign_in_step(env))


def deny_paths(env):
    """The browser.json and data dir of every instance of this user: no agent reads them."""
    out = []
    for e in [env] + instance.sibling_envs(env):
        try:
            with open(path(e)) as f:
                c = json.load(f)
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            c = None
        out.append(path(e))
        if isinstance(c, dict) and isinstance(c.get("user_data_dir"), str):  # also of a config load() rejects
            out.append(c["user_data_dir"])
    return out


def _save(env, config):
    settings.write_atomic(path(env), json.dumps(config, indent=1, sort_keys=True) + "\n")


def parser():
    p = argparse.ArgumentParser(prog="opsctl browser", description="owner only: the Chrome profile this lane's "
                                "Devops may drive (none set: no browser)")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup", help="name the profile; run it in the desktop session where you signed in")
    s.add_argument("--user-data-dir", required=True, help="Chrome's data dir (not its default one)")
    s.add_argument("--profile-name", required=True, help="the profile's folder in it, e.g. Default")
    c = sub.add_parser("check", help="is the profile usable, and signed in to each allowed site?")
    c.add_argument("--json", action="store_true")
    sub.add_parser("allow", help="add a site to the automated session's allowlist").add_argument("site")
    sub.add_parser("off", help="forget the profile and the added sites (the profile itself is not touched)")
    return p


def main(argv, env=None, out=None):
    env, out = os.environ if env is None else env, out or sys.stdout
    if env.get("OPSCTL_ROLE") or env.get("OPSCTL_JOB_ID"):
        out.write("opsctl browser: refused: only the owner runs this, in his own shell\n")
        return 2
    try:
        args = parser().parse_args(argv)
    except SystemExit as e:
        return e.code
    try:
        return COMMANDS[args.cmd](args, env, out)
    except Unusable as e:
        out.write("opsctl browser: %s\n" % e)
        return 2


def _setup(args, env, out):
    if not os.path.isabs(args.user_data_dir) or not _PROFILE.match(args.profile_name):
        out.write("opsctl browser: --user-data-dir must be an absolute path and --profile-name a folder name\n")
        return 2
    old = load(env) or {"sites": []}
    config = {"user_data_dir": os.path.realpath(args.user_data_dir), "profile": args.profile_name,
              "sites": old["sites"], "desktop": {k: env[k] for k in DESKTOP if env.get(k)}}
    usable_dir(env, config)
    _save(env, config)
    out.write("saved for this lane; now run `%s`\n" % command(env, "check"))
    return 0


def _check(args, env, out):
    from opsctl import browser_session
    r = {"state": "usable", "text": "Devops can use this lane's Chrome profile.", "fix": "", "sites": {}}
    try:
        config = load(env)
        if config is None:
            raise Unusable("not-set", "This lane has no browser.", sign_in_step(env))
        browser_session.preflight(env, config)
        r["sites"] = browser_session.signed_in(env, config)
    except Unusable as e:
        r.update(state=e.state, text=e.text, fix=e.fix)
    except browser_session.Failed as e:
        r.update(state="failed", text="Chrome did not work with this profile: %s." % e,
                 fix="run `%s` again; if it stays, set the lane up anew: %s" % (command(env, "check"), sign_in_step(env)))
    if args.json:
        out.write(json.dumps(r) + "\n")
    else:
        out.write("%s: %s\n" % (r["state"], r["text"]) + (r["fix"] and "Fix: %s\n" % r["fix"]))
        for site, said in r["sites"].items():
            out.write("%s: %s\n" % (site, said))
        if "signed out" in r["sites"].values():
            out.write("Fix: open the profile in Chrome in this desktop session, sign in there, close it, check again\n")
    return 0 if r["state"] == "usable" else 2


def _allow(args, env, out):
    config = load(env)
    if config is None:
        raise Unusable("not-set", "This lane has no browser.", sign_in_step(env))
    host = args.site.lower()
    why = site_problem(host)
    if why:
        out.write("opsctl browser: %r refused: %s\n" % (args.site, why))
        return 2
    if host not in sites(config):
        config["sites"].append(host)
        _save(env, config)
    out.write("allowed: %s\n" % ", ".join(sites(config)))
    return 0


def _off(args, env, out):
    try:
        os.remove(path(env))
    except FileNotFoundError:
        pass
    out.write("this lane has no browser now\n")
    return 0


COMMANDS = {"setup": _setup, "check": _check, "allow": _allow, "off": _off}
