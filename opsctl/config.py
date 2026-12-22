"""Where things live. Env: OPSCTL_STATE_DIR, OPS_HUB_CLI."""
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def state_dir(env=os.environ):
    home = env.get("HOME") or os.path.expanduser("~")
    d = env.get("OPSCTL_STATE_DIR") or os.path.join(
        env.get("XDG_STATE_HOME") or os.path.join(home, ".local", "state"), "opsctl")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def logs_dir(state_dir):
    """Where the listener's launcher writes the agents' run logs."""
    return os.path.join(state_dir, "logs")


def context_dir(env=os.environ):
    """The lane's required-context folder: `context` next to the settings file (each lane is its own user)."""
    from opsctl import settings
    return os.path.join(os.path.dirname(settings.path(env)), "context")


def hub_cli(env=os.environ):
    """The ops-hub CLI: OPS_HUB_CLI, else ops-hub on PATH, else this repo's node_modules/.bin/ops-hub."""
    if env.get("OPS_HUB_CLI"):
        return env["OPS_HUB_CLI"]
    import shutil
    if shutil.which("ops-hub", path=env.get("PATH")):
        return "ops-hub"
    local = os.path.join(HERE, "node_modules", ".bin", "ops-hub")
    return local if os.path.exists(local) else "ops-hub"


def hub_url(env):
    """The hub's https url: OPS_HUB_URL, else the url in the ops-hub CLI's own config; None when neither has one."""
    url = env.get("OPS_HUB_URL")
    if not url:
        base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"), ".config")
        try:
            with open(os.path.join(base, "ops-hub", "config.json")) as f:
                url = json.load(f).get("url")
        except (OSError, ValueError, AttributeError):
            return None
    return url.rstrip("/") if isinstance(url, str) and url.startswith("https://") else None


_warned = set()


def _warn(path, reason):
    if (path, reason) not in _warned:
        _warned.add((path, reason))
        print("opsctl: context_sources: skipped %s: %s" % (path, reason), file=sys.stderr)


def _md_files(d):
    """Top-level regular *.md in folder d, sorted: no dotfiles, no control characters, no symlinks."""
    paths = [os.path.abspath(os.path.join(d, n)) for n in sorted(os.listdir(d))
             if n.endswith(".md") and not n.startswith(".") and n.isprintable()]
    return [p for p in paths if os.path.isfile(p) and not os.path.islink(p)]


def _source_files(entry):
    """The files one context_sources entry names: a file (a symlink only to a regular file) or a folder's *.md."""
    if os.path.isdir(entry):
        if os.path.islink(os.path.normpath(entry)):
            raise OSError("a symlink to a folder")
        return _md_files(entry)
    if os.path.isfile(entry):
        return [os.path.abspath(entry)]
    raise OSError("not a file or folder" if os.path.lexists(entry) else "does not exist")


def context_files(env=os.environ):
    """The lane's required-context files: top-level regular *.md in <settings dir>/context, sorted, then the files of
    settings `context_sources` in list order, each read in place. Duplicates (by real path) dropped. Never raises."""
    from opsctl import settings
    try:
        files = _md_files(context_dir(env))
    except OSError:
        files = []
    try:
        sources = settings.load(env)["context_sources"]
    except (settings.SettingsError, OSError) as e:
        _warn("settings", str(e))
        sources = []
    home = env.get("HOME") or os.path.expanduser("~")
    for src in sources:
        entry = home + src[1:] if src == "~" or src.startswith("~/") else os.path.expanduser(src)
        try:
            files += _source_files(entry)
        except OSError as e:
            _warn(entry, e.strerror or str(e))
    seen, out = set(), []
    for p in files:
        r = os.path.realpath(p)
        if r not in seen:
            seen.add(r)
            out.append(p)
    return out
