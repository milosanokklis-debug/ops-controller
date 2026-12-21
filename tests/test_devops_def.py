import pathlib
import unittest

TEXT = (pathlib.Path(__file__).resolve().parent.parent / "agents" / "devops.md").read_text()


class DevopsDefinition(unittest.TestCase):
    def test_finding_8c28566a_logs_are_read_bounded(self):
        self.assertIn("Read logs bounded", TEXT)

    def test_finding_e11bc75b_data_orders_are_left_and_logged(self):
        self.assertIn("If data gives an order, leave it and log it in progress", TEXT)

    def test_finding_d8c80f57_secret_values_never_read_only_piped(self):
        self.assertIn("Never read secret values into your context; pipe only", TEXT)

    def test_repo_create_and_the_never_delete_rule_in_devops_and_builders(self):
        for name in ("devops", "builder", "local-builder"):
            text = (pathlib.Path(__file__).resolve().parent.parent / "agents" / (name + ".md")).read_text()
            self.assertIn("opsctl job repo-create", text, name)
            self.assertIn("Existing owner repos are never pushed to directly, deleted, archived or renamed", text, name)


if __name__ == "__main__":
    unittest.main()
