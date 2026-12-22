"""`opsctl console attach` with names and captions outside plain ASCII."""
import io
import os
import unittest

from opsctl import console_cli
from tests.test_attach_cli import ONE, TURN, Base, ConsoleHub

BAD_NAME = os.fsdecode(b"shot\xff.png")


class UnicodeAttachTest(Base):
    def attach(self, *argv):
        hub, raw = ConsoleHub(), io.BytesIO()
        out = io.TextIOWrapper(raw, encoding="utf-8", write_through=True)
        env = {"PATH": "/bin", "OPS_CONSOLE_TOKEN": TURN, "OPS_CONSOLE_LANE": "hub", "OPSCTL_SETTINGS": self.conf,
               "OPS_PLANNER_URL": self.site.url}
        rc = console_cli.main(["attach", *argv], env=env, out=out, hub=hub, stdin=io.StringIO())
        return rc, raw.getvalue().decode(), [s[2]["messages"][0]["body"]["text"] for s in hub.sent]

    def test_a_name_that_is_not_utf8_is_refused_in_one_line(self):
        rc, out, sent = self.attach(self.file(BAD_NAME, b"<svg/>"))
        self.assertEqual((rc, sent), (1, []))
        self.assertEqual(out, "images not attached: shot.png: not a PNG, JPEG or WebP image. "
                              "Your text reply is not affected.\n")

    def test_an_image_whose_name_is_not_utf8_is_attached(self):
        rc, out, sent = self.attach(self.file(BAD_NAME))
        self.assertEqual((rc, sent), (0, ["Image: shot.png\n" + ONE]), out)

    def test_the_caption_limit_counts_an_emoji_as_two_like_the_website(self):
        self.assertEqual(self.attach(self.a, "--caption", "\U0001f600" * 150)[0], 0)
        self.site.seen.clear()
        rc, out, sent = self.attach(self.a, "--caption", "\U0001f600" * 151)
        self.assertEqual((rc, sent, self.site.seen), (1, [], []))
        self.assertIn("300", out)


if __name__ == "__main__":
    unittest.main()
