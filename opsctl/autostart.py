"""`opsctl doctor`: is every local part of the stack set to start at boot? Read-only.

One row per part, `ok|gap|unknown|info <part>: <detail>`, and a `fix:` line with the exact command for each gap
(`sudo ...` when it needs root). Exit 1 when there is a gap. The ops-pc units, the hub backup timer, cloudflared and
the docker containers are checked only on the personal lane (the PC owner's pieces, as in setup.sh); a system unit
that is not installed on a work-lane user is skipped. A failed unit is an `info` row, not a gap: it still starts at
boot. A probe that does not answer shows `unknown`.
"""
import os
import subprocess

from opsctl import device, settings
from opsctl.setup import ENABLE, enabled_units

OWNER_USER = ("ops-pc-concierge.service", "ops-pc-canvas.timer", "ops-pc-email.timer", "ops-pc-scholarships.timer",
              "ops-hub-backup.timer")
SYSTEM = ("docker.service", "containerd.service")
OWNER_SYSTEM = ("cloudflared.service",)
WAIT_ONLINE = ("NetworkManager-wait-online.service", "systemd-networkd-wait-online.service")
CONTAINERS = {"personal-planner-planner-1": "cd ~/code/personal-planner && docker compose up -d",
              "kokoro": "docker run -d --name kokoro --restart unless-stopped -p 127.0.0.1:8880:8880 "
                        "ghcr.io/remsky/kokoro-fastapi-cpu:latest"}
RESTART_OK = ("unless-stopped", "always")


def installer(unit, lane):
    if unit == "ops-hub-backup.timer":
        return "~/code/ops-hub/scripts/install-backup-timer.sh"
    if unit.startswith("ops-pc-"):
        return "cd ~/code/ops-qol-agents && ./install.sh --lane personal"
    return "opsctl setup --lane %s" % lane


def row(part, state, detail, fix=None):
    return {"part": part, "state": state, "detail": detail, "fix": fix}


def check(run, user, lane, env=None, timeout=5, deadline=10):
    """Rows {part, state, detail, fix}. `run` is subprocess.run or a stand-in; probes run concurrently."""
    from opsctl.status import par
    owner = lane == "personal"
    try:
        mine = enabled_units(env or os.environ)
    except ValueError:
        mine = ENABLE
    units = mine + (OWNER_USER if owner else ())
    system = SYSTEM + (OWNER_SYSTEM if owner else ())
    services = sorted({u.rsplit(".", 1)[0] + ".service" for u in units})

    def probe(argv):
        p = run(argv, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "").split("\n"), p.stderr or ""
    probes = [["loginctl", "show-user", user, "--property=Linger", "--value"],
              ["systemctl", "--user", "is-enabled"] + list(units),
              ["systemctl", "is-enabled"] + list(system + WAIT_ONLINE),
              ["systemctl", "--user", "is-failed"] + services]
    if owner:
        probes.append(["docker", "inspect", "-f", "{{.Name}} {{.HostConfig.RestartPolicy.Name}}"] + list(CONTAINERS))
    res = par([lambda a=a: probe(a) for a in probes], deadline) + [None]
    linger, user_on, sys_on, failed, docker = res[:5]
    rows = [_linger(linger, user)]
    rows += [_user_unit(u, s, lane) for u, s in _lines(units, user_on)]
    sys_states = _lines(system + WAIT_ONLINE, sys_on)
    rows += [r for u, s in sys_states[:len(system)] for r in _system_unit(u, s, owner)]
    rows += _wait_online(dict(sys_states[len(system):]), owner)
    rows += [row(u, "info", "failed now (it still starts at boot): journalctl --user -u %s" % u)
             for u, s in _lines(services, failed) if s == "failed"]
    if owner:
        rows += _containers(docker, user)
    return rows


def _lines(names, res):
    out = res[1] if res else []
    return [(n, out[i].strip() if i < len(out) else None) for i, n in enumerate(names)]


def _linger(res, user):
    if res is None or res[0] != 0:
        return row("linger", "unknown", "loginctl did not answer")
    if res[1][0].strip() == "yes":
        return row("linger", "ok", "on for %s" % user)
    return row("linger", "gap", "off for %s: user units stop at logout and do not start at boot" % user,
               "sudo loginctl enable-linger %s" % user)


def _user_unit(unit, state, lane):
    if not state:
        return row(unit, "unknown", "systemctl --user did not answer")
    if state == "enabled":
        return row(unit, "ok", "enabled")
    if state == "not-found":
        return row(unit, "gap", "not installed", installer(unit, lane))
    return row(unit, "gap", state, "systemctl --user enable --now %s" % unit)


def _system_unit(unit, state, owner):
    if not state:
        return [row(unit, "unknown", "systemctl did not answer")]
    if state == "enabled":
        return [row(unit, "ok", "enabled")]
    if state == "not-found" and not owner:
        return []
    return [row(unit, "gap", "not installed" if state == "not-found" else state,
                "sudo systemctl enable --now %s" % unit)]


def _wait_online(states, owner):
    if not any(states.values()):
        return [row("network-online", "unknown", "systemctl did not answer")]
    on = [u for u, s in states.items() if s == "enabled"]
    if on:
        return [row("network-online", "ok", "%s enabled" % on[0])]
    installed = [u for u, s in states.items() if s != "not-found"]
    if not installed and not owner:
        return []
    return [row("network-online", "gap", "no wait-online service enabled: network-online.target is reached at once",
                "sudo systemctl enable %s" % (installed or WAIT_ONLINE)[0])]


def _containers(res, user):
    if res is None:
        return [row(n, "unknown", "docker did not answer") for n in CONTAINERS]
    if "permission denied" in res[2]:
        return [row(n, "unknown", "no access to the docker socket (after the fix, log out and in)",
                    "sudo usermod -aG docker %s" % user) for n in CONTAINERS]
    if res[0] != 0 and "no such object" not in res[2].lower():
        return [row(n, "unknown", res[2].strip().splitlines()[0] if res[2].strip() else "docker inspect failed")
                for n in CONTAINERS]
    seen = dict(ln.lstrip("/").split(" ", 1) for ln in res[1] if " " in ln)
    rows = []
    for n, create in CONTAINERS.items():
        policy = seen.get(n)
        if policy is None:
            rows.append(row(n, "gap", "no such container", create))
        elif policy in RESTART_OK:
            rows.append(row(n, "ok", "restart %s" % policy))
        else:
            rows.append(row(n, "gap", "restart %s" % (policy or "no"),
                            "docker update --restart unless-stopped %s" % n))
    return rows


def gaps(rows):
    return [r["part"] for r in rows if r["state"] == "gap"]


def main(out, env=None):
    env = dict(os.environ) if env is None else env
    try:
        lane = settings.load(env)["lane"]
    except settings.SettingsError as e:
        out.write("opsctl doctor: %s\n" % e)
        return 2
    rows = check(subprocess.run, device.user_name(env), lane, env=env)
    for r in rows:
        out.write("%s %s: %s\n" % (r["state"], r["part"], r["detail"]))
        if r["fix"]:
            out.write("  fix: %s\n" % r["fix"])
    return 1 if gaps(rows) else 0
