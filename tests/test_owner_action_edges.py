"""`opsctl job owner-action branch-repair` when the ask cannot be made, and a terminal step split over lines."""
from unittest import mock

from opsctl import branch_repair
from opsctl.workspace import WorkspaceError
from tests.test_owner_action import Case


class Edges(Case):
    def test_a_target_that_is_no_sha_never_reaches_git(self):
        with mock.patch.object(branch_repair, "clone") as clone:
            for to in ("main", "--upload-pack=x", "abc"):
                rc, out = self.job("owner-action", "branch-repair", "--repo", "me/app", "--to=" + to, "--why", "x")
                self.assertEqual(rc, 2, to)
                self.assertIn("is not a commit sha", out)
        clone.assert_not_called()

    def test_a_clone_that_fails_is_told_and_nothing_is_asked(self):
        with mock.patch.object(branch_repair, "clone", side_effect=WorkspaceError("no room")):
            rc, out = self.repair()
        self.assertEqual(rc, 2)
        self.assertIn("no room", out)
        self.hub.ask_branch_repair.assert_not_called()

    def test_a_force_push_split_over_lines_is_refused_too(self):
        rc, out = self.job("flag", "set", "--kind", "helpmee", "--reason", "Run git push origin \\\n  --force", role="devops")
        self.assertEqual(rc, 2)
        self.assertIn("owner-action branch-repair", out)
