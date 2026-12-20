"""Job efe9950d, finding 36fd9037: agent-audit must not file false findings (clean decoys in a self-test)."""
import unittest

from tests.test_agent_improver_def import load


class AuditFalseFindingTest(unittest.TestCase):
    def test_audit_files_nothing_for_clean_text(self):
        _, body = load("agent-audit")
        flat = " ".join(body.split())
        self.assertRegex(flat, r"(?i)false finding.{0,200}(clean|decoy)")
