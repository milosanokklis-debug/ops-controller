"""`opsctl job direction`: the owner picks an art direction from one image per option."""
import os
import struct
import unittest
import zlib

from tests import test_jobcli

PREFIX = "ART DIRECTION (round 1): "
FAILED = 'HELPMEE (art direction images): %s. Answer "done" when it is fixed.'
NOTES = {"A": "calm paper", "B": "bold poster", "C": "dark terminal", "D": "soft pastel", "E": "raw grid", "F": "neon"}


def png(shade):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\0" + bytes([shade] * 3))) + chunk(b"IEND", b""))


class DirectionTest(test_jobcli.Case):
    def as_builder(self, agent="ui-tokens"):
        self.w.jobs[self.jid]["agent"] = agent
        self.building()

    def image(self, name, data=None):
        path = os.path.join(self.sd, name)
        with open(path, "wb") as f:
            f.write(png(ord(name[0])) if data is None else data)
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
        self.assertEqual(self.sent(), self.before)

    def ready(self, agent="ui-tokens"):
        self.as_builder(agent)
        self.before = self.sent()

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
                     self.image("copy.png", png(ord("A")))):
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
