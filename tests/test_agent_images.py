"""An agent's image on its way to the website: what opsctl refuses before any request, and what it sends."""
import json
import os
import tempfile
import threading
import unittest
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from opsctl import attachments
from tests.test_attachments import CID, SECRET

PNG = b"\x89PNG\r\n\x1a\n" + b"pixels"
JPEG = b"\xff\xd8\xff\xe0" + b"pixels"
WEBP = b"RIFF\x10\x00\x00\x00WEBPVP8 pixels"


class ImageSite:
    """A fake website for agent images. post/put: the statuses of the next answers, then 200; seen: every request."""

    def __init__(self):
        self.seen, self.post, self.put, self.ids, self.answer = [], [], [], 0, None
        site = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _any(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                site.seen.append({"method": self.command, "path": self.path, "type": self.headers.get("Content-Type"),
                                  "auth": (self.headers.get("CF-Access-Client-Id"),
                                           self.headers.get("CF-Access-Client-Secret")), "body": body})
                queue = site.post if self.command == "POST" else site.put
                status = queue.pop(0) if queue else 200
                self.send_response(status)
                if 300 <= status < 400:
                    self.send_header("Location", site.url + "/login")
                if self.command == "POST" and status == 200:
                    site.ids += 1
                    out = {"id": "%032x" % site.ids}
                else:
                    out = {"ok": True} if status == 200 else {"error": "echo " + SECRET}
                data = json.dumps(out).encode() if site.answer is None else site.answer
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PUT = _any

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.srv.server_port
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()

    def form(self, i):
        """The multipart fields of request i: {name: (file name or None, bytes)}."""
        r = self.seen[i]
        msg = BytesParser(policy=HTTP).parsebytes(b"Content-Type: " + r["type"].encode() + b"\r\n\r\n" + r["body"])
        return {p.get_param("name", header="content-disposition"): (p.get_filename(), p.get_payload(decode=True))
                for p in msg.iter_parts()}


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.realpath(tmp.name)
        self.site = ImageSite()
        self.addCleanup(self.site.stop)

    def file(self, name, data=PNG):
        p = os.path.join(self.dir, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return p


class ReadImagesTest(Case):
    def refused(self, *paths):
        with self.assertRaises(attachments.AttachError) as e:
            attachments.read_images(paths)
        self.assertNotIn("\n", str(e.exception))
        return str(e.exception)

    def test_reads_png_jpeg_and_webp(self):
        paths = [self.file("a.png"), self.file("b.jpg", JPEG), self.file("c.webp", WEBP)]
        self.assertEqual(attachments.read_images(paths), [("a.png", PNG), ("b.jpg", JPEG), ("c.webp", WEBP)])

    def test_refuses_a_non_image_by_its_content(self):
        for data in (b"", b"<svg/>", b"GIF89a....", b"RIFF\x10\x00\x00\x00WAVEfmt "):
            with self.subTest(data):
                self.assertIn("not a PNG, JPEG or WebP", self.refused(self.file("a.png", data)))

    def test_size_and_count_limits(self):
        exact = PNG + b"0" * (5 * 1024 * 1024 - len(PNG))
        self.assertEqual(len(attachments.read_images([self.file("max.png", exact)])[0][1]), 5 * 1024 * 1024)
        self.assertIn("5 MB", self.refused(self.file("big.png", exact + b"0")))
        ok = self.file("a.png")
        self.assertEqual(len(attachments.read_images([ok] * 10)), 10)
        self.assertIn("10", self.refused(*[ok] * 11))

    def test_refuses_what_is_not_a_regular_file(self):
        fifo = os.path.join(self.dir, "pipe.png")
        os.mkfifo(fifo)
        for p in (self.dir, "/dev/zero", fifo):
            with self.subTest(p):
                self.assertIn("not a regular file", self.refused(p))
        self.refused(os.path.join(self.dir, "missing.png"))

    def test_refuses_secret_locations(self):
        for name in (".config/ops/a.png", ".ssh/a.png", ".gnupg/a.png", ".aws/a.png", ".local/share/keyrings/a.png",
                     ".env", ".env.local", ".env.d/a.png", "server.pem", "tls.KEY", "id_rsa", "id_ed25519.png",
                     "my-secrets.png", ".claude/settings.png", ".SSH/a.png",
                     ".local/share/opsctl-browser/devops/Default/a.png"):
            with self.subTest(name):
                self.assertIn("secret location", self.refused(self.file(name)))

    def test_refuses_a_link_that_leads_to_a_secret_location(self):
        secret = self.file(".ssh/a.png")
        link, folder = os.path.join(self.dir, "shot.png"), os.path.join(self.dir, "shots")
        os.symlink(secret, link)
        os.symlink(os.path.dirname(secret), folder)
        self.assertIn("secret location", self.refused(link))
        self.assertIn("secret location", self.refused(os.path.join(folder, "a.png")))
        self.assertIn("secret location", self.refused(os.path.join(self.dir, "shots", "..", ".ssh", "a.png")))

    def test_a_secret_folder_that_is_itself_a_link_is_still_secret(self):
        self.file("vault/a.png")
        os.symlink(os.path.join(self.dir, "vault"), os.path.join(self.dir, ".ssh"))
        self.assertIn("secret location", self.refused(os.path.join(self.dir, ".ssh", "a.png")))

    def test_a_link_to_an_ordinary_image_is_fine(self):
        link = os.path.join(self.dir, "latest.png")
        os.symlink(self.file("a.png"), link)
        self.assertEqual(attachments.read_images([link]), [("latest.png", PNG)])

    def test_a_swap_after_the_check_does_nothing(self):
        path, secret, readlink = self.file("a.png"), self.file(".ssh/b.png", PNG + b"private"), os.readlink

        def swap(*a, **k):
            real = readlink(*a, **k)
            os.unlink(path)
            os.symlink(secret, path)
            return real

        with mock.patch("os.readlink", swap):
            self.assertEqual(attachments.read_images([path]), [("a.png", PNG)])
        self.assertTrue(os.path.islink(path))


class SendTest(Case):
    ROUTE, QUERY = "/api/ops/console-attachments", {"lane": "hub"}

    def upload(self, name="a.png", caption="Before & after"):
        return attachments.upload_image(self.site.url, self.ROUTE, self.QUERY, (CID, SECRET), name, PNG, caption)

    def test_sends_bytes_caption_and_lane_and_returns_the_id(self):
        self.assertEqual(self.upload(), "%032x" % 1)
        r = self.site.seen[0]
        self.assertEqual((r["method"], r["path"], r["auth"]), ("POST", self.ROUTE + "?lane=hub", (CID, SECRET)))
        self.assertEqual(self.site.form(0), {"file": ("a.png", PNG), "caption": (None, "Before & after".encode())})

    def test_a_file_name_cannot_add_a_field_or_header(self):
        self.upload(name='x"; name="caption"\r\nX: 1.png', caption=None)
        form = self.site.form(0)
        self.assertEqual(list(form), ["file"])
        self.assertEqual(form["file"][1], PNG)

    def test_confirm_puts_the_ids(self):
        attachments.confirm_images(self.site.url, self.ROUTE, self.QUERY, (CID, SECRET), ["a" * 32])
        r = self.site.seen[0]
        self.assertEqual((r["method"], r["path"], json.loads(r["body"])),
                         ("PUT", self.ROUTE + "?lane=hub", {"ids": ["a" * 32]}))

    def test_each_refusal_is_one_line_without_a_token(self):
        for status, says in ((302, "access token"), (401, "access token"), (403, "access token"), (404, "lane"),
                             (405, "needs an update"), (413, "5 MB"), (415, "PNG, JPEG or WebP"),
                             (429, "limit"), (500, "500"), (503, "503")):
            with self.subTest(status):
                self.site.seen.clear()
                self.site.post = [status]
                with self.assertRaises(attachments.AttachError) as e:
                    self.upload()
                self.assertIn(says, str(e.exception))
                for bad in ("\n", SECRET, CID):
                    self.assertNotIn(bad, str(e.exception))
                self.assertEqual(len(self.site.seen), 1)

    def test_an_answer_without_an_id_is_an_error(self):
        for answer in (b"<html>", b"[]", b'{"id": "../x"}'):
            with self.subTest(answer):
                self.site.answer = answer
                with self.assertRaises(attachments.AttachError):
                    self.upload()

    def test_waits_30_seconds_at_most_and_reports_a_dead_website(self):
        with mock.patch.object(attachments, "_open", side_effect=TimeoutError("timed out")) as o:
            with self.assertRaises(attachments.AttachError) as e:
                self.upload()
        self.assertEqual(o.call_args.kwargs["timeout"], 30)
        self.assertIn("timed out", str(e.exception))


if __name__ == "__main__":
    unittest.main()
