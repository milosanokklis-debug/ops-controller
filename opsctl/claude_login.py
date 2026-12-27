"""`opsctl claude-login --command ID [--server NAME]`: one sign-in the owner started on the site (hub docs, API).

The listener starts it for a claimed `claude_login` command. It runs `claude auth login` on a terminal of its own, posts
the sign-in link to the hub, waits for the one-time code the owner pastes on the site, types it in, and checks the login
with `claude auth status`. Claude Code keeps the tokens itself: this module never reads, prints or sends one, and the
code is never logged. The owner's cancel or the hub's time limit (409) ends the login.
With --server (hub v3.107) the same for an MCP server attached to this lane (opsctl/lane_mcp.py): `claude mcp login`, the
code is the address the browser ended on, and `claude mcp list` checks it.
"""
import argparse
import functools
import json
import os
import pty
import re
import select
import signal
import struct
import subprocess
import sys
import time

from opsctl import connections, lane_mcp
from opsctl.connections import AUTH_TIMEOUT, scrub

LOGIN = ["claude", "auth", "login", "--claudeai"]
LINK_WAIT = 60     # claude prints its link within seconds
CODE_WAIT = 600    # the owner signs in and pastes the code; the hub ends the command after 15 minutes
FINISH_WAIT = 60   # claude exchanges the code
POLL = 3
# The end of the link must have arrived too, so a link cut between two reads is never sent.
_LINK = re.compile(r"(https://[^\s\x07\x1b]+/oauth/authorize\?[^\s\x07\x1b]+)[\s\x07\x1b]")
_SERVER_LINK = re.compile(r"(https://[^\s\x07\x1b]+\?[^\s\x07\x1b]*redirect_uri=[^\s\x07\x1b]+)[\s\x07\x1b]")
_ANSI = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-9;?]*[ -/]*[@-~]")


class Over(Exception):
    """The hub ended this sign-in (cancelled or timed out): there is nothing left to report."""


class Terminal:
    """argv on its own pseudo-terminal, in its own session."""

    def __init__(self, argv, env, cwd=None):
        import fcntl
        import termios
        self.fd, child = pty.openpty()
        fcntl.ioctl(child, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 4000, 0, 0))  # wide: the link is never wrapped
        try:
            self.p = subprocess.Popen(argv, env=env, cwd=cwd, stdin=child, stdout=child, stderr=child, start_new_session=True)
        except OSError:
            os.close(self.fd)
            raise
        finally:
            os.close(child)
        self.text = ""

    def read(self, seconds):
        """Adds what the program prints within `seconds` to text; returns early once something came."""
        if select.select([self.fd], [], [], seconds)[0]:
            try:
                self.text += os.read(self.fd, 65536).decode("utf-8", "replace")
            except OSError:  # the program closed its terminal
                time.sleep(min(seconds, 0.1))

    def type(self, line):
        os.write(self.fd, (line + "\r").encode())

    def close(self):
        if self.p.poll() is None:
            try:
                os.killpg(self.p.pid, signal.SIGTERM)
                self.p.wait(5)
            except subprocess.TimeoutExpired:
                os.killpg(self.p.pid, signal.SIGKILL)
                self.p.wait(5)
            except OSError:
                pass
        os.close(self.fd)


def _last_line(text, code):
    """The last line claude printed, without the code."""
    lines = [x.strip() for x in _ANSI.sub("", text).replace(code, "").splitlines()]
    lines = [x for x in lines if x and not x.startswith("Paste code")]
    return scrub(lines[-1]) if lines else "no message"


def who(run, env):
    """The signed-in email ("" when claude names none), or None when claude is not signed in."""
    try:
        p = run(["claude", "auth", "status", "--json"], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                timeout=AUTH_TIMEOUT)
        d = json.loads(p.stdout or "")
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if not isinstance(d, dict) or d.get("loggedIn") is not True:
        return None
    return d["email"] if isinstance(d.get("email"), str) else ""


def _take(hub, command_id):
    """The owner's code or None; a hub that does not answer now is asked again. Over on 409 or 404."""
    from opsctl.hub import HubError
    try:
        return hub.claude_login_code(command_id)
    except HubError as e:
        if e.status in (404, 409):
            raise Over()
        return None


