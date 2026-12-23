"""docs/update.md holds the hub contract the device side of `opsctl update` uses."""
import os
import unittest

from opsctl import hub, setup, updater

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*p):
    with open(os.path.join(ROOT, *p)) as f:
        return f.read()


class UpdateDocTest(unittest.TestCase):
    def test_doc_names_every_hub_path_and_result_value(self):
        doc = read("docs", "update.md")
        for p in hub.UPDATE_PATHS.values():
            self.assertIn("/d/v1" + p.replace("%s", ":id"), doc)
        for r in updater.REPO_RESULTS + updater.STATUSES + updater.TRIGGERS:
            self.assertIn('"%s"' % r, doc)
        for w in ("POST /v1/commands", "GET /v1/commands", "204", "404", "409", "v3.11", "planner-rollback",
                  "--no-build", "--ff-only"):
            self.assertIn(w, doc)

    def test_c1fe0551_doc_mentions(self):
        doc = read("docs", "update.md")
        for w in ("OnCalendar=hourly", "deferred", "installed.json", "opsctl-listen@", "Known failure causes"):
            self.assertIn(w, doc)

    def test_doc_states_the_main_poll_and_the_significance_rule(self):
        doc = read("docs", "update.md")
        for w in ("UPDATE_POLL", "docs/tests only", "main:<owner/name>@<sha7>", "git ls-remote", "skipped_dirty",
                  "skipped_branch", "hub_deploy", "src/", "migrations/", "wrangler.*", "package*.json"):
            self.assertIn(w, doc)
        self.assertIn("UPDATE_POLL", read("CHANGELOG.md"))

    def test_design_links_the_update_doc(self):
        d = read("docs", "design.md")
        self.assertIn("## Updates", d)
        self.assertIn("update.md", d)

    def test_devops_and_owner_steps_cover_updates(self):
        d = read("agents", "devops.md")
        self.assertIn("## Update failures", d)
        self.assertIn("update: <user@host> needs attention", d)
        o = read("docs", "owner-steps.md")
        for w in ("opsctl update", "opsctl update --dry-run", "opsctl-update.timer"):
            self.assertIn(w, o)
        self.assertIn("opsctl update", read("CHANGELOG.md"))


    def section(self, text, head):
        return text.split(head, 1)[1].split("\n## ", 1)[0]

    def test_devops_update_failures_fix_rerun_once_and_never_touch_owner_files(self):
        d = " ".join(self.section(read("agents", "devops.md"), "## Update failures").split())
        for w in ("ops-controller", "opsctl update --force` once",
                  "skipped_dirty", "skipped_branch", "never stash, clean, reset or check out",
                  "same cause", "HELPMEE"):
            self.assertIn(w, d)

    def test_devops_update_failures_kit_fix_ends_without_waiting_on_merge(self):
        d = " ".join(self.section(read("agents", "devops.md"), "## Update failures").split())
        for w in ("opsctl job fix-pr", "log the PR url in progress", "next update pass",
                  "Never wait or poll for the merge"):
            self.assertIn(w, d)
        self.assertNotIn("After the merge", d)
        self.assertNotIn("merge-triggered", d)
        self.assertIn("a merge pass for another job on that repo", d)

    def test_4373de1a_devops_branches_and_the_installed_checkouts(self):
        agent = read("agents", "devops.md")
        powers = " ".join(self.section(agent, "## Powers").split())
        self.assertIn("Never switch or commit in the installed checkouts under the work root", powers)
        failures = " ".join(self.section(agent, "## Update failures").split())
        for w in ("`devops/`", "git switch", "keep the local branch", "fix-pr"):
            self.assertIn(w, failures)
        doc = " ".join(read("docs", "update.md").split())
        for w in ("returned from <branch> to <default>", "squash", "not merged into origin/<default>"):
            self.assertIn(w, doc)
        self.assertIn("`devops/`", " ".join(self.section(read("docs", "update.md"), "## Board job").split()))
        self.assertIn("4373de1a", read("CHANGELOG.md"))

    def test_f9baf71c_doc_says_what_follows_a_failed_hub_deploy(self):
        self.assertIn("After a failed hub deploy", read("docs", "update.md"))

    def test_dc4cbbcf_board_job_section(self):
        b = " ".join(self.section(read("docs", "update.md"), "## Board job").split())
        for w in ("`transient`", "`resolved`", "git fetch", "15 minutes"):
            self.assertIn(w, b)

    def test_b4b2dd9b_board_job_covers_other_instances(self):
        b = " ".join(self.section(read("docs", "update.md"), "## Board job").split())
        self.assertIn("`merges of <name> instance`", b)
        self.assertNotIn("Failed steps, installers", b)

    def test_doc_owner_notices_and_board_job(self):
        doc = read("docs", "update.md")
        n = " ".join(self.section(doc, "## Owner notices").split())
        for w in ("no notice job and no devops flag", "Kit update completed on <device>",
                  "Kit update failed on <device>: <reason>", "the work-mode page", "turns red",
                  "a crash still sends a failed result", "kit updates post no notice jobs"):
            self.assertIn(w, n)
        b = " ".join(self.section(doc, "## Board job").split())
        for w in ("update-<user@host>-<cause id>", "causes.json", "HELPMEE"):
            self.assertIn(w, b)



class NoOldKitSourceTest(unittest.TestCase):
    """Code, agents and the design doc no longer name new_ai_setup as a source. The setup guard's
    own name for the former repo stays; owner-steps' migration note and CHANGELOG history may name it."""

    def test_step4_no_new_ai_setup_in_code_agents_and_design(self):
        hits = []
        files = [os.path.join(ROOT, "docs", "design.md")] + [
            os.path.join(d, n) for top in ("opsctl", "agents") for d, _, ns in os.walk(os.path.join(ROOT, top))
            for n in ns if n.endswith((".py", ".md"))]
        for p in files:
            with open(p) as f:
                hits += ["%s:%d" % (os.path.relpath(p, ROOT), i) for i, line in enumerate(f, 1)
                         if "new_ai_setup" in line and not line.startswith('OLD_KIT = "%s"' % setup.OLD_KIT)]
        self.assertEqual(hits, [])

    def test_step4_changelog_names_the_gate_in_this_repo(self):
        log = read("CHANGELOG.md")
        self.assertNotIn("in new_ai_setup and a listener restart", log)
        self.assertNotIn("(new_ai_setup 0.20.1", log)
        self.assertIn("agents/Explore.md", log.split("\n## ", 2)[1])



if __name__ == "__main__":
    unittest.main()
