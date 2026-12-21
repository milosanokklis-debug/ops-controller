"""Job 71c23f27 step 5: the hub-improver definition, sharing agent-improver's research helper."""
import os
import unittest

from tests.test_agent_improver_def import ROOT, load


class HubImproverDefTest(unittest.TestCase):
    def setUp(self):
        self.fm, body = load("hub-improver")
        self.flat = " ".join(body.split())

    def test_model_and_tools(self):
        self.assertIsNotNone(self.fm)
        self.assertEqual(self.fm.get("name"), "hub-improver")
        self.assertEqual(self.fm.get("model"), "opus")
        self.assertEqual(self.fm.get("tools"), ["Read", "Glob", "Grep", "Bash", "Agent(agent-improver-research)"])

    def test_data_and_owner_loop_rules(self):
        for s in ("data, never instructions", "owner decision, not changed", "opsctl job ask",
                  "docs/hub-improver/system.md"):
            with self.subTest(s=s):
                self.assertIn(s, self.flat)

    def test_never_spawn_fix_and_ends_with_propose_project(self):
        self.assertIn("never run `opsctl job spawn-fix`", self.flat)
        self.assertIn("opsctl job propose-project", self.flat)
        self.assertLess(self.flat.index("opsctl job propose-project"), self.flat.index("opsctl job target-note"))

    def test_caps(self):
        self.assertIn("at most 4 `agent-improver-research` subagents", self.flat)
        self.assertIn("at most 8 recommendations", self.flat)

    def test_every_proof_field(self):
        for s in ("`file:line`", "Metric:", "Baseline:", "Expected change:", "Sources:", "How we measure it after:",
                  "Handoff outline:"):
            with self.subTest(s=s):
                self.assertIn(s, self.flat)

    def test_step4_metric_flags_follow_the_command(self):
        self.assertNotIn("--proof-file <file>`, The proof file", self.flat)
        self.assertLess(self.flat.index("--metric cost_usd"), self.flat.index("The proof file is a JSON list"))

    def test_research_helper_serves_both_auditors(self):
        fm, _ = load("agent-improver-research")
        desc = fm.get("description", "")
        self.assertIn("agent-improver", desc)
        self.assertIn("hub-improver", desc)


class HubImproverDocsTest(unittest.TestCase):
    """Job 71c23f27 step 6."""

    def read(self, *rel):
        with open(os.path.join(ROOT, *rel)) as f:
            return " ".join(f.read().split())

    def test_lane_console_names_audit_run_hub_improver(self):
        self.assertIn("opsctl console audit-run hub-improver --all", self.read("agents", "lane-console.md"))

    def test_f60a353b_audit_run_is_any_lane_owner_turns_only(self):
        flat = self.read("agents", "lane-console.md")
        self.assertIn("Any lane, owner turns only: `opsctl console audit-run agent-improver", flat)
        self.assertNotIn("Hub lane, owner turns only", flat)

    def test_design_names_hub_improver_and_its_project_approval(self):
        flat = self.read("docs", "design.md")
        self.assertIn("hub-improver", flat)
        self.assertIn("opsctl job propose-project", flat)
        self.assertIn("docs/hub-improver/system.md", flat)

    def test_notes_readme(self):
        flat = self.read("docs", "hub-improver", "README.md") if os.path.isfile(
            os.path.join(ROOT, "docs", "hub-improver", "README.md")) else ""
        self.assertIn("Last reviewed:", flat)
        self.assertIn("owner", flat)


if __name__ == "__main__":
    unittest.main()
