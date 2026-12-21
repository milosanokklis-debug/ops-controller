import unittest
from pathlib import Path

AGENT = Path(__file__).resolve().parent.parent / "agents" / "project-console.md"


class ProjectConsoleFlagCommand(unittest.TestCase):
    def test_flag_shows_reason_and_clear_is_separate(self):
        text = AGENT.read_text()
        self.assertIn('opsctl console flag <id> <kind> "<reason>"', text)
        self.assertIn("opsctl console clear <id> <kind>", text)
        self.assertNotIn("flag|clear <id> <kind>", text)


if __name__ == "__main__":
    unittest.main()
