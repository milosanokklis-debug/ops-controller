"""Several opsctl instances on one OS user. OPSCTL_INSTANCE unset is the default instance: every path as before.
OPSCTL_INSTANCE=hub (the opsctl-*@hub units set it) gets its own paths:

    settings      ~/.config/opsctl-hub/opsctl/settings.json
    state         ~/.local/state/opsctl-hub
    work root     ~/code-hub
    ops-hub CLI   config home ~/.config/opsctl-hub, key in a 0600 file there (its keychain entry is one per user)

Claude (~/.claude), gh, git and the systemd unit dir keep the user's own paths, so the instances share those logins:
XDG_CONFIG_HOME is only ever changed in the env given to the ops-hub CLI.
"""
import os

NAMES = ("hub",)


def name(env=os.environ):
    """None for the default instance, else the instance name; ValueError for one opsctl does not know."""
    n = env.get("OPSCTL_INSTANCE") or None
    if n is not None and n not in NAMES:
        raise ValueError("OPSCTL_INSTANCE must be one of %s or unset, not %r" % (", ".join(NAMES), n))
    return n


def _home(env):
    return env.get("HOME") or os.path.expanduser("~")


def config_home(env, n):
    return os.path.join(_home(env), ".config", "opsctl-" + n)


def state_dir(env, n):
    return os.path.join(_home(env), ".local", "state", "opsctl-" + n)


def sibling_state_dirs(env=os.environ):
    """The state dirs of this user's other instances, also those not made yet: the default one and each named one,
    but this instance's own."""
    home = _home(env)
    own = env.get("OPSCTL_STATE_DIR") or os.path.join(env.get("XDG_STATE_HOME") or os.path.join(home, ".local", "state"),
                                                      "opsctl")
    dirs = [os.path.join(home, ".local", "state", "opsctl")] + [state_dir(env, n) for n in NAMES]
    return [d for d in dirs if os.path.realpath(d) != os.path.realpath(own)]


def of_state_dir(env, sd):
    """The name of the instance whose state dir is sd; None for the default instance."""
    return next((n for n in NAMES if os.path.realpath(state_dir(env, n)) == os.path.realpath(sd)), None)


def env_for(env, n):
    """A copy of env for instance n (None: the default one): this instance's paths dropped, then n's applied."""
    out = {k: v for k, v in env.items()
           if k not in ("OPSCTL_INSTANCE", "OPSCTL_SETTINGS", "OPSCTL_STATE_DIR", "OPSCTL_WORK_ROOT")}
    if n:
        out["OPSCTL_INSTANCE"] = n
        apply(out)
    return out


def sibling_envs(env=os.environ):
    """The env of each of this user's other instances (settings paths differ), also those not set up yet."""
    from opsctl import settings
    own = os.path.realpath(settings.path(env))
    return [e for e in (env_for(env, n) for n in (None,) + NAMES) if os.path.realpath(settings.path(e)) != own]


def apply(env=os.environ):
    """Point OPSCTL_SETTINGS, OPSCTL_STATE_DIR and OPSCTL_WORK_ROOT at a named instance's paths, each only when the
    user has not set it. The default instance's env is left as it is."""
    n = name(env)
    if n is None:
        return
    env.setdefault("OPSCTL_SETTINGS", os.path.join(config_home(env, n), "opsctl", "settings.json"))
    env.setdefault("OPSCTL_STATE_DIR", state_dir(env, n))
    env.setdefault("OPSCTL_WORK_ROOT", os.path.join(_home(env), "code-" + n))


def hub_env(env=None):
    """The env for the ops-hub CLI: env itself for the default instance, else a copy with the instance's config home
    and the file key store."""
    n = name(os.environ if env is None else env)
    if n is None:
        return env
    out = dict(os.environ if env is None else env)
    out.update(XDG_CONFIG_HOME=config_home(out, n), OPS_HUB_KEY_STORE="file")
    return out
