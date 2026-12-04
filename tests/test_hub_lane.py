"""hub-lane-controller step 1 and 8: `hub` is a lane everywhere in the controller; the hub-lane console prompt."""
import json
import os
import unittest

from opsctl import console, qa, settings, setup
from tests.fakes import tmpdir


class HubLaneTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.p = os.path.join(self.tmp.name, "settings.json")

    def _load(self, lane):
        with open(self.p, "w") as f:
            json.dump({"lane": lane}, f)
        return settings.load({"OPSCTL_SETTINGS": self.p})

    def test_settings_load_hub_lane(self):
        self.assertEqual(self._load("hub")["lane"], "hub")

    def test_settings_unknown_lane_raises(self):
        with self.assertRaises(settings.SettingsError) as e:
            self._load("ops")
        self.assertIn("personal, work or hub", str(e.exception))

    def test_setup_parser_accepts_hub(self):
        self.assertEqual(setup.parser().parse_args(["--lane", "hub"]).lane, "hub")

    def test_console_accepts_hub(self):
        c = console.Console(None, None, home=self.tmp.name, env={}, state_dir=self.tmp.name, lane="hub")
        self.assertEqual(c.lane, "hub")

    def test_hub_job_needs_qa_kevin(self):
        self.assertTrue(qa.required({"lane": "hub", "agent": "ops-builder"}, {"lane": "hub", "qa_kevin": False}))
        self.assertTrue(qa.required({}, {"lane": "hub", "qa_kevin": False}))
        self.assertFalse(qa.required({"lane": "personal"}, {"lane": "personal", "qa_kevin": False}))


class HubPromptTest(unittest.TestCase):
    def test_hub_prompt_limits_the_console_to_hub_repos(self):
        from opsctl import footprint
        p = console.prompt("hub", {"kind": "owner", "messages": []})
        self.assertIn("not_hub_repo", p)
        for name in footprint.HUB_REPOS:
            self.assertIn(name, p)

    def test_other_lanes_have_no_hub_rule(self):
        for lane in ("personal", "work"):
            p = console.prompt(lane, {"kind": "owner", "messages": []})
            self.assertNotIn("not_hub_repo", p)

    def test_lane_console_agent_lists_the_hub_lane(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name in ("lane-console.md", "lane-console-events.md"):
            with open(os.path.join(root, "agents", name)) as f:
                self.assertIn("`hub`", f.read(), name)


if __name__ == "__main__":
    unittest.main()
