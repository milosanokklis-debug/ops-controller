"""Every `opsctl browser` command that opsctl prints acts on the lane it speaks about."""
import io
import json
import os
import re
import subprocess
import unittest
from unittest import mock

from opsctl import browser, browser_session as bs
from tests import test_browser_config as t1

COMMAND = re.compile(r"(OPSCTL_INSTANCE=hub )?opsctl browser (?:setup|check|allow|off)\b")


class PrintedCommands(t1.Case):
    def printed(self, env):
        """The text of each place that prints a command to run."""
        texts = {"sign_in_step": browser.sign_in_step(env)}
        texts["setup"] = self.setup_lane(self.profile("chrome-" + env.get("OPSCTL_INSTANCE", "default")), env=env)[1]
        with mock.patch.object(bs, "preflight"), mock.patch.object(bs, "signed_in", side_effect=bs.Failed("gone")):
            texts["check"] = self.run_cmd("check", env=env)[1]
        with mock.patch("shutil.which", return_value=None), self.assertRaises(browser.Unusable) as e:
            bs.chrome_binary(env)
        texts["chrome"] = str(e.exception)
        with self.assertRaises(browser.Unusable) as e:
            bs._keyring(dict(env, PATH=self.home))
        texts["keyring"] = str(e.exception)
        with open(browser.path(env), "w") as f:
            f.write("{")
        with self.assertRaises(browser.Unusable) as e:
            browser.load(env)
        texts["load"] = str(e.exception)
        os.remove(browser.path(env))
        with mock.patch.object(bs, "CliHub"), mock.patch.object(bs.signal, "signal"), \
                mock.patch("sys.stdout", io.StringIO()) as out:
            bs.main(env)
        texts["session"] = json.loads(out.getvalue())[1]
        return texts

    def test_a_named_instance_selects_itself_in_every_command(self):
        for place, text in self.printed(self.hub_env).items():
            found = COMMAND.findall(text)
            self.assertTrue(found, (place, text))
            self.assertTrue(all(found), (place, text))

    def test_the_default_instance_names_none(self):
        for place, text in self.printed(self.env).items():
            self.assertTrue(COMMAND.search(text), (place, text))
            self.assertNotIn("OPSCTL_INSTANCE", text, place)

    def test_the_printed_setup_command_run_in_a_plain_shell_saves_to_the_hub(self):
        fix = json.loads(self.run_cmd("check", "--json", env=self.hub_env)[1])["fix"]
        command = next(c for c in re.findall(r"`([^`]+)`", fix) if "browser setup" in c)
        self.profile(".local", "share", "opsctl-browser", "hub")
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = dict(self.env, PATH=os.path.join(root, "bin") + ":/usr/bin:/bin")
        p = subprocess.run(["sh", "-c", command], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertTrue(os.path.exists(browser.path(self.hub_env)))
        self.assertFalse(os.path.exists(browser.path(self.env)))


if __name__ == "__main__":
    unittest.main()
