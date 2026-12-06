"""auditors-selftest: `opsctl audit selftest` runs each auditor on seeded fixtures (no claude here: scripted
sessions against the in-memory hub) and passes only when the expected findings and a dry-run fix come back."""
import os
import unittest

from opsctl import selftest
from tests.agentsim import ScriptLauncher
from tests.fakes import tmpdir
from tests.memhub3 import World


def files(*found, fix=True):
    def script(h):
        for kind, fp, summary in found:
            h.job("finding", "--kind", kind, "--fingerprint", fp, "--summary", summary)
        if fix:
            p = os.path.join(h.env["OPSCTL_SELFTEST_DIR"], "handoff.md")
            with open(p, "w") as f:
                f.write("# Fix\nRemove the model switch.")
            h.job("spawn-fix", "--finding", "selftest-1", "--handoff-file", p, "--agent", "ops-builder", "--tier",
                  "sonnet", "--mode", "light", "--title", "Drop the model switch")
        h.job("target-note", "--outcome", "fixed" if fix else "nothing", "--text", "done")
    return script


CACHE = ("cost", "model-switch", "Switching to a cheaper model mid-run breaks the prompt cache")
DUP = ("clarity", "dup-block", "The same instruction block is repeated word for word")


class AuditorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.w = World()
        self.hub = self.w.device("d1", "hub")

    def run_(self, key, script, ticks=1, timeout=60):
        self.launcher = ScriptLauncher(self.hub, [(key, script, ticks)])
        return selftest.run_auditor(key, self.launcher, {"PATH": "/bin"}, self.tmp.name, timeout=timeout,
                                    sleep=lambda s: None)

    def test_expected_findings_and_a_dry_run_fix_pass(self):
        got = self.run_("agent-audit", files(CACHE, DUP))
        self.assertTrue(got["passed"], got)
        self.assertEqual((got["missing"], got["fix_ok"], got["errors"]), ([], True, []))
        cmd, env = self.launcher.launched[0]
        self.assertEqual(env["OPSCTL_SELFTEST_AUDITOR"], "agent-audit")
        self.assertEqual(env["OPSCTL_AUDIT_TARGET"], "agents/selftest-fixture.md")
        self.assertIn("Target\nagents/selftest-fixture.md", cmd.stdin)
        self.assertIn("cheaper model", cmd.stdin)  # the fixture's text is in the prompt
        self.assertEqual((self.w.findings, self.w.jobs, self.w.target_notes), ([], {}, []))

    def test_a_missing_finding_fails_and_names_it(self):
        got = self.run_("agent-audit", files(CACHE))
        self.assertFalse(got["passed"])
        self.assertEqual(got["missing"], ["duplicate"])
        self.assertEqual(len(got["findings"]), 1)

    def test_no_dry_run_fix_fails(self):
        got = self.run_("agent-audit", files(CACHE, DUP, fix=False))
        self.assertFalse(got["passed"])
        self.assertFalse(got["fix_ok"])

    def test_hub_audit_on_the_module_fixture(self):
        got = self.run_("hub-audit", files(("bug", "mean-off-by-one", "mean() divides by len(xs) - 1")))
        self.assertTrue(got["passed"], got)
        self.assertEqual(self.launcher.launched[0][1]["OPSCTL_AUDIT_TARGET"], "opsctl/selftest_fixture.py")
        self.assertIn("len(xs) - 1", self.launcher.launched[0][0].stdin)

    def test_a_session_past_the_timeout_is_killed_and_fails(self):
        got = self.run_("agent-audit", files(CACHE, DUP), ticks=10 ** 6, timeout=0)
        self.assertFalse(got["passed"])
        self.assertIn("timeout", got["errors"])
        self.assertEqual(got["findings"], [])


class SweepTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)

    def test_the_seeded_tree_plans_each_kind_and_removes_nothing(self):
        got = selftest.run_sweep(self.tmp.name, 1795640000)
        self.assertTrue(got["passed"], got)
        self.assertEqual((got["missing"], got["errors"]), ([], []))
        self.assertEqual(sorted({p.split(" ", 1)[0] for p in got["planned"]}), ["qualify", "tmp", "wt"])
        for p in got["seeded"]:
            self.assertTrue(os.path.exists(p), p)

    def test_nothing_old_fails_with_the_missing_kinds(self):
        got = selftest.run_sweep(self.tmp.name, 1795640000, days={"qualify": 100, "tmp": 100})
        self.assertFalse(got["passed"])
        self.assertEqual(got["missing"], ["qualify", "tmp"])


if __name__ == "__main__":
    unittest.main()
