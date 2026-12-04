"""Device setup through the ops-hub CLI. opsctl only relays keygen's output: the CLI makes the Ed25519 key and keeps
the private half in the OS keychain (or its own 0600 file); opsctl never opens it."""
import os
import pwd
import re
import socket
import subprocess

from opsctl import instance


def user_name(env=os.environ):
    """This OS user's name: USER, else the login name of this uid."""
    u = env.get("USER") or env.get("LOGNAME")
    if not u:
        try:
            u = pwd.getpwuid(os.getuid()).pw_name
        except KeyError:
            u = str(os.getuid())
    return u


def device_name(env=os.environ):
    """The device is one OS user on one host: <user>@<host>. Two users on one PC are two devices."""
    user = re.sub(r"[^a-z0-9._-]+", "-", user_name(env).lower()).strip("-") or "user"
    host = re.sub(r"[^a-z0-9-]+", "-", socket.gethostname().split(".")[0].lower()).strip("-") or "device"
    return "%s@%s" % (user, host)


EXISTS = "a device key already exists"


def _clean(s, n=300):
    return "".join(c if c.isprintable() else " " for c in (s or "")).strip()[:n]


def init(cli, env, out):
    try:
        p = subprocess.run([cli, "keygen"], env=instance.hub_env(env), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        out.write("ops-hub keygen failed: %s\n" % _clean(str(e)))
        return 1
    name = device_name(env)
    if p.returncode != 0:
        err = _clean(p.stderr)
        if err.startswith("ops-hub: " + EXISTS):
            out.write("device key: already made on this device (not replaced).\n")
            out.write("device name: %s\n" % name)
            return 0
        out.write("ops-hub keygen failed: %s\n" % (err or "exit %d" % p.returncode))
        return 1
    pub = None
    for line in (p.stdout or "").splitlines():
        if line.startswith("public key:"):
            pub = line.split(":", 1)[1].strip()
    if not pub:
        out.write("ops-hub keygen gave no public key\n")
        return 1
    out.write("public key: %s\n" % pub)
    out.write("device name: %s\n" % name)
    out.write("Register this device on the website (name above, lane personal, work or hub, this public key).\n")
    out.write("Then: ops-hub set-device <device id> --url <hub url>\n")
    return 0
