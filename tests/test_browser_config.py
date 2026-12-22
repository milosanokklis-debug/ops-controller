"""Per-lane browser, step 1: the owner's config file (`opsctl browser setup|allow|off`) and lane isolation."""
import io
import json
import os
import stat
import unittest
from unittest import mock

from opsctl import instance
from tests.fakes import tmpdir

try:
    from opsctl import browser
except ImportError:  # red: the module does not exist yet
    browser = None


class Case(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(browser, "opsctl.browser is missing")
        t = tmpdir()
        self.addCleanup(t.cleanup)
        self.home = os.path.realpath(t.name)
        self.env = {"HOME": self.home, "PATH": "/bin"}
        self.hub_env = instance.env_for(self.env, "hub")

    def profile(self, *parts, name="Default"):
        d = os.path.join(self.home, *parts)
        os.makedirs(os.path.join(d, name), exist_ok=True)
        return d

    def run_cmd(self, *argv, env=None):
        out = io.StringIO()
        rc = browser.main(list(argv), env=env or self.env, out=out)
        return rc, out.getvalue()

    def setup_lane(self, d, name="Default", env=None):
        return self.run_cmd("setup", "--user-data-dir", d, "--profile-name", name, env=env)

    def config(self, env=None):
        with open(browser.path(env or self.env)) as f:
            return json.load(f)


class SetupTest(Case):
    def test_setup_saves_for_this_instance_only(self):
        d = self.profile("chrome-hub")
        rc, _ = self.setup_lane(d, env=self.hub_env)
        self.assertEqual(rc, 0)
        self.assertEqual(browser.path(self.hub_env), os.path.join(self.home, ".config/opsctl-hub/opsctl/browser.json"))
        self.assertEqual(self.config(self.hub_env)["user_data_dir"], d)
        self.assertEqual(stat.S_IMODE(os.stat(browser.path(self.hub_env)).st_mode), 0o600)
        self.assertIsNone(browser.load(self.env))
        self.assertEqual(browser.load(self.hub_env)["profile"], "Default")

    def test_no_config_means_no_browser(self):
        self.assertIsNone(browser.load(self.env))

    def test_default_chrome_dirs_are_refused_also_by_symlink(self):
        link = os.path.join(self.home, "link")
        for i, rel in enumerate((".config/google-chrome", ".config/chromium")):
            d = self.profile(*rel.split("/"))
            if i == 0:
                os.symlink(d, link)
            for p in (d, link, os.path.join(d, "Default"), os.path.dirname(d)):
                os.makedirs(os.path.join(p, "Default"), exist_ok=True)
                rc, text = self.setup_lane(p)
                self.assertEqual(rc, 2, p)
                self.assertIn("default", text)
                self.assertIn("--user-data-dir=", text)
        self.assertIsNone(browser.load(self.env))

    def test_a_dir_of_another_user_is_refused(self):
        d = self.profile("theirs")
        with mock.patch("opsctl.browser.os.getuid", return_value=os.getuid() + 1):
            rc, text = self.setup_lane(d)
        self.assertEqual(rc, 2)
        self.assertIn("another OS user", text)

    def test_the_sibling_lanes_dir_is_refused(self):
        d = self.profile("chrome-a")
        self.profile("chrome-a", name="Profile 1")
        nested = self.profile("chrome-a", "inner")
        self.assertEqual(self.setup_lane(d)[0], 0)
        for p, name in ((d, "Default"), (d, "Profile 1"), (nested, "Default"), (self.home, "chrome-a")):
            rc, text = self.setup_lane(p, name, env=self.hub_env)
            self.assertEqual(rc, 2, p)
            self.assertIn("another lane", text)
        self.assertIsNone(browser.load(self.hub_env))
        self.assertEqual(self.setup_lane(self.profile("chrome-b"), env=self.hub_env)[0], 0)

    def test_a_sibling_config_that_cannot_be_read_refuses(self):
        p = browser.path(self.hub_env)
        os.makedirs(os.path.dirname(p))
        with open(p, "w") as f:
            f.write("{")
        self.assertEqual(self.setup_lane(self.profile("chrome-a"))[0], 2)

    def test_two_configs_edited_to_one_dir_are_refused_on_use(self):
        d = self.profile("chrome-a")
        self.setup_lane(d)
        p = browser.path(self.hub_env)
        os.makedirs(os.path.dirname(p))
        with open(p, "w") as f:
            json.dump(self.config(), f)
        with self.assertRaises(browser.Unusable) as e:
            browser.usable_dir(self.env, browser.load(self.env))
        self.assertEqual(e.exception.state, "other-lane")

    def test_agents_cannot_run_any_command(self):
        d = self.profile("chrome-a")
        for extra in ({"OPSCTL_ROLE": "devops"}, {"OPSCTL_JOB_ID": "j1"}):
            env = dict(self.env, **extra)
            for argv in (("setup", "--user-data-dir", d, "--profile-name", "Default"), ("allow", "example.com"),
                         ("off",), ("check",)):
                self.assertEqual(self.run_cmd(*argv, env=env)[0], 2, argv)
        self.assertIsNone(browser.load(self.env))

    def test_missing_dir_or_profile_and_bad_names_are_refused(self):
        d = self.profile("chrome-a")
        for p, name in ((os.path.join(self.home, "nope"), "Default"), (d, "Profile 9"), (d, "../chrome-a/Default"),
                        (d, ""), ("chrome-a", "Default")):
            self.assertEqual(self.setup_lane(p, name)[0], 2, (p, name))

    def test_output_never_names_the_profile_dir(self):
        d = self.profile("chrome-secret")
        self.assertNotIn("chrome-secret", self.setup_lane(d)[1])
        self.assertNotIn("chrome-secret", self.setup_lane(d, env=self.hub_env)[1])

    def test_an_unreadable_config_is_an_error_not_an_empty_one(self):
        self.setup_lane(self.profile("chrome-a"))
        for text in ("{", "[]", '{"user_data_dir": 3, "profile": "Default", "sites": []}',
                     '{"user_data_dir": "/x", "profile": "Default", "sites": ["claude.ai"]}'):
            with open(browser.path(self.env), "w") as f:
                f.write(text)
            with self.assertRaises(browser.Unusable, msg=text):
                browser.load(self.env)

    def test_off_removes_the_browser(self):
        self.setup_lane(self.profile("chrome-a"))
        self.assertEqual(self.run_cmd("off")[0], 0)
        self.assertIsNone(browser.load(self.env))
        self.assertEqual(self.run_cmd("off")[0], 0)


class AllowTest(Case):
    def setUp(self):
        super().setUp()
        self.setup_lane(self.profile("chrome-a"))

    def test_github_is_the_start_list_and_the_owner_adds_sites(self):
        self.assertEqual(browser.sites(browser.load(self.env)), ["github.com"])
        self.assertEqual(self.run_cmd("allow", "Dash.Example.com")[0], 0)
        self.assertEqual(browser.sites(browser.load(self.env)), ["github.com", "dash.example.com"])

    def test_setup_again_keeps_the_sites(self):
        self.run_cmd("allow", "dash.example.com")
        self.setup_lane(self.profile("chrome-b"))
        self.assertEqual(browser.sites(browser.load(self.env)), ["github.com", "dash.example.com"])

    def test_sites_whose_terms_bar_it_are_refused_with_the_reason(self):
        for site in ("claude.ai", "claude.com", "platform.claude.com", "cloudflare.com", "dash.cloudflare.com"):
            rc, text = self.run_cmd("allow", site)
            self.assertEqual(rc, 2, site)
            self.assertIn("terms", text.lower())
        self.assertEqual(browser.sites(browser.load(self.env)), ["github.com"])

    def test_only_a_plain_host_name_is_a_site(self):
        for site in ("https://example.com", "example.com/x", "*.example.com", "u@example.com", "localhost", "1.2.3.4",
                     "example.com:8443", "", "ex ample.com", "exämple.com"):
            self.assertEqual(self.run_cmd("allow", site)[0], 2, site)

    def test_allow_needs_a_browser(self):
        self.assertEqual(self.run_cmd("allow", "example.com", env=self.hub_env)[0], 2)


class CliTest(Case):
    def test_opsctl_browser_is_dispatched(self):
        from opsctl import cli
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch("sys.stdout", io.StringIO()) as out:
            self.assertEqual(cli.main(["browser", "off"]), 0)
        self.assertIn("no browser", out.getvalue())


if __name__ == "__main__":
    unittest.main()
