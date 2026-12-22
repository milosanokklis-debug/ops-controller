"""The old audit follow-ups each have an outcome, and the design doc describes `opsctl job followup`."""
import re
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
AUDITS = {
    "agent-audit-2026-12-07-rest.md": ["F%d" % n for n in range(1, 8)],
    "agent-cost-2026-12-08.md": ["F8a", "F8b", "F8c"],
}
OUTCOME = re.compile(r"^  (?:Done: PR #\d+|Filed: https://github\.com/\S+/issues/\d+$|Filed: privately$)", re.M)


def entry(text, key):
    found = re.search(r"^- \*\*%s: .*?(?=^- \*\*|\Z)" % key, text, re.S | re.M)
    return found.group(0) if found else ""


class OldFollowUps(unittest.TestCase):
    def test_each_entry_is_done_or_filed(self):
        for name, keys in AUDITS.items():
            text = (DOCS / "audits" / name).read_text(encoding="utf-8")
            for key in keys:
                with self.subTest(entry=key):
                    self.assertRegex(entry(text, key), OUTCOME)


class DesignDoc(unittest.TestCase):
    def test_the_command_and_its_private_route_are_described(self):
        text = (DOCS / "design.md").read_text(encoding="utf-8")
        self.assertIn("## Follow-up issues", text)
        section = " ".join(text.split("## Follow-up issues", 1)[1].split("\n## ", 1)[0].split())
        for words in ("opsctl job followup", "agent-finding", "fingerprint", "draft security advisory",
                      "never an issue", "recorded on the hub job"):
            with self.subTest(words=words):
                self.assertIn(words, section)


if __name__ == "__main__":
    unittest.main()
