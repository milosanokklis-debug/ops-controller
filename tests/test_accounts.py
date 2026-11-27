"""Step 4: each job uses the GitHub account its repo maps to; the token reaches only that job's processes."""
import json
import os
import stat
import sys
import unittest

from opsctl import state
from tests.fakes import FakeHandle, tmpdir

try:
    from opsctl import accounts
except ImportError:  # red: the module does not exist yet
    accounts = None

WORK_TOKEN = "gho_" + "W" * 36
HOME_TOKEN = "gho_" + "H" * 36
PR = "https://github.com/me/app/pull/3"


class FakeGh:
    def __init__(self, root, tokens):
        self.dir = os.path.join(root, "fakegh")
        os.makedirs(self.dir)
        b = os.path.join(root, "ghbin")
        os.makedirs(b)
        p = os.path.join(b, "gh")
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_gh.py")
        with open(p, "w") as f:
            f.write("#!/bin/sh\nexec %s %s \"$@\"\n" % (sys.executable, script))
        os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
        with open(os.path.join(self.dir, "tokens.json"), "w") as f:
            json.dump(tokens, f)
        self.env = {"PATH": b + os.pathsep + os.environ.get("PATH", ""), "FAKE_GH_DIR": self.dir,
                    "HOME": root}

    def set(self, name, value):
        with open(os.path.join(self.dir, name), "w") as f:
            f.write(value)

    def calls(self):
        p = os.path.join(self.dir, "calls.jsonl")
        if not os.path.exists(p):
            return []
        with open(p) as f:
            return [json.loads(l) for l in f]


GH = {"default": "me-home", "accounts": {"acme/*": "me-work", "acme/open-source": "me-home",
                                         "me/app": "me-work"}}


class LookupTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(accounts, "opsctl.accounts is missing")

    def test_AC_4_1_exact_repo_beats_owner_wildcard_beats_default(self):
        self.assertEqual(accounts.account_for(GH, "acme/open-source"), "me-home")
        self.assertEqual(accounts.account_for(GH, "acme/billing"), "me-work")
        self.assertEqual(accounts.account_for(GH, "someone/else"), "me-home")

    def test_AC_4_1_case_and_url_forms_match(self):
        self.assertEqual(accounts.account_for(GH, "ACME/Billing"), "me-work")
        self.assertEqual(accounts.account_for(GH, "https://github.com/acme/billing.git"), "me-work")

    def test_AC_4_1_no_map_gives_none(self):
        self.assertIsNone(accounts.account_for({"default": None, "accounts": {}}, "acme/billing"))
        self.assertIsNone(accounts.account_for(None, "acme/billing"))












if __name__ == "__main__":
    unittest.main()
