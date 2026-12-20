"""Every Builder's prompt records per-step proofs; QA Kevin and the verifier check them and re-run a sample."""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILDERS = ("builder", "local-builder", "agent-maker", "ui-tokens", "ui-components", "ui-layout", "ui-state",
            "ui-qa", "ui-builder")
CHECKERS = ("agents/qa-kevin.md", "plugins/kit-code/agents/verifier.md")


def read(rel):
    with open(os.path.join(ROOT, rel)) as f:
        return f.read()


class ProofPromptsTest(unittest.TestCase):
    def test_each_builder_records_step_and_simplicity_proofs(self):
        for name in BUILDERS:
            text = read("agents/%s.md" % name)
            with self.subTest(name):
                self.assertIn("opsctl job proof run", text)
                self.assertIn("--step simplicity", text)
                self.assertIn("proof check", text)

    def test_qa_kevin_and_verifier_check_proofs_and_rerun_a_sample(self):
        for rel in CHECKERS:
            text = read(rel)
            with self.subTest(rel):
                self.assertIn("proof check", text)
                self.assertIn("at most 2", text)
                self.assertIn("--step qa --kind rerun", text)

    def test_dev_loop_and_project_manager_use_proofs(self):
        self.assertIn("opsctl job proof", read("plugins/kit-code/skills/dev-loop/SKILL.md"))
        self.assertIn("proof", read("agents/project-manager.md"))


if __name__ == "__main__":
    unittest.main()
