"""Step 1: the shared claim-proof format (opsctl/proof.py) every judging agent attaches, and the claim-word check."""
import json
import os
import tempfile
import unittest

from opsctl import proof


def _file(items):
    f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    json.dump(items, f)
    f.close()
    return f.name


class ParseClaimProofTest(unittest.TestCase):
    def parse(self, items):
        path = _file(items)
        self.addCleanup(os.unlink, path)
        return proof.parse_claim_proof(path)

    def refused(self, items, *words):
        with self.assertRaises(proof.Refused) as cm:
            self.parse(items)
        for w in words:
            self.assertIn(w, str(cm.exception))

    def test_cmd_excerpt_is_cut_to_its_600_character_tail(self):
        [item] = self.parse([{"kind": "cmd", "command": "pytest -q", "exit": 0, "excerpt": "a" * 1400 + "b" * 600}])
        self.assertEqual(item["excerpt"], "b" * 600)
        self.assertEqual((item["kind"], item["command"], item["exit"]), ("cmd", "pytest -q", 0))

    def test_each_kind_parses(self):
        items = [{"kind": "ref", "ref": "opsctl/qa.py:12-20", "excerpt": "def check"},
                 {"kind": "metric", "name": "cost_usd", "before": 1.5},
                 {"kind": "metric", "name": "turns", "before": 9, "after": 3},
                 {"kind": "link", "url": "https://github.com/o/r/pull/1"}]
        self.assertEqual(self.parse(items), items)

    def test_empty_list_is_refused(self):
        self.refused([], "1 to 10")

    def test_eleven_items_are_refused(self):
        self.refused([{"kind": "link", "url": "https://x.io/%d" % i} for i in range(11)], "1 to 10")

    def test_unknown_kind_names_the_item(self):
        self.refused([{"kind": "link", "url": "https://x.io"}, {"kind": "vibes"}], "item 2", "vibes")

    def test_ref_without_line_names_the_item(self):
        self.refused([{"kind": "ref", "ref": "opsctl/qa.py"}], "item 1", "path:line")

    def test_cmd_without_exit_code_is_refused(self):
        self.refused([{"kind": "cmd", "command": "pytest"}], "item 1", "exit")

    def test_link_must_be_http(self):
        self.refused([{"kind": "link", "url": "file:///etc/passwd"}], "item 1", "http")

    def test_over_4000_characters_after_cutting_is_refused(self):
        self.refused([{"kind": "ref", "ref": "a.py:%d" % i, "excerpt": "x" * 600} for i in range(1, 9)], "4000")

    def test_not_json_is_refused(self):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        f.write("it works, trust me")
        f.close()
        self.addCleanup(os.unlink, f.name)
        with self.assertRaises(proof.Refused) as cm:
            proof.parse_claim_proof(f.name)
        self.assertIn("JSON", str(cm.exception))

    def test_missing_file_is_refused(self):
        with self.assertRaises(proof.Refused):
            proof.parse_claim_proof("/nonexistent/proof.json")


class ClaimsTest(unittest.TestCase):
    def test_claim_words(self):
        for text in ("it works now", "Fixed in PR #12", "tests PASS", "CI is green", "verified on main",
                     "resolved", "the change is safe"):
            self.assertTrue(proof.claims(text), text)

    def test_plain_text_is_no_claim(self):
        for text in ("network", "go with the default", "rework the parser", "unsafe-ish wording? no: passenger",
                     "use the greenfield repo", ""):
            self.assertFalse(proof.claims(text), text)


if __name__ == "__main__":
    unittest.main()
