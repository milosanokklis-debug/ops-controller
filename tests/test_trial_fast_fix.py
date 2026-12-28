"""The trial's check of the rules on main (scripts/trial_fast_fix.py). The trial itself needs GitHub: docs/design.md, "Fast fixes"."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import trial_fast_fix  # noqa: E402 (needs the path above)


class MainRulesTest(unittest.TestCase):
    def rules(self, types=("pull_request", "required_status_checks"), checks=("verify",), **ruleset):
        trial = trial_fast_fix.Trial.__new__(trial_fast_fix.Trial)
        required = {"required_status_checks": [{"context": c} for c in checks]}
        answers = {"rules/branches/main": [{"type": t, "ruleset_id": 7, "parameters": required if "checks" in t else {}} for t in types],
                   "rulesets/7": {"enforcement": "active", "bypass_actors": [], **ruleset}}
        trial.api = answers.__getitem__
        return trial.main_rules()

    def test_an_active_ruleset_with_a_pr_and_verify_and_no_bypass_passes(self):
        ok, said = self.rules()
        self.assertTrue(ok)
        self.assertIn("no push was tried", said)

    def test_anything_less_fails(self):
        for name, kw in (("no rules", {"types": ()}), ("no PR", {"types": ("required_status_checks",)}),
                         ("no check", {"types": ("pull_request",)}), ("another check", {"checks": ("lint",)}),
                         ("only evaluated", {"enforcement": "evaluate"}), ("a bypass", {"bypass_actors": [{"actor_id": 5}]}),
                         ("a bypass list this reader may not see", {"bypass_actors": None})):
            with self.subTest(name):
                self.assertFalse(self.rules(**kw)[0])
