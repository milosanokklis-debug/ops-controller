"""With the real `claude` in a throwaway HOME and a fake MCP server on localhost: a hub Builder's session lists the
attached server's tool and a personal Builder's does not. The session ends at its init event, so no model is called.

Run by hand, not by unittest (CI has no claude): python3 -m tests.e2e_lane_mcp open|login
login also signs in through `opsctl claude-login`, as the site does.
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
from unittest import mock

from opsctl import agents, claude_login, instance, jobcli, lane_mcp, settings, state
from tests.fake_mcp import FakeMcp

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = "mcp__hub-fake__hello"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


class Hub:
    """The owner's side: opens the link at once and pastes the address the browser ends on."""

    def __init__(self):
        self.reports, self.result, self.address = [], None, None

    def report_connections(self, items, command_id=None):
        self.reports.append(items)

    def claude_login_url(self, command_id, url):
        try:
            urllib.request.build_opener(_NoRedirect).open(url)
        except urllib.error.HTTPError as e:
            self.address = e.headers["Location"]

    def claude_login_code(self, command_id):
        return self.address

    def claude_login_result(self, command_id, ok, note):
        self.result = ok, note


def init_tools(lane, env, home):
    """The tools of the init event of this lane's Builder."""
    job = {"id": "j1", "agent": "ops-builder", "tier": "sonnet"}
    cmd = agents.command("builder", job, home, session_id=str(uuid.uuid4()), text="Say hi.", env=env)
    p = subprocess.Popen(cmd.argv, cwd=home, env=dict(env, MCP_CONNECTION_NONBLOCKING="false"), stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        p.stdin.write(cmd.stdin)
        p.stdin.close()
        for line in p.stdout:
            d = json.loads(line) if line.startswith("{") else {}
            if d.get("subtype") == "init":
                print(lane, d["claude_code_version"], d["mcp_servers"], d["tools"])
                return set(d["tools"])
    finally:
        p.kill()
        p.wait()
        p.stdout.close()
    raise SystemExit("%s: claude printed no init event" % lane)


def main(mode):
    home, server, hub, out = tempfile.mkdtemp(prefix="e2e-"), FakeMcp(mode), Hub(), io.StringIO()
    try:
        base = {"HOME": home, "PATH": os.environ["PATH"], "LANG": "C.UTF-8", "OPSCTL_KEYCHAIN": "off", "TERM": "dumb"}
        envs = {"hub": instance.env_for(base, "hub"), "personal": dict(base, OPSCTL_STATE_DIR=os.path.join(home, "state"))}
        os.makedirs(os.path.join(home, ".claude", "agents"))
        shutil.copy(os.path.join(ROOT, "agents", "builder.md"), os.path.join(home, ".claude", "agents", "ops-builder.md"))
        for lane, env in envs.items():
            os.makedirs(env["OPSCTL_STATE_DIR"])
            settings.save(env, lane=lane)
        state.save(envs["hub"]["OPSCTL_STATE_DIR"], {"listener": {"aux": {"j1:devops": {}}}})
        # the fake server speaks http on localhost, which attach and the sign-in link both refuse
        any_link = re.compile(claude_login._SERVER_LINK.pattern.replace("https:", "https?:"))
        with mock.patch.object(lane_mcp, "check_url", lambda u: u), mock.patch("opsctl.hub.CliHub", lambda **kw: hub), \
                mock.patch.object(claude_login, "_SERVER_LINK", any_link):
            env = dict(envs["hub"], OPSCTL_JOB_ID="j1", OPSCTL_ROLE="devops")
            assert jobcli.main(["connection", "attach", "fake", server.url], env=env, hub=hub, out=out) == 0, out.getvalue()
            print(out.getvalue().strip())
            if mode == "login":
                claude_login.main(["--command", "c", "--server", "hub-fake"], env=envs["hub"], hub=hub)
                assert hub.result == (True, "signed in to hub-fake"), hub.result
                assert hub.address.split("?")[1] not in json.dumps(hub.reports)
        tools = {lane: init_tools(lane, env, home) for lane, env in envs.items()}
        with mock.patch("opsctl.hub.CliHub", lambda **kw: hub):
            assert jobcli.main(["connection", "remove", "fake"], env=env, hub=hub, out=out) == 0, out.getvalue()
            assert "hub-fake removed" in out.getvalue() and not lane_mcp.servers(envs["hub"]), out.getvalue()
    finally:
        server.close()
        shutil.rmtree(home, ignore_errors=True)
    assert tools["hub"] - tools["personal"] == {TOOL} and tools["personal"] <= tools["hub"], tools
    print("ok: only the hub Builder has %s" % TOOL)


if __name__ == "__main__":
    main(sys.argv[1])
