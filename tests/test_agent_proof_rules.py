"""proof-first step 7: every judging agent names `--proof-file` on the command it calls; the kit reviewers give a
`Proof:` per finding; dev-loop passes the reviewers' proofs to `opsctl job review --proof-file`."""
import os
import re
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*p):
    with open(os.path.join(ROOT, *p)) as f:
        return f.read()


def flat(text):
    return " ".join(text.split())


# agent -> the commands it calls that now carry --proof-file
COMMANDS = {
    "qa-kevin": ["opsctl job qa"],
    "bigbosssteven": ["opsctl job answer"],
    "devops": ["opsctl job fix-pr", "opsctl job ci-push"],
    "agent-improver": ["opsctl job finding"],
    "hub-improver": ["opsctl job finding"],
    "agent-audit": ["opsctl job finding"],
    "hub-audit": ["opsctl job finding"],
    "project-manager": ["opsctl project change", "opsctl project answer", "opsctl project escalate"],
    "project-scribe": ["opsctl project change"],
}


class AgentProofRulesTest(unittest.TestCase):
    def test_each_agent_names_proof_file_on_its_command(self):
        for agent, cmds in COMMANDS.items():
            text = flat(read("agents", agent + ".md"))
            for cmd in cmds:
                spans = re.findall(re.escape(cmd) + r"[^`]*`", text)
                self.assertTrue(spans, (agent, cmd))
                self.assertTrue(any("--proof-file" in s for s in spans), (agent, cmd))

    def test_hub_improver_sections_carry_a_proof_line(self):
        self.assertIn("Proof:", read("agents", "hub-improver.md"))

    def test_kit_reviewers_give_a_proof_per_finding(self):
        for name in ("reviewer", "verifier", "simplicity-reviewer"):
            text = read("plugins", "kit-code", "agents", name + ".md")
            self.assertRegex(text, r"(?m)^\s*(- )?\**Proof:", name)

    def test_dev_loop_passes_the_proofs_to_review(self):
        text = flat(read("plugins", "kit-code", "skills", "dev-loop", "SKILL.md"))
        self.assertRegex(text, r"opsctl job review[^`|]*--proof-file")
        self.assertIn("Proof:", text)

    def test_builders_record_the_gate_with_a_proof_file(self):
        for name in ("builder", "agent-maker", "ui-layout"):
            text = flat(read("agents", name + ".md"))
            self.assertRegex(text, r"opsctl job review --review[^`]*--proof-file", name)

    def test_builder_review_commands_are_complete(self):
        text = flat(read("agents", "builder.md"))
        spans = re.findall(r"opsctl job review --review[^`]*", text)
        self.assertTrue(spans)
        for span in spans:
            for flag in ("--review PASS|FAIL", "--verdict PASS|FAIL", "--proof-file"):
                self.assertIn(flag, span)

    def test_no_file_still_says_ac_01_to_ac_23(self):
        r = subprocess.run(["git", "grep", "-l", "AC-01..AC-23", "--", ".", ":!tests/test_agent_proof_rules.py"],
                           cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
