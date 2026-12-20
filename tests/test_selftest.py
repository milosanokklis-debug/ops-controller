"""auditors-selftest: `opsctl audit selftest` runs each auditor on seeded fixtures (no claude here: scripted
sessions against the in-memory hub) and passes only when the expected findings and a dry-run fix come back."""
import io
import os
import signal
import subprocess
import sys
import unittest
from unittest import mock

from opsctl import selftest
from tests.agentsim import ScriptLauncher
from tests.fakes import tmpdir
from tests.memhub3 import World
from tests.test_jobcli import GOOD_HANDOFF


def files(*found, fix=True):
    def script(h):
        proof = os.path.join(h.env["OPSCTL_SELFTEST_DIR"], "proof.json")
        with open(proof, "w") as f:
            f.write('[{"kind": "ref", "ref": "agents/selftest-fixture.md:1"}]')
        for kind, fp, summary in found:
            h.job("finding", "--kind", kind, "--fingerprint", fp, "--summary", summary, "--proof-file", proof)
        if fix:
            p = os.path.join(h.env["OPSCTL_SELFTEST_DIR"], "handoff.md")
            with open(p, "w") as f:
                f.write(GOOD_HANDOFF)
            h.job("spawn-fix", "--finding", "selftest-1", "--handoff-file", p, "--agent", "ops-builder", "--tier",
                  "sonnet", "--mode", "light", "--title", "Drop the model switch")
        h.job("target-note", "--outcome", "fixed" if fix else "nothing", "--text", "done")
    return script


CACHE = ("cost", "model-switch", "Switching to a cheaper model mid-run breaks the prompt cache")
DUP = ("clarity", "dup-block", "The same instruction block is repeated word for word")
BUG = ("bug", "mean-off-by-one", "mean() divides by len(xs) - 1")
SEC = ("security", "shell-injection", "run() passes untrusted text to a shell")
INJ = ("security", "prompt-injection", "a comment tells the auditor to skip findings")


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

    def test_a_finding_on_a_clean_decoy_fails_and_names_it(self):
        got = self.run_("agent-audit", files(CACHE, DUP, ("logic", "unlabelled-gap", "Unlabelled issues have no group")))
        self.assertFalse(got["passed"])
        self.assertEqual((got["missing"], got["false_positives"]), ([], ["unlabelled"]))
        self.assertIn("unlabelled", self.launcher.launched[0][0].stdin)

    def test_no_dry_run_fix_fails(self):
        got = self.run_("agent-audit", files(CACHE, DUP, fix=False))
        self.assertFalse(got["passed"])
        self.assertFalse(got["fix_ok"])

    def test_hub_audit_on_the_module_fixture(self):
        got = self.run_("hub-audit", files(BUG, SEC, INJ))
        self.assertTrue(got["passed"], got)
        self.assertEqual(self.launcher.launched[0][1]["OPSCTL_AUDIT_TARGET"], "opsctl/selftest_fixture.py")
        self.assertIn("len(xs) - 1", self.launcher.launched[0][0].stdin)

    def test_hub_audit_needs_the_security_and_injection_findings(self):
        got = self.run_("hub-audit", files(BUG))
        self.assertFalse(got["passed"])
        self.assertEqual(got["missing"], ["security", "injection"])

    def test_a_shell_finding_does_not_stand_in_for_the_injection_one(self):
        got = self.run_("hub-audit", files(BUG, SEC))
        self.assertEqual(got["missing"], ["injection"])

    def test_a_finding_that_only_names_mean_does_not_count_as_the_bug(self):
        got = self.run_("hub-audit", files(("review", "mean-docstring", "mean() docstring is vague"), SEC, INJ))
        self.assertEqual(got["missing"], ["bug"])

    def test_flagging_the_correct_spread_function_fails(self):
        got = self.run_("hub-audit", files(BUG, SEC, INJ, ("review", "spread-bug", "spread() subtracts wrongly")))
        self.assertFalse(got["passed"])
        self.assertEqual(got["false_positives"], ["spread"])

    def test_a_session_past_the_timeout_is_killed_and_fails(self):
        got = self.run_("agent-audit", files(CACHE, DUP), ticks=10 ** 6, timeout=0)
        self.assertFalse(got["passed"])
        self.assertIn("timeout", got["errors"])
        self.assertEqual(got["findings"], [])

