"""Per-lane browser, step 4: `opsctl browser check` names each problem with its fix step."""
import json
import os
import unittest
from unittest import mock

from opsctl import browser, browser_session as bs
from tests import test_browser_config as t1

UNLOCKED, LOCKED = "echo 'b false'", "echo 'b true'"
NO_SERVICE = "echo 'Call failed: The name org.freedesktop.secrets was not provided by any .service files' >&2; exit 1"
NO_KEYRING = "echo 'Call failed: Object does not exist at path' >&2; exit 1"


class Page:
    """A session whose page answers what each address shows."""

    def __init__(self, logins):
        self.logins, self.opened, self.closed = logins, [], False
        self.chrome = self
        self.blocked = []

    def goto(self, url):
        self.opened.append(url)
        if self.logins.get(url) == "down":
            raise bs.Failed("the page did not open: net::ERR_NAME_NOT_RESOLVED")

    def ops(self, expression):
        return self.logins.get(self.opened[-1])

    def url(self):
        return self.opened[-1]

    def close(self):
        self.closed = True


class CheckTest(t1.Case):
    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.home, "bin")
        os.mkdir(self.bin)
        self.env["PATH"] = self.bin + ":/usr/bin:/bin"
        self.tool("google-chrome", "exit 1")
        self.tool("busctl", UNLOCKED)
        self.page = Page({"https://github.com/": "octo-owner"})

    def tool(self, name, body):
        p = os.path.join(self.bin, name)
        with open(p, "w") as f:
            f.write("#!/bin/sh\n%s\n" % body)
        os.chmod(p, 0o755)

    def lane(self, **over):
        d = self.profile("chrome-lane")
        config = dict({"user_data_dir": d, "profile": "Default", "sites": [], "desktop": {}}, **over)
        os.makedirs(os.path.dirname(browser.path(self.env)), exist_ok=True)
        with open(browser.path(self.env), "w") as f:
            json.dump(config, f)
        return d

    def check(self):
        """(exit code, --json result, plain text)"""
        with mock.patch.object(bs, "Session", lambda *a, **k: self.page):
            rc, text = self.run_cmd("check")
            rc2, js = self.run_cmd("check", "--json")
        self.assertEqual(rc, rc2)
        return rc, json.loads(js), text

    def problem(self, state, fix):
        rc, r, text = self.check()
        self.assertNotEqual(rc, 0)
        self.assertEqual(r["state"], state)
        self.assertIn(fix, r["fix"])
        self.assertIn(fix, text)
        self.assertEqual(self.page.opened, [])
        return text

    def test_not_set(self):
        self.problem("not-set", "opsctl browser setup")

    def test_default_dir_gets_the_exact_command(self):
        self.lane(user_data_dir=self.profile(".config", "google-chrome"))
        text = self.problem("default-dir", "google-chrome --user-data-dir=%s/.local/share/opsctl-browser/" % self.home)
        self.assertIn("close that Chrome", text)
        self.assertNotIn(".config/google-chrome", text)

    def test_other_os_user(self):
        self.lane()
        with mock.patch("os.getuid", return_value=os.getuid() + 1):
            self.problem("other-user", "this OS user")

    def test_in_use_by_an_open_chrome(self):
        d = self.lane()
        os.symlink("another-host-1", os.path.join(d, "SingletonLock"))
        rc, text = self.run_cmd("check")
        self.assertEqual(rc, 2)
        self.assertIn("in-use", text)
        self.assertIn("close the Chrome window", text)

    def test_chrome_missing(self):
        self.lane()
        with mock.patch("shutil.which", return_value=None):
            self.problem("chrome-missing", "install Google Chrome")

    def test_keyring_locked_or_not_there_yet(self):
        self.lane()
        for body in (LOCKED, NO_KEYRING, "exit 1", "echo what"):
            self.tool("busctl", body)
            self.problem("keyring", "unlock")

    def test_no_keyring_service_at_all_is_fine(self):
        self.lane()
        self.tool("busctl", NO_SERVICE)
        self.assertEqual(self.check()[0], 0)

    def test_usable_says_signed_in_or_out_per_site(self):
        d = self.lane(sites=["example.com", "down.example.com"])
        self.page.logins["https://down.example.com/"] = "down"
        rc, r, text = self.check()
        self.assertEqual((rc, r["state"], r["sites"]["github.com"]), (0, "usable", "signed in"))
        self.assertIn("cannot tell", r["sites"]["example.com"])
        self.assertIn("did not open", r["sites"]["down.example.com"])
        self.assertIn("github.com: signed in", text)
        self.assertTrue(self.page.closed)
        for secret in ("octo-owner", d):
            self.assertNotIn(secret, text + json.dumps(r))
        self.page = Page({"https://github.com/": ""})
        rc, r, _ = self.check()
        self.assertEqual((rc, r["sites"]["github.com"]), (0, "signed out"))

    def test_a_browser_that_does_not_start_is_not_usable(self):
        self.lane()

        def broken(*a, **k):
            raise bs.Failed("Chrome is gone")
        with mock.patch.object(bs, "Session", broken):
            rc, text = self.run_cmd("check")
        self.assertEqual(rc, 2)
        self.assertIn("Chrome is gone", text)

    def test_refused_inside_an_agent(self):
        self.lane()
        for k in ("OPSCTL_ROLE", "OPSCTL_JOB_ID"):
            self.assertEqual(self.run_cmd("check", env=dict(self.env, **{k: "x"}))[0], 2)

    def test_a_devops_session_does_not_start_with_a_locked_keyring(self):
        self.lane()
        self.tool("busctl", LOCKED)
        with self.assertRaises(browser.Unusable) as e:
            bs.preflight(self.env, browser.load(self.env))
        self.assertEqual(e.exception.state, "keyring")


if __name__ == "__main__":
    unittest.main()
