"""docs/update.md holds the hub contract the device side of `opsctl update` uses."""
import os
import unittest

from opsctl import hub, updater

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


if __name__ == "__main__":
    unittest.main()
