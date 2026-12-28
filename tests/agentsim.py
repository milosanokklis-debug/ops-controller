"""Scripted stand-ins for the per-event agents: each launch runs a script through `opsctl job` with the env the
listener gave it, after a few ticks, then exits. No claude is started."""
import io
import json

from opsctl import jobcli
from tests.fakes import agent_of

HEAD = "9" * 40  # the head of every scripted PR


def merged_gh(argv, jid=None):
    """The scripted agents merge their PRs: `gh pr view` says MERGED (with --json: a merged PR from the job's branch
    at HEAD)."""
    if list(argv[:2]) == ["pr", "view"] and "-q" not in argv:
        return 0, json.dumps({"state": "MERGED", "mergedAt": "2026-12-01T00:00:00Z", "headRefName": "ops/%s" % jid,
                              "headRefOid": HEAD, "baseRefName": "main", "isCrossRepository": False,
                              "isDraft": False, "mergeable": "MERGEABLE", "statusCheckRollup": []})
    return 0, "MERGED\n"


class ScriptHandle:
    def __init__(self, script, cmd, env, hub, ticks=3, pid=None):
        self.script, self.cmd, self.env, self.hub = script, cmd, env, hub
        self.ticks, self.pid, self.killed, self.rc = ticks, pid, False, None
        self.out_path = None

    def job(self, *argv):
        out = io.StringIO()
        jid = self.env.get("OPSCTL_JOB_ID")
        rc = jobcli.main(list(argv), env=self.env, hub=self.hub, out=out, gh=lambda a: merged_gh(a, jid))
        if rc != 0:
            raise AssertionError("opsctl job %s -> %d: %s" % (" ".join(argv), rc, out.getvalue()))
        return out.getvalue()

    def poll(self):
        if self.killed:
            return -15
        if self.rc is not None:
            return self.rc
        if self.ticks > 0:
            self.ticks -= 1
            return None
        self.rc = 0
        if self.script:
            self.script(self)
        return self.rc

    def kill(self):
        self.killed = True


class ScriptLauncher:
    """scripts: a list of (agent name, script or None, ticks). Each launch takes the next one and checks the agent."""

    def __init__(self, hub, scripts):
        self.hub, self.scripts = hub, list(scripts)
        self.launched = []
        self.pids = iter(range(5000, 6000))

    def launch(self, cmd, env):
        self.launched.append((cmd, env))
        if not self.scripts:
            raise AssertionError("unexpected launch: %r" % (cmd.argv,))
        agent, script, ticks = self.scripts.pop(0)
        got = agent_of(cmd)
        if got != agent:
            raise AssertionError("launched %s, expected %s" % (got, agent))
        return ScriptHandle(script, cmd, env, self.hub, ticks=ticks, pid=next(self.pids))
