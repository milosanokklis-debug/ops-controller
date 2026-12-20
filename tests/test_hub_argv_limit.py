import os
import stat
import tempfile
import unittest

from opsctl import hub as hubmod
from opsctl.hub import CliHub, HubError, Unreachable
from opsctl.outbox import Outbox


class ArgvLimitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ran = os.path.join(self.tmp.name, "ran")
        self.cli = os.path.join(self.tmp.name, "stub")
        with open(self.cli, "w") as f:
            f.write('#!/bin/sh\necho x >> "%s"\necho "200 OK" >&2\necho \'{"ok":true}\'\n' % self.ran)
        os.chmod(self.cli, os.stat(self.cli).st_mode | stat.S_IXUSR)
        self.hub = CliHub(cli=self.cli, env={"PATH": os.environ["PATH"]})

    def runs(self):
        return len(open(self.ran).read().split()) if os.path.exists(self.ran) else 0

    def test_oversized_body_is_a_413_not_unreachable(self):
        with self.assertRaises(HubError) as cm:
            self.hub.call("POST", "/x", {"doc": "é" * 30000})
        e = cm.exception
        self.assertNotIsInstance(e, Unreachable)
        self.assertEqual(e.status, 413)
        self.assertIn("180011 bytes > limit %d" % hubmod.MAX_ARG_BYTES, str(e))
        self.assertEqual(self.runs(), 0)

    def test_body_under_the_limit_runs(self):
        body = {"doc": "a" * (hubmod.MAX_ARG_BYTES - 20)}
        self.assertEqual(self.hub.call("POST", "/x", body), (200, {"ok": True}))
        self.assertEqual(self.runs(), 1)

    def test_outbox_drops_oversized_entry_and_sends_next(self):
        box = Outbox(os.path.join(self.tmp.name, "ob"))
        hub = CliHub(cli=self.cli, env={"PATH": os.environ["PATH"]}, outbox=box)
        big = box.put("POST", "/big", {"doc": "é" * 30000})
        box.put("POST", "/small", {"a": 1})
        self.assertEqual(hub.flush(), 1)
        self.assertEqual(self.runs(), 1)
        self.assertIn(big, box.dropped)
        log = open(os.path.join(box.dir, "dropped.log")).read()
        self.assertIn("413 POST /big", log)
        self.assertEqual(box._files(), [])


if __name__ == "__main__":
    unittest.main()
