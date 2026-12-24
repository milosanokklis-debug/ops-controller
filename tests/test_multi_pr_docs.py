"""docs/design.md and README.md tell how a job with several PRs ends, with the limits the code uses."""
import os
import re
import unittest

from opsctl.listen import common

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


class MultiPrDocsTest(unittest.TestCase):
    def test_design_names_pr_drop_the_resumes_the_look_back_and_the_pass(self):
        m = re.search(r"^## A job with several PRs\n(.*?)(?=^## )", read("docs/design.md"), re.S | re.M)
        self.assertIsNotNone(m, "docs/design.md has no section 'A job with several PRs'")
        text = " ".join(m.group(1).split())
        for want in ("opsctl job pr-drop", "%d times" % common.PARTIAL_RESUMES, "%d days" % common.REOPEN_DAYS,
                     "every %d minutes" % (common.NET_EVERY // 60), "`prs_open`", "Devops", "HELPMEE"):
            self.assertIn(want, text)

    def test_design_says_a_held_job_ends_at_the_owner(self):
        m = re.search(r"^- The Builder is gone and a PR is not merged:(.*?)(?=^- )", read("docs/design.md"), re.S | re.M)
        self.assertIsNotNone(m, "docs/design.md has no 'The Builder is gone' bullet")
        text = " ".join(m.group(1).split())
        for want in ("`stalled` flags", "%d minutes" % (common.CI_SETTLE // 60), "HELPMEE that names the PRs"):
            self.assertIn(want, text)

    def test_65fda917_the_docs_say_how_a_job_with_every_pr_dropped_ends(self):
        m = re.search(r"^- Every PR is dropped:(.*?)(?=^- )", read("docs/design.md"), re.S | re.M)
        self.assertIsNotNone(m, "docs/design.md has no 'Every PR is dropped' bullet")
        text = " ".join(m.group(1).split())
        for want in ("`opsctl job done`", "the listener", "reasons in its note", "HELPMEE"):
            self.assertIn(want, text)
        self.assertIn("every PR is merged or dropped", read("docs/hub/opsctl.md"))

    def test_readme_names_pr_drop(self):
        self.assertIn("job pr-drop", read("README.md"))


if __name__ == "__main__":
    unittest.main()
