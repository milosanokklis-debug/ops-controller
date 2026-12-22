"""Minimal instructions F4: the shared Builder section is short, starts with the operating loop and keeps every call."""
import os
import re
import shlex
import unittest

from opsctl import jobcli
from tests.test_agent_shared_sections import AGENTS, CANON, ROOT, block, read
from tests.test_hub_guide import unknown

PLAN = os.path.join(ROOT, "docs", "plans", "minimal-instructions.md")
CALLS = ("progress", "ask", "review", "done", "flag set", "followup", "mode critical", "owner-step", "attach",
         "proof run", "proof add", "proof check", "qa-request", "touched")


def flat(text):
    return " ".join(text.split())


class HubBuilderTest(unittest.TestCase):
    def setUp(self):
        self.text = read(CANON)
        self.adapter = flat(block(self.text, "hub-adapter"))

    def assert_all_in(self, needs, text):
        self.assertEqual([n for n in needs if n not in text], [])

    def test_it_has_at_most_500_words(self):
        self.assertLessEqual(len(self.text.split()), 500)

    def test_it_starts_with_the_operating_loop_of_the_plan(self):
        loop = read(PLAN).split("## Builder operating loop", 1)[1].split("```\n")[1]
        self.assertTrue(block(self.text, "hub-adapter").startswith(loop))

    def test_every_call_is_named_and_exists(self):
        self.assertEqual(unknown(self.text), [])
        self.assert_all_in(["opsctl job " + c for c in CALLS], flat(self.text))

    def test_required_flags_are_all_given(self):
        for call in ("followup", "owner-step", "qa-request", "mode"):
            cmd = re.search(r"`opsctl job (%s [^`]*)`" % call, flat(self.text)).group(1)
            with self.subTest(call):
                jobcli.parser().parse_args(shlex.split(cmd.replace("<kind>", "bug", 1)))

    def test_the_two_exceptions_to_the_loop(self):
        self.assert_all_in(("git commit --allow-empty", "gh pr ready", "never merge or turn on auto-merge"), self.adapter)

    def test_the_critical_gate_keeps_what_no_code_enforces(self):
        self.assert_all_in(("git worktree add --detach /tmp/verify-$OPSCTL_JOB_ID-<repo>",
                            "git worktree remove --force", "run_in_background: false", "Required context",
                            'opsctl job progress --text "review context read: <paths>"'),
                           flat(block(self.text, "critical-gate")))

    def test_ebb974d3_followup(self):
        self.assert_all_in(("opsctl job followup --kind", "--fingerprint", "--at <path:line>", "--title", "--problem", "--fix", "--proof-file",
                            "reviewers'", "`--kind security`, nothing in a PR, commit or comment",
                            "gh api -X PATCH repos/<owner/name>/pulls/<n> -F body=@<file>"), self.adapter)
        self.assertNotIn("gh pr edit", self.text)

    def test_cf35d363_owner_step(self):
        self.assert_all_in(("opsctl job owner-step --title", "no secrets",
                            "never only in a PR, a doc or a progress note"), self.adapter)

    def test_9531b3d0_attach(self):
        self.assertRegex(self.adapter, r"screenshot the owner should see: `opsctl job attach <image>")

    def test_2cc83fc1_merge_wait(self):
        self.assert_all_in(("timeout 1800 gh pr checks <url> --watch", "never `--admin`",
                            "no CI", "owner question"), self.adapter)

    def test_2d545751_proofs(self):
        self.assert_all_in(("opsctl job proof run --step <i>|done:<j> --kind test-red|test-green -- <cmd>",
                            "opsctl job proof add --exit-code 0", "--step done:<j> --kind ci", "--kind screenshot",
                            "--step simplicity --kind simplicity", "opsctl job proof check"), self.adapter)

    def test_3e6b0eb3_proof_file(self):
        for call in ("review --review", "followup"):
            self.assertRegex(flat(self.text), r"opsctl job %s [^`]*--proof-file" % call)


class OwnTextTest(unittest.TestCase):
    """The agents' text around the shared blocks agrees with the loop: draft PR first, full checks once at the end."""

    def own(self, name):
        return flat(re.sub(r"<!-- shared:(\S+):start -->.*?<!-- shared:\1:end -->", "",
                           read(os.path.join(ROOT, "agents", name)), flags=re.S))

    def test_no_agent_opens_its_pr_after_the_steps(self):
        for name in AGENTS:
            with self.subTest(name):
                self.assertNotRegex(self.own(name), r"PR: `gh pr create`|(before|[Aa]fter) `gh pr create`")

    def test_the_step_and_pr_bullets_follow_the_loop(self):
        for name in ("builder.md", "agent-maker.md", "agent-researcher.md", "ui-builder.md"):
            text = self.own(name)
            with self.subTest(name):
                self.assertNotRegex(text, r"run the repo's checks")
                self.assertLess(text.index("draft PR"), text.index("Plan the handoff's steps"))
                pr = text.split("- PR, after the last step:", 1)[1].split("Hand-back from Devops", 1)[0]
                for want in ("## Improved", "Closes #<issue>", "opsctl job review --pr <url>"):
                    self.assertIn(want, pr)
                self.assertIn("gh issue create", text)
        self.assertRegex(self.own("ui-builder.md"), r'"before" shots first.*"after" shots')


if __name__ == "__main__":
    unittest.main()
