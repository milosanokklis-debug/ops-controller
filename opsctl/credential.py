"""`opsctl credential-receive --command ID --device ID --name NAME`: one credential the owner gives this device on the
site (hub docs, API).

The listener starts it for a claimed `credential` command. `ops-hub sealed-receive` makes a one-time key pair and keeps
the private key in its memory; the owner's browser seals the value to the public key, so the hub never sees it. The
value comes back on that process's stdout, is tried against its real target and stored only when it works. It is never in
argv, an env, a file of its own, a log or a note. Two targets: the website's access token (NAME planner-access, into the
keyring) and the key of an MCP server attached to this lane (into the lane's mcp.json).
"""
import argparse
import functools
import json
import os
import select
import subprocess
import sys
import time

from opsctl import attachments, config, connections, lane_mcp, settings, setup
from opsctl.claude_login import Over
from opsctl.connections import scrub
from opsctl.proof import Refused

KEY_WAIT = 20      # node starts and makes a key pair
VALUE_WAIT = 900   # the hub ends the command after 15 minutes
OPEN_WAIT = 20
POLL = 3


def _store_planner(env, base, value):
    try:
        d = json.loads(value)
        auth = d["client_id"].strip(), d["client_secret"].strip()
    except (ValueError, TypeError, KeyError, AttributeError):
        raise Refused("that is not a client id and a client secret")
    if not all(lane_mcp.KEY.match(v) for v in auth):
        raise Refused("that is not a client id and a client secret: each is one word of printable characters")
    state, why = attachments.access_state(base, auth)
    if state != "connected":
        return "%s; nothing stored" % why
    old = attachments.creds(env)
    why = attachments.store_creds(*auth)
    if why and old:
        attachments.store_creds(*old)
    return why


def store_for(env, name):
    """What tries a value for this name and stores it when it works; it returns why not, or None."""
    if name == attachments.ROW:
        base = attachments.access_site(env, settings.load(env))
        if base:
            return functools.partial(_store_planner, env, base)
    elif lane_mcp.servers(env).get(name, {}).get("auth") == "key":
        return functools.partial(lane_mcp.save_key, env, name)
    raise Refused("this device takes no value for %s" % name)


def _sealed(hub, command_id, clock):
    """The text the owner's browser sealed. Over when the hub ended the request."""
    from opsctl.hub import HubError
    end = clock() + VALUE_WAIT
    while clock() < end:
        try:
            text = hub.credential_take(command_id)
        except HubError as e:
            if e.status in (404, 409):
                raise Over()
            text = None
        if text:
            return text
        time.sleep(POLL)
    raise Refused("nobody sent a value in %d minutes" % (VALUE_WAIT // 60))


def _no_key(cli, env):
    """Why ops-hub gave no key; "it updates itself" only for a client that `opsctl setup` replaces."""
    have = setup.local_client_version(cli, env, config.HERE)
    if have == setup.CLIENT_VERSION:
        return "ops-hub gave no key"
    if have is None:
        return ("not available yet: the ops-hub client on this device needs %s or later, and opsctl does not update it"
                % setup.CLIENT_VERSION)
    return "not available yet: the ops-hub client on this device is too old; it updates itself"


def _value(hub, command_id, device, name, cli, env, clock):
    """The value the owner sent. HubError when the public key was not taken: the request is over."""
    try:
        p = subprocess.Popen([cli, "sealed-receive"], env={k: env[k] for k in ("PATH", "HOME") if k in env}, text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError as e:
        raise Refused("ops-hub did not start: %s" % e)
    with p:
        try:
            ready = select.select([p.stdout], [], [], KEY_WAIT)[0]
            key = p.stdout.readline().strip() if ready else ""
            if not key:
                raise Refused(_no_key(cli, env))
            hub.credential_key(command_id, key)
            facts = {"sealed": _sealed(hub, command_id, clock), "command": command_id, "device": device, "name": name}
            said = p.communicate(json.dumps(facts), timeout=OPEN_WAIT)[0]
            if p.returncode != 0:
                raise Refused("the sealed text did not open: send it again")
            return json.loads(said)
        except subprocess.TimeoutExpired:
            raise Refused("ops-hub did not open the sealed text in %d s" % OPEN_WAIT)
        finally:
            p.kill()


def receive(hub, command_id, device, name, cli, env, clock=time.monotonic):
    """(ok, note). Raises Over when the hub ended the request, HubError when the key could not be sent."""
    try:
        store = store_for(env, name)
        why = store(_value(hub, command_id, device, name, cli, env, clock))
    except Refused as e:
        why = str(e)
    return not why, why or "%s stored: it works" % name


def main(argv, env=None, hub=None, run=subprocess.run, err=None, report=None):
    from opsctl.hub import CliHub, HubError
    p = argparse.ArgumentParser(prog="opsctl credential-receive", description=__doc__.split("\n")[0])
    p.add_argument("--command", required=True, help="the hub credential command this run answers")
    p.add_argument("--device", required=True, help="this device's id, which the sealed text is bound to")
    p.add_argument("--name", required=True, help="the connection the credential is for")
    a = p.parse_args(argv)
    env, err = dict(os.environ if env is None else env), err or sys.stderr
    cli = config.hub_cli(env)
    hub = hub or CliHub(cli=cli, env=env)
    try:
        try:
            ok, note = receive(hub, a.command, a.device, a.name, cli, env)
        except (Over, HubError):
            raise
        except Exception as e:  # noqa: BLE001 its text could hold the value, so only its type is told
            ok, note = False, "the device could not take the value (%s)" % type(e).__name__
        err.write("opsctl credential-receive: %s\n" % note)
        try:
            hub.credential_result(a.command, ok, note)
        finally:
            if ok:  # the site shows the new state now, not at the next hourly report
                (report or functools.partial(connections.main, run=run, hub=hub))(["--report"], env=env)
    except Over:
        err.write("opsctl credential-receive: ended on the hub\n")
        return 1
    except HubError as e:
        err.write("opsctl credential-receive: %s\n" % scrub(e))
        return 1
    return 0 if ok else 1
