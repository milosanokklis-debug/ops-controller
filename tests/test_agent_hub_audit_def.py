"""Finding 7653ce0e: hub-audit.md does not repeat the memory rules the listener's RULES put in every prompt."""
import unittest
from pathlib import Path

DEF = Path(__file__).resolve().parent.parent / "agents/hub-audit.md"


class HubAuditMemory(unittest.TestCase):
    def test_memory_rules_not_repeated(self):
        text = DEF.read_text()
        self.assertNotIn("Do not re-file work", text)
        self.assertNotIn("Do not undo an earlier fix", text)

    def test_open_finding_rule_kept(self):
        self.assertIn("A finding still `open` with no fix job", DEF.read_text())


if __name__ == "__main__":
    unittest.main()
