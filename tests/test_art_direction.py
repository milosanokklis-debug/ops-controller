"""`opsctl job direction`: the ui-forge Builder asks the owner to pick an art direction (step 3)."""
import unittest

from tests import test_jobcli

PREFIX = "ART DIRECTION (round 1): "


class DirectionTest(test_jobcli.Case):
    def forge(self, agent="ui-forge"):
        self.w.jobs[self.jid]["agent"] = agent
        self.building()

    def asks(self):
        return [c for c in self.sent() if c[0] == "ask"]

    def test_AC_3_1_builder_asks_the_owner(self):
        self.forge()
        rc, out = self.run_("builder", "direction", "--round", "1", "--text", "A ... B ... C ...")
        self.assertEqual(rc, 0, out)
        qs = [q for q in self.w.questions if q["job_id"] == self.jid]
        self.assertEqual(len(qs), 1)
        self.assertEqual(qs[0]["audience"], "owner")
        self.assertEqual(qs[0]["text"], PREFIX + "A ... B ... C ...")
        self.assertIn("end your turn", out)

    def test_AC_3_2_refused_unless_ui_forge(self):
        self.forge("ops-builder")
        n = len(self.asks())
        rc, out = self.run_("builder", "direction", "--round", "1", "--text", "A")
        self.assertEqual(rc, 2, out)
        self.assertEqual(len(self.asks()), n)

    def test_AC_3_2_round_must_be_positive(self):
        self.forge()
        rc, out = self.run_("builder", "direction", "--round", "0", "--text", "A")
        self.assertEqual(rc, 2, out)
        self.assertEqual(self.asks(), [])

    def test_AC_3_4_figma_ids_never_reach_the_owner(self):
        self.forge()
        for text in ("A https://www.figma.com/design/AbC123/x | B | C", "A node-id=1-2 | B | C"):
            rc, out = self.run_("builder", "direction", "--round", "1", "--text", text)
            self.assertEqual(rc, 2, out)
        self.assertEqual(self.asks(), [])

    def test_AC_3_5_no_duplicate_while_the_round_is_open(self):
        self.forge()
        self.assertEqual(self.run_("builder", "direction", "--round", "1", "--text", "A")[0], 0)
        rc, out = self.run_("builder", "direction", "--round", "1", "--text", "A")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.asks()), 1)

    def test_AC_3_3_steven_may_not_ask_or_answer_it(self):
        self.forge()
        rc, out = self.run_("steven", "direction", "--round", "1", "--text", "A")
        self.assertEqual(rc, 2, out)
        self.assertEqual(self.run_("builder", "direction", "--round", "1", "--text", "A")[0], 0)
        q = self.w.questions[-1]
        rc, out = self.run_("steven", "answer", "--question", q["id"], "--text", "A")
        self.assertEqual(rc, 2, out)
        self.assertIsNone(q["answer"])

    def steven_is_refused(self, text):
        self.qualifying()
        self.hub.ask(self.jid, text)
        q = self.w.questions[-1]
        rc, out = self.run_("steven", "answer", "--question", q["id"], "--text", "A")
        self.assertEqual(rc, 2, out)
        self.assertIn("leave it open for the owner", out)
        self.assertIsNone(q["answer"])

    def test_steven_may_not_answer_a_qualifiers_direction_question(self):
        self.steven_is_refused(PREFIX + "Which look?")

    def test_steven_may_not_answer_a_qualifiers_failed_direction(self):
        self.steven_is_refused("HELPMEE (art direction images): Chromium did not start.")


if __name__ == "__main__":
    unittest.main()
