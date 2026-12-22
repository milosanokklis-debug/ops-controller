"""Per-lane browser, step 2: only a running Devops may use it, and every agent is denied the owner's config."""
import fnmatch
import io
import json
import os
import unittest
from unittest import mock

from opsctl import agents, instance, jobcli, state
from tests.fakes import tmpdir

try:
    from opsctl import browser_session
except ImportError:  # red: the module does not exist yet
    browser_session = None

SID = "11111111-2222-4333-8444-555555555555"
JID = "j1"


class Case(unittest.TestCase):
    def setUp(self):
        t = tmpdir()
        self.addCleanup(t.cleanup)
        self.home = os.path.realpath(t.name)
        self.sd = os.path.join(self.home, "state")
        self.env = {"HOME": self.home, "PATH": "/bin", "OPSCTL_STATE_DIR": self.sd}


class RoleTest(Case):
    def job(self, role, *argv):
        out = io.StringIO()
        rc = jobcli.main(list(argv), env=dict(self.env, OPSCTL_JOB_ID=JID, OPSCTL_ROLE=role), hub=object(), out=out)
        return rc, out.getvalue()

    def running(self, *keys):
        state.save(self.sd, {"listener": {"aux": {k: {} for k in keys}}})

    def test_every_role_but_devops_is_refused(self):
        self.assertIsNotNone(browser_session, "opsctl.browser_session is missing")
        self.running(JID + ":devops")
        for role in jobcli.ROLE_CMDS:
            if role != "devops":
                for op in ("open", "close", "snapshot"):
                    rc, text = self.job(role, "browser", op)
                    self.assertEqual(rc, 2, role)
                    self.assertIn("%s may not run `browser`" % role, text)

    def test_devops_needs_a_run_in_the_listeners_state(self):
        self.assertIsNotNone(browser_session, "opsctl.browser_session is missing")
        with mock.patch("opsctl.browser_session.command", return_value=0) as cmd:
            for keys in ((), ("j2:devops",), (JID + ":steven",)):
                self.running(*keys)
                rc, text = self.job("devops", "browser", "open")
                self.assertEqual(rc, 2, keys)
                self.assertIn("no Devops run", text)
            cmd.assert_not_called()
            self.running(JID + ":devops")
            self.assertEqual(self.job("devops", "browser", "open")[0], 0)
            cmd.assert_called_once()


class DenyTest(Case):
    def setUp(self):
        super().setUp()
        self.dir = os.path.join(self.home, "chrome-own")
        self.other = os.path.join(self.home, "chrome-hub")
        for env, d in ((self.env, self.dir), (instance.env_for(self.env, "hub"), self.other)):
            from opsctl import settings
            p = os.path.join(os.path.dirname(settings.path(env)), "browser.json")
            os.makedirs(os.path.dirname(p))
            with open(p, "w") as f:
                json.dump({"user_data_dir": d, "profile": "Default", "sites": [], "desktop": {}}, f)

    def denied(self, rules):
        bash = [r[5:-1] for r in rules if r.startswith("Bash(")]
        for cmd in ("opsctl browser setup --user-data-dir /x", "opsctl browser allow evil.test", "opsctl browser off",
                    "env -u OPSCTL_ROLE opsctl browser allow evil.test", "cat ~/.config/opsctl/browser.json",
                    "cat %s/.config/opsctl-hub/opsctl/browser.json" % self.home, "ls %s" % self.dir,
                    "cp -r %s/Default /tmp/x" % self.dir, "ls %s/" % self.other):
            self.assertTrue(any(fnmatch.fnmatchcase(cmd, r) for r in bash), cmd)
        for d in (self.dir, self.other):
            self.assertIn("Read(/%s/**)" % d, rules)
            self.assertIn("Edit(/%s/**)" % d, rules)
        self.assertIn("Read(~/.config/**/browser.json)", rules)
        self.assertIn("Edit(~/.config/**/browser.json)", rules)
        self.assertFalse(any(fnmatch.fnmatchcase("opsctl job browser open", r) for r in bash))

    def test_every_role_is_denied_the_owners_browser_settings(self):
        for role in agents.ROLES:
            job = {"id": JID, "title": "t", "prompt": "p", "repo": "me/app", "tier": "opus", "agent": "ops-builder",
                   "auditor": "agent-audit"}
            argv = agents.command(role, job, cwd="/w", session_id=SID, env=self.env, state_dir=self.sd).argv
            with self.subTest(role=role):
                self.denied(argv[argv.index("--disallowedTools") + 1:])

    def test_the_consoles_are_denied_them_too(self):
        self.denied(agents.secret_deny(self.env) + agents.CONSOLE_DENY)


if __name__ == "__main__":
    unittest.main()
