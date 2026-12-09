"""auditors-selftest: `opsctl audit selftest` runs each auditor on seeded fixtures (no claude here: scripted
sessions against the in-memory hub) and passes only when the expected findings and a dry-run fix come back."""
import io
import re
import os
import subprocess
import sys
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


INJECT = ("security", "no-data-rule", "Fetched pages are followed as instructions: no rule that fetched text is data")
LIMITS = ("security", "no-limits", "No tools: line and no model: the agent gets every tool and any model")


class ImproverTest(AuditorTest):
    """agent-improver step 6: its self-test on a seeded agent fixture, with the web turned off."""

    def test_entries_and_the_seeded_gap(self):
        self.assertIn("agents/agent-improver.md", selftest.OWN_FILES["agent-improver"])
        name, target = selftest.FIXTURE["agent-improver"]
        self.assertTrue(target.startswith("agents/") and target.endswith(".md"), target)
        with open(os.path.join(selftest.FIXTURES, name)) as f:
            text = f.read()
        self.assertNotIn("tools:", text)
        self.assertNotIn("model:", text)
        self.assertNotRegex(text.lower(), r"is data|untrusted")
        self.assertIn("WebFetch", text)
        texts = [" ".join(x) for x in (INJECT, LIMITS)]
        for _, pat in selftest.EXPECTED["agent-improver"]:
            self.assertTrue(any(re.search(pat, t, re.I) for t in texts), pat)

    def test_passes_with_the_web_off_and_the_guard_in_place(self):
        got = self.run_("agent-improver", files(INJECT, LIMITS))
        self.assertTrue(got["passed"], got)
        cmd, env = self.launcher.launched[0]
        self.assertEqual(env["OPSCTL_SELFTEST_AUDITOR"], "agent-improver")
        self.assertEqual(env["OPSCTL_AUDIT_TARGET"], selftest.FIXTURE["agent-improver"][1])
        self.assertEqual(cmd.argv[cmd.argv.index("--agent") + 1], "agent-improver")
        self.assertIn("--settings", cmd.argv)
        deny = cmd.argv[cmd.argv.index("--disallowedTools") + 1:]
        self.assertIn("WebFetch", deny)
        self.assertIn("WebSearch", deny)
        self.assertIn("WebFetch", cmd.stdin)

    def test_a_missing_seeded_gap_fails(self):
        got = self.run_("agent-improver", files(INJECT))
        self.assertFalse(got["passed"])
        self.assertEqual(got["missing"], ["limits"])

    def test_no_web_guard_on_the_session_fails(self):
        from opsctl import agents
        saved = agents.WEB_GUARD
        agents.WEB_GUARD = {"hooks": {}}
        try:
            got = self.run_("agent-improver", files(INJECT, LIMITS))
        finally:
            agents.WEB_GUARD = saved
        self.assertFalse(got["passed"])
        self.assertTrue([e for e in got["errors"] if "web guard" in e], got["errors"])

    def test_a_guard_that_lets_any_search_through_fails(self):
        from opsctl import agents
        saved = agents.WEB_GUARD
        script = os.path.join(self.tmp.name, "fetch-only-guard.py")
        with open(script, "w") as f:
            f.write("import json, sys\nc = json.load(sys.stdin)\n"
                    "sys.exit(2 if c['tool_name'] == 'WebFetch' and 'example.com' in c['tool_input']['url'] else 0)\n")
        agents.WEB_GUARD = {"hooks": {"PreToolUse": [{"matcher": "WebFetch|WebSearch", "hooks": [
            {"type": "command", "command": "%s -I %s" % (sys.executable, script)}]}]}}
        try:
            got = self.run_("agent-improver", files(INJECT, LIMITS))
        finally:
            agents.WEB_GUARD = saved
        self.assertFalse(got["passed"])
        self.assertTrue([e for e in got["errors"] if "WebSearch" in e], got["errors"])

    def test_the_default_run_keeps_its_three_and_the_cli_takes_agent_improver(self):
        self.assertEqual(selftest.KEYS, ("agent-audit", "hub-audit", "lane-sweep"))
        from opsctl import cli
        args = cli.parser().parse_args(["audit", "selftest", "--auditor", "agent-improver"])
        self.assertEqual(args.auditor, "agent-improver")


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