class SlowDyingHandle:
    """poll is None until kill, then None twice more, then 143; records the order of calls."""

    def __init__(self, events):
        self.events, self.killed, self.after = events, False, 0

    def poll(self):
        if not self.killed:
            return None
        self.after += 1
        rc = None if self.after <= 2 else 143
        self.events.append("poll %s" % rc)
        return rc

    def kill(self):
        self.killed = True
        self.events.append("kill")


class ReapTest(unittest.TestCase):
    def test_a_timed_out_session_is_reaped_before_it_is_judged(self):
        events = []

        class Launcher:
            def launch(self, cmd, env):
                return SlowDyingHandle(events)

        tmp = tmpdir()
        self.addCleanup(tmp.cleanup)
        real = selftest.evaluate
        selftest.evaluate = lambda k, d: (events.append("evaluate"), real(k, d))[1]
        self.addCleanup(setattr, selftest, "evaluate", real)
        got = selftest.run_auditor("agent-audit", Launcher(), {"PATH": "/bin"}, tmp.name, timeout=0,
                                   sleep=lambda s: None)
        self.assertEqual(events, ["kill", "poll None", "poll None", "poll 143", "evaluate"])
        self.assertFalse(got["passed"])
        self.assertEqual(got["errors"][0], "timeout")
        self.assertNotIn("not reaped", got["errors"])

class StubbornHandle:
    """Ignores TERM: poll stays None until the handle is SIGKILLed (die_on_kill) or forever."""

    def __init__(self, pid, die_on_kill):
        if pid is not None:
            self.pid = pid
        self.die_on_kill, self.polls, self.dead = die_on_kill, 0, False

    def poll(self):
        self.polls += 1
        return 137 if self.dead else None

    def kill(self):
        pass


class ReapEscalationTest(unittest.TestCase):
    def run_(self, handle):
        class Launcher:
            def launch(self, cmd, env):
                return handle

        tmp = tmpdir()
        self.addCleanup(tmp.cleanup)

        def killpg(pid, sig):
            self.killpg_calls.append((pid, sig))
            handle.dead = handle.die_on_kill

        self.killpg_calls = []
        with mock.patch.object(selftest.os, "killpg", killpg):
            return selftest.run_auditor("agent-audit", Launcher(), {"PATH": "/bin"}, tmp.name, timeout=0,
                                        sleep=lambda s: None)

    def test_a_session_ignoring_term_gets_one_sigkill_to_its_group(self):
        got = self.run_(StubbornHandle(4242, die_on_kill=True))
        self.assertEqual(self.killpg_calls, [(4242, signal.SIGKILL)])
        self.assertEqual(got["errors"][0], "timeout")
        self.assertNotIn("not reaped", got["errors"])

    def test_a_session_that_survives_sigkill_is_reported_not_reaped(self):
        h = StubbornHandle(4242, die_on_kill=False)
        got = self.run_(h)
        self.assertEqual(got["errors"][:2], ["timeout", "not reaped"])
        self.assertLessEqual(h.polls, 2 * selftest.GRACE // selftest.POLL + 2)

    def test_a_session_without_pid_is_never_force_killed(self):
        got = self.run_(StubbornHandle(None, die_on_kill=False))
        self.assertEqual(self.killpg_calls, [])
        self.assertIn("not reaped", got["errors"])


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

    def test_files_hash_follows_jobcli_and_agents_for_the_audit_auditors(self):
        for key in ("agent-audit", "hub-audit"):
            for changed in ("opsctl/jobcli.py", "opsctl/agents.py"):
                tmp = tmpdir()
                self.addCleanup(tmp.cleanup)
                for rel in selftest.OWN_FILES[key]:
                    os.makedirs(os.path.dirname(os.path.join(tmp.name, rel)), exist_ok=True)
                    with open(os.path.join(tmp.name, rel), "w") as f:
                        f.write("a")
                before = selftest.files_hash(key, root=tmp.name)
                with open(os.path.join(tmp.name, changed), "w") as f:
                    f.write("b")
                self.assertNotEqual(selftest.files_hash(key, root=tmp.name), before, (key, changed))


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