def sign_in(hub, command_id, env, run=subprocess.run, clock=time.monotonic, terminal=Terminal, server=None):
    """(ok, note). Raises Over when the hub ended the sign-in, HubError when the link could not be sent. server: sign in
    to that MCP server of this lane instead of Claude."""
    from opsctl.hub import HubError
    argv, pattern, cwd = LOGIN, _LINK, None
    if server is not None:
        if lane_mcp.servers(env).get(server, {"auth": "key"})["auth"] == "key":
            return False, "%s is not a server attached to this lane that takes a login" % (server or "(no name)")
        argv, pattern, cwd = ["claude", "mcp", "login", "--no-browser", server], _SERVER_LINK, lane_mcp.folder(env)
    try:
        t = terminal(argv, env, cwd)
    except OSError as e:
        return False, "claude did not start: %s" % e
    try:
        link = _wait_for_link(t, pattern, clock)
        if link is None:
            return False, "claude printed no sign-in link: %s" % _last_line(t.text, "\0")
        try:
            hub.claude_login_url(command_id, link)
        except HubError as e:
            if e.status in (404, 409):
                raise Over()
            if e.status == 422:
                return False, "the hub refused the sign-in link claude printed"
            raise
        end, code, ask = clock() + CODE_WAIT, None, 0
        while code is None:
            t.read(1)
            if t.p.poll() is not None:
                if server is not None:  # a browser on this PC reaches claude's own callback, so nothing is pasted
                    break
                return False, "claude ended before a code came: %s" % _last_line(t.text, "\0")
            if clock() > end:
                return False, "nobody finished the sign-in in %d minutes" % (CODE_WAIT // 60)
            if clock() >= ask:
                code, ask = _take(hub, command_id), clock() + POLL
        t.text = ""
        if code is not None:
            t.type(code)
        end = clock() + FINISH_WAIT
        while t.p.poll() is None and clock() < end:
            t.read(1)
        t.read(0.2)
        rc = t.p.poll()
        said = _last_line(t.text, code or "\0")
    finally:
        t.close()
    if server is not None:  # what claude said can repeat parts of the pasted address, so it goes nowhere
        return _server_result(server, rc, run, env, cwd)
    email = who(run, env) if rc == 0 else None
    if email is None:
        return False, "Claude did not accept the sign-in: %s" % said
    return True, "signed in as %s" % email if email else "signed in"


def _wait_for_link(t, pattern, clock):
    """The sign-in link claude prints, or None when it ended or took too long."""
    end = clock() + LINK_WAIT
    while True:
        t.read(1)
        link = pattern.search(t.text)
        if link:
            return link.group(1)
        if t.p.poll() is not None or clock() > end:
            return None


def _server_result(server, rc, run, env, cwd):
    """(ok, note) of a finished `claude mcp login`, as `claude mcp list` shows the server."""
    rows = connections.mcp_servers(run, env, time.time(), cwd=cwd)[0] if rc == 0 else []
    if any(i["name"] == server and i["state"] == "connected" for i in rows):
        return True, "signed in to %s" % server
    return False, "%s did not accept the sign-in: start it again" % server


def main(argv, env=None, hub=None, run=subprocess.run, err=None, terminal=Terminal, report=None):
    from opsctl.hub import HubError
    p = argparse.ArgumentParser(prog="opsctl claude-login", description=__doc__.split("\n")[0])
    p.add_argument("--command", required=True, help="the hub claude_login or mcp_login command this run answers")
    p.add_argument("--server", help="sign in to this MCP server of the lane instead of Claude")
    a = p.parse_args(argv)
    env, err = dict(os.environ if env is None else env), err or sys.stderr
    # A token in the env would win over the new login in claude's own status check; no browser opens on the PC.
    login_env = {k: v for k, v in env.items() if k != "CLAUDE_CODE_OAUTH_TOKEN"}
    login_env.update(BROWSER="true", TERM="dumb")
    if hub is None:
        from opsctl import config
        from opsctl.hub import CliHub
        hub = CliHub(cli=config.hub_cli(env), env=env)
    try:
        ok, note = sign_in(hub, a.command, login_env, run=run, terminal=terminal, server=a.server)
        hub.claude_login_result(a.command, ok, note)
    except Over:
        err.write("opsctl claude-login: ended on the hub\n")
        return 1
    except HubError as e:
        err.write("opsctl claude-login: %s\n" % scrub(e))
        return 1
    err.write("opsctl claude-login: %s\n" % note)
    if ok:  # the site shows the new state now, not at the next hourly report
        if report is None:
            report = functools.partial(connections.main, run=run, hub=hub)
        report(["--report"], env=env)
    return 0 if ok else 1
