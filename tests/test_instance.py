"""hub-lane-controller step 2: OPSCTL_INSTANCE=hub gets its own settings, state, work root and ops-hub config; the
default instance keeps today's paths."""
import os
import subprocess
import unittest
from unittest import mock

from opsctl import config, settings, workspace
from opsctl.hub import CliHub
from tests.fakes import tmpdir

try:
    from opsctl import instance
except ImportError:  # red: the module does not exist yet
    instance = None


def _hub_env(env):
    """The env CliHub hands the ops-hub CLI."""
    seen = {}

    def run(argv, env=None, **kw):
        seen["env"] = env
        return subprocess.CompletedProcess(argv, 0, "{}", "200 OK")
    with mock.patch("opsctl.hub.subprocess.run", run):
        CliHub(cli="ops-hub", env=env).call("GET", "/x")
    return seen["env"]


class InstanceTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(instance, "opsctl.instance is missing")
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.h = self.tmp.name

    def test_hub_instance_paths(self):
        env = {"HOME": self.h, "OPSCTL_INSTANCE": "hub"}
        instance.apply(env)
        self.assertEqual(settings.path(env), os.path.join(self.h, ".config/opsctl-hub/opsctl/settings.json"))
        self.assertEqual(config.state_dir(env), os.path.join(self.h, ".local/state/opsctl-hub"))
        self.assertEqual(workspace.work_root(env, settings.load(env)), os.path.join(self.h, "code-hub"))
        self.assertIsNone(workspace.legacy_root(env))

    def test_hub_instance_ops_hub_env(self):
        env = {"HOME": self.h, "OPSCTL_INSTANCE": "hub", "XDG_CONFIG_HOME": "/mine", "PATH": "/bin"}
        instance.apply(env)
        sub = _hub_env(env)
        self.assertEqual(sub["XDG_CONFIG_HOME"], os.path.join(self.h, ".config/opsctl-hub"))
        self.assertEqual(sub["OPS_HUB_KEY_STORE"], "file")
        self.assertEqual(sub["PATH"], "/bin")
        self.assertEqual(env["XDG_CONFIG_HOME"], "/mine")
        self.assertNotIn("OPS_HUB_KEY_STORE", env)

    def test_user_overrides_win(self):
        env = {"HOME": self.h, "OPSCTL_INSTANCE": "hub", "OPSCTL_STATE_DIR": "/s", "OPSCTL_WORK_ROOT": "/w",
               "OPSCTL_SETTINGS": "/c.json"}
        instance.apply(env)
        self.assertEqual((env["OPSCTL_STATE_DIR"], env["OPSCTL_WORK_ROOT"], env["OPSCTL_SETTINGS"]),
                         ("/s", "/w", "/c.json"))

    def test_unknown_instance_refused(self):
        with self.assertRaises(ValueError):
            instance.apply({"HOME": self.h, "OPSCTL_INSTANCE": "../x"})

    def test_default_instance_paths_unchanged(self):
        env = {"HOME": self.h}
        instance.apply(env)
        self.assertEqual(env, {"HOME": self.h})
        self.assertEqual(settings.path(env), os.path.join(self.h, ".config/opsctl/settings.json"))
        self.assertEqual(config.state_dir(env), os.path.join(self.h, ".local/state/opsctl"))
        self.assertEqual(workspace.work_root(env, settings.load(env)), os.path.join(self.h, "code"))
        self.assertEqual(workspace.legacy_root(env), os.path.join(self.h, ".local/share/opsctl/work"))
        self.assertIs(_hub_env(env), env)


if __name__ == "__main__":
    unittest.main()


class AgentEnvTest(unittest.TestCase):
    def test_agents_keep_the_instance(self):
        # a hub Builder's `opsctl job ...` must reach the hub's ops-hub config, not the default one
        from opsctl import agents, console
        base = {"HOME": "/h", "PATH": "/bin", "OPSCTL_INSTANCE": "hub", "OPSCTL_WORK_ROOT": "/h/code-hub",
                "OPSCTL_SETTINGS": "/h/.config/opsctl-hub/opsctl/settings.json"}
        t = tmpdir()
        self.addCleanup(t.cleanup)
        for e in (agents.env(base, "builder", "j1", t.name),
                  console.console_env(base, "hub", "/h/.local/state/opsctl-hub", "t")):
            self.assertEqual(e.get("OPSCTL_INSTANCE"), "hub")
            self.assertEqual(e.get("OPSCTL_WORK_ROOT"), "/h/code-hub")
