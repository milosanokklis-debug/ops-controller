"""Where things live. Env: OPSCTL_STATE_DIR, OPS_HUB_CLI."""
import os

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


def hub_cli(env=os.environ):
    """The ops-hub CLI: OPS_HUB_CLI, else ops-hub on PATH, else this repo's node_modules/.bin/ops-hub."""
    if env.get("OPS_HUB_CLI"):
        return env["OPS_HUB_CLI"]
    import shutil
    if shutil.which("ops-hub", path=env.get("PATH")):
        return "ops-hub"
    local = os.path.join(HERE, "node_modules", ".bin", "ops-hub")
    return local if os.path.exists(local) else "ops-hub"
