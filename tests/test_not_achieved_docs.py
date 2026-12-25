"""Job 90eed52a: the agents and the guide name how a local job ends as not achieved and how a job is parked."""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return " ".join(f.read().split())


class DocsTest(unittest.TestCase):
    def assert_names(self, path, *words):
        text = read(*path.split("/"))
        for w in words:
            self.assertIn(w, text, path)

    def test_the_local_builder_knows_both_commands_and_never_makes_up_a_proof(self):
        self.assert_names("agents/local-builder.md", "opsctl job finish --not-achieved --reason",
                          "opsctl job park --until-job", "Never a made-up proof")

    def test_devops_parks_before_it_clears_the_flag(self):
        text = read("agents", "devops.md")
        self.assertIn("opsctl job park --until-job", text)
        self.assertIn("clear the flag", text[text.index("opsctl job park --until-job"):][:120])

    def test_bigbosssteven_knows_the_question_and_the_answer_word(self):
        self.assert_names("agents/bigbosssteven.md", "`NOT ACHIEVED:`", "`APPROVED: <why>`", "cannot run now")

    def test_the_guide_and_the_command_page_name_both_commands(self):
        self.assert_names("docs/hub/guide.md", "opsctl job finish --not-achieved", "opsctl job park --until-job")
        self.assert_names("docs/hub/opsctl.md", "--not-achieved", "--until-job")


if __name__ == "__main__":
    unittest.main()