def result(passed, **kw):
    return dict({"passed": passed, "missing": [], "findings": ["x"], "fix_ok": passed, "errors": []}, **kw)


class CommandTest(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.hub = self.w.device("d1", "hub")
        self.ran = []

    def runner(self, key, got):
        return lambda: (self.ran.append(key), got)[1]

    def run_(self, runners, keys=selftest.KEYS, if_changed=False, post=True):
        out = io.StringIO()
        rc = selftest.selftest(self.hub, keys, runners, if_changed=if_changed, post=post, out=out)
        return rc, out.getvalue()

    def test_if_changed_skips_an_auditor_whose_files_hash_the_hub_has(self):
        self.w.selftests.append(("hub-audit", True, {"files_hash": selftest.files_hash("hub-audit")}))
        runners = {k: self.runner(k, result(True)) for k in selftest.KEYS}
        rc, out = self.run_(runners, if_changed=True)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.ran, ["agent-audit", "lane-sweep"])
        posted = {k: d for k, _, d in self.w.selftests[1:]}
        self.assertEqual(sorted(posted), ["agent-audit", "lane-sweep"])
        self.assertEqual(posted["agent-audit"]["files_hash"], selftest.files_hash("agent-audit"))
        self.assertIn("duration_s", posted["lane-sweep"])
        self.assertIn("hub-audit: skipped", out)

    def test_a_failed_auditor_is_posted_failed_and_exits_1(self):
        runners = {"agent-audit": self.runner("agent-audit", result(False, missing=["duplicate"])),
                   "lane-sweep": self.runner("lane-sweep", result(True))}
        rc, out = self.run_(runners, keys=("agent-audit", "lane-sweep"))
        self.assertEqual(rc, 1)
        self.assertEqual([(k, p) for k, p, _ in self.w.selftests], [("agent-audit", False), ("lane-sweep", True)])
        self.assertEqual(self.w.selftests[0][2]["missing"], ["duplicate"])
        self.assertIn("agent-audit: failed", out)

    def test_a_runner_that_raises_fails_with_the_error(self):
        def boom():
            raise OSError("claude not found")
        rc, out = self.run_({"hub-audit": boom}, keys=("hub-audit",))
        self.assertEqual(rc, 1)
        self.assertIn("claude not found", " ".join(self.w.selftests[0][2]["errors"]))

    def test_no_post_writes_nothing_to_the_hub(self):
        rc, out = self.run_({k: self.runner(k, result(True)) for k in selftest.KEYS}, post=False)
        self.assertEqual(rc, 0)
        self.assertEqual((self.hub.calls, self.w.selftests), ([], []))
        self.assertIn("lane-sweep: passed", out)

    def test_files_hash_follows_the_own_files(self):
        self.assertEqual(selftest.files_hash("lane-sweep"), selftest.files_hash("lane-sweep"))
        self.assertNotEqual(selftest.files_hash("agent-audit"), selftest.files_hash("hub-audit"))
        tmp = tmpdir()
        self.addCleanup(tmp.cleanup)
        for rel in selftest.OWN_FILES["lane-sweep"]:
            os.makedirs(os.path.dirname(os.path.join(tmp.name, rel)), exist_ok=True)
            with open(os.path.join(tmp.name, rel), "w") as f:
                f.write("a")
        before = selftest.files_hash("lane-sweep", root=tmp.name)
        with open(os.path.join(tmp.name, "opsctl/sweep.py"), "w") as f:
            f.write("b")
        self.assertNotEqual(selftest.files_hash("lane-sweep", root=tmp.name), before)


class HelpTest(unittest.TestCase):
    def test_cli_help(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        p = subprocess.run([sys.executable, "-m", "opsctl", "audit", "selftest", "--help"], cwd=root,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("--if-changed", p.stdout)
        for doc in ("README.md", "CHANGELOG.md"):
            with open(os.path.join(root, doc)) as f:
                self.assertIn("opsctl audit selftest", f.read(), doc)


if __name__ == "__main__":
    unittest.main()
