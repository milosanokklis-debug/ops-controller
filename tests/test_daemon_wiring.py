"""The production daemon factory wires the settings' GitHub account map into every Run."""
import unittest

from opsctl import cli
from opsctl.accounts import GitHub
from tests.fakes import FakeLauncher, MemHub, make_kit, tmpdir


class FactoryTest(unittest.TestCase):
    def test_run_gets_account_map(self):
        with tmpdir() as d:
            kit, runs = make_kit(d)
            conf = {"github": {"default": "me", "accounts": {"me/app": "work-me"}}}
            make = cli.run_factory(conf, kit, runs, FakeLauncher(), MemHub(), {"PATH": "/bin"})
            r = make({"id": "j1", "repo": "me/app", "path": "", "prompt": "p"})
            self.assertIsInstance(r.github, GitHub)
            self.assertEqual(r.github.github, conf["github"])


if __name__ == "__main__":
    unittest.main()
