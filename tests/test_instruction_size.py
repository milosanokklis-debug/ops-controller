import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "scripts", "instruction_size.py")


def write(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def run(root, *args):
    return subprocess.run([sys.executable, SCRIPT, "--root", root, *args], capture_output=True, text=True)


class InstructionSizeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        r = self.tmp.name
        write(r, "agents/x.md", "word " * 20 + "\n")
        write(r, "agents/y.md", "a b c\nd e\n")
        write(r, "skills/s/SKILL.md", "one two three\n")
        write(r, "docs/hub/guide.md", "g h\n")
        write(r, "docs/handoff-template.md", "t\n")
        write(r, "CLAUDE.md", "c c\n")

    def test_json_reports_files_and_groups(self):
        res = run(self.tmp.name, "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["files"]["agents/x.md"], {"words": 20, "lines": 1})
        self.assertEqual(out["files"]["agents/y.md"], {"words": 5, "lines": 2})
        groups = out["groups"]
        self.assertEqual(groups["agents"]["words"], 25)
        self.assertEqual(groups["agents"]["files"], 2)
        self.assertEqual(groups["skills"]["words"], 3)
        self.assertEqual(groups["claude-md"]["words"], 2)
        self.assertEqual(groups["handoff-template"]["words"], 1)
        self.assertEqual(groups["hub-docs"]["words"], 2)

    def test_hub_docs_counts_the_api_page_of_ops_hub(self):
        write(self.tmp.name, "docs/api.md", "one two three four five six seven\n")
        out = json.loads(run(self.tmp.name, "--json").stdout)
        self.assertEqual(out["files"]["docs/api.md"], {"words": 7, "lines": 1})
        self.assertEqual(out["groups"]["hub-docs"], {"files": 2, "words": 9, "lines": 2})

    def test_max_words_fails_over_cap_and_names_file(self):
        res = run(self.tmp.name, "--max-words", "agents/x.md=10")
        self.assertEqual(res.returncode, 1)
        self.assertIn("agents/x.md", res.stderr)

    def test_max_words_passes_under_cap(self):
        self.assertEqual(run(self.tmp.name, "--max-words", "agents/x.md=20").returncode, 0)


if __name__ == "__main__":
    unittest.main()
