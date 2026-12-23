"""`opsctl job direction`: the owner picks an art direction from one image per option."""
import json
import os
import unittest
from unittest import mock

from opsctl import attachments
from tests import test_jobcli
from tests.test_agent_images import PNG, ImageSite
from tests.test_attachments import CID, SECRET

PREFIX = "ART DIRECTION (round 1): "
FAILED = 'HELPMEE (art direction images): %s. Answer "done" when it is fixed.'
NOTES = {"A": "calm paper", "B": "bold poster", "C": "dark terminal", "D": "soft pastel", "E": "raw grid", "F": "neon"}


class DirectionTest(test_jobcli.Case):
    def setUp(self):
        super().setUp()
        self.site = ImageSite()
        self.addCleanup(self.site.stop)
        for name, value in (("site", mock.Mock(return_value=(self.site.url, (CID, SECRET), None))), ("RETRY_WAIT", 0)):
            p = mock.patch.object(attachments, name, value)
            p.start()
            self.addCleanup(p.stop)

    def as_builder(self, agent="ui-tokens"):
        self.w.jobs[self.jid]["agent"] = agent
        self.building()

    def image(self, name, data=None):
        path = os.path.join(self.sd, name)
        with open(path, "wb") as f:
            f.write(PNG + name[:1].encode() if data is None else data)
        return path

    def option(self, letter, path=None, note=None):
        return ["--option", letter, path or self.image(letter + ".png"), NOTES[letter] if note is None else note]

    def options(self, letters="ABC"):
        return [a for letter in letters for a in self.option(letter)]

    def direction(self, *options, role="builder", n=1, text="Which look?"):
        return self.run_(role, "direction", "--round", str(n), "--text", text, *options)

    def asks(self):
        return [c for c in self.sent() if c[0] == "ask"]

    def questions(self):
        return [q for q in self.w.questions if q["job_id"] == self.jid]

    def refused(self, *options, says="", **kw):
        rc, out = self.direction(*options, **kw)
        self.assertEqual(rc, 2, out)
        self.assertIn(says, out)
        self.assertEqual((self.sent(), self.site.seen), (self.before, []))

    def ready(self, agent="ui-tokens"):
        self.as_builder(agent)
        self.before = self.sent()

    def uploads(self):
        """(captions of the stored images, ids confirmed per PUT)."""
        return ([self.site.form(i)["caption"][1].decode() for i, r in enumerate(self.site.seen) if r["method"] == "POST"],
                [json.loads(r["body"])["ids"] for r in self.site.seen if r["method"] == "PUT"])

    def asked_with_three_images(self, role):
        rc, out = self.direction(*self.options(), role=role)
        self.assertEqual(rc, 0, out)
        self.assertIn("end your turn", out)
        ids = ["%032x" % n for n in (1, 2, 3)]
        self.assertEqual([(q["audience"], q["text"]) for q in self.questions()],
                         [("owner", PREFIX + "Which look?\nA: calm paper\nB: bold poster\nC: dark terminal\n"
                           + "\n".join("[image:%s]" % i for i in ids))])
        self.assertEqual(self.uploads(), (["calm paper", "bold poster", "dark terminal"], [ids]))
        self.assertTrue(all("/api/ops/job-attachments?" in r["path"] and "job=" + self.jid in r["path"]
                            for r in self.site.seen))

    def test_a_stage_builder_asks_with_an_image_per_option(self):
        self.as_builder()
        self.asked_with_three_images("builder")

    def test_ui_forge_asks_the_same_way(self):
        self.as_builder("ui-forge")
        self.asked_with_three_images("builder")

    def test_a_qualifier_asks_with_an_image_per_option(self):
        self.qualifying()
        self.asked_with_three_images("qualifier")

    def test_an_open_round_is_not_asked_or_uploaded_twice(self):
        self.as_builder()
        self.assertEqual(self.direction(*self.options())[0], 0)
        n = len(self.site.seen)
        rc, out = self.direction(*self.options())
        self.assertEqual((rc, len(self.site.seen), len(self.questions())), (0, n, 1), out)

    def test_round_2_after_an_answered_round_1_has_new_images(self):
        self.as_builder()
        self.assertEqual(self.direction(*self.options("AB"))[0], 0)
        self.w.person_answer(self.questions()[0]["id"], "warmer")
        rc, out = self.direction(*self.options("AB"), n=2)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.questions()[1]["text"], "ART DIRECTION (round 2): Which look?\nA: calm paper\n"
                         "B: bold poster\n[image:%032x]\n[image:%032x]" % (3, 4))

    def test_a_failed_upload_gives_only_the_helpmee(self):
        self.as_builder()
        for _ in range(2):
            self.site.post[:] = [200, 429]
            rc, out = self.direction(*self.options())
            self.assertEqual(rc, 3, out)
        self.assertEqual([(q["audience"], q["text"]) for q in self.questions()],
                         [("owner", FAILED % "the daily image limit of this chat is reached")])
        self.assertEqual(self.uploads()[1], [])

    def test_a_website_that_is_not_set_up_gives_the_helpmee(self):
        self.as_builder()
        attachments.site.return_value = ("", None, "no planner_url")
        self.assertEqual(self.direction(*self.options())[0], 3)
        self.assertEqual([q["text"] for q in self.questions()], [FAILED % "no planner_url"])

    def test_an_unread_chat_message_of_a_plan_job_comes_first(self):
        self.w.jobs[self.jid]["drive"] = "plan"
        self.qualifying()
        self.w.post_chat(self.jid, "make it green")
        for argv in (self.options(), ["--failed", "x"]):
            rc, out = self.run_("qualifier", "direction", "--round", "1",
                                *(["--text", "Which look?"] if argv[0] == "--option" else []), *argv)
            self.assertEqual((rc, self.questions(), self.uploads()[1]), (1, [], []), out)
            self.assertIn("opsctl job chat", out)

    def test_images_that_stay_unconfirmed_are_reported(self):
        self.as_builder()
        self.site.put[:] = [500] * 3
        rc, out = self.direction(*self.options("AB"))
        self.assertEqual((rc, len(self.questions())), (1, 1), out)
        self.assertIn("not confirmed", out)

    def test_the_longest_question_keeps_its_markers_in_the_hubs_2000_character_flag(self):
        self.as_builder()
        rc, out = self.direction(*[a for x in "ABCDE" for a in self.option(x, note="n" * 200)], text="q" * 300)
        self.assertEqual(rc, 0, out)
        self.assertLessEqual(len(self.questions()[0]["text"]), 2000)

    def test_the_options_must_be_2_to_5_in_letter_order(self):
        self.ready()
        for letters, says in (("", "2 to 5"), ("A", "2 to 5"), ("ABCDEF", "2 to 5"), ("AC", "in order"),
                              ("BA", "in order"), ("AA", "in order")):
            with self.subTest(letters=letters):
                self.refused(*self.options(letters), says=says)

    def test_a_note_is_one_short_line(self):
        self.ready()
        for note in ("", "  ", "calm\npaper", "calm\u2028paper", "x" * 201):
            with self.subTest(note=note[:12]):
                self.refused(*self.option("A"), *self.option("B", note=note), says="option B: the note")

    def test_the_question_is_one_short_line(self):
        self.ready()
        for text in ("", "Which\nlook?", "x" * 301):
            with self.subTest(text=text[:12]):
                self.refused(*self.options("AB"), text=text, says="--text")

    def test_every_option_needs_its_own_good_image(self):
        self.ready()
        a = self.image("A.png")
        for path in (os.path.join(self.sd, "missing.png"), self.image("bad.png", b"not an image"), a,
                     self.image("copy.png", PNG + b"A")):
            with self.subTest(path=os.path.basename(path)):
                self.refused(*self.option("A", a), *self.option("B", path), says="option B: ")

    def test_the_round_must_be_positive(self):
        self.ready()
        self.refused(*self.options(), n=0)

    def test_figma_ids_never_reach_the_owner(self):
        self.ready("ui-forge")
        for bad in ("see https://www.figma.com/design/AbC123/x", "node-id=1-2"):
            with self.subTest(bad=bad):
                self.refused(*self.options(), text=bad)
                self.refused(*self.option("A"), *self.option("B", note=bad))
                rc, out = self.run_("builder", "direction", "--round", "1", "--failed", bad)
                self.assertEqual((rc, self.sent()), (2, self.before), out)

    def test_only_a_ui_builder_or_a_qualifier_may_ask(self):
        self.ready("ops-builder")
        self.refused(*self.options())
        self.refused(*self.options(), role="steven")

    def test_ask_refuses_a_direction_question_and_names_the_command(self):
        self.ready()
        for role in ("builder", "qualifier"):
            with self.subTest(role=role):
                rc, out = self.run_(role, "ask", "--text", PREFIX + "A or B?")
                self.assertEqual((rc, self.sent()), (2, self.before), out)
                self.assertIn("opsctl job direction", out)

    def test_failed_images_raise_one_helpmee(self):
        self.as_builder()
        for _ in range(2):
            rc, out = self.run_("builder", "direction", "--round", "1", "--failed", "Chromium did not start.")
            self.assertEqual(rc, 3, out)
        self.assertEqual([(q["audience"], q["text"]) for q in self.questions()],
                         [("owner", FAILED % "Chromium did not start")])

    def test_a_qualifiers_failed_images_raise_the_helpmee(self):
        self.qualifying()
        rc, out = self.run_("qualifier", "direction", "--round", "1", "--failed", "Chromium did not start")
        self.assertEqual(rc, 3, out)
        self.assertEqual([q["text"] for q in self.questions()], [FAILED % "Chromium did not start"])

    def test_failed_needs_a_reason_and_no_options(self):
        self.ready()
        for extra in (["--failed", " "], ["--failed", "x", *self.options("AB")]):
            rc, out = self.run_("builder", "direction", "--round", "1", *extra)
            self.assertEqual((rc, self.sent()), (2, self.before), out)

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
