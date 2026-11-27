import glob
import json
import os
import subprocess
import sys
import unittest

from opsctl import claude


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = "sk-ant-oat01-FAKE-TOKEN-FOR-TESTS-ONLY"
PR = "https://github.com/me/app/pull/5"


class Lookup:
    def __init__(self, rc=0, out=TOKEN + "\n", exc=None):
        self.rc, self.out, self.exc, self.argv = rc, out, exc, None

    def __call__(self, argv, **kw):
        self.argv = argv
        if self.exc:
            raise self.exc
        return subprocess.CompletedProcess(argv, self.rc, self.out, "")


class TokenTest(unittest.TestCase):
    def test_AC_11_1_token_goes_to_child_env_only(self):
        base = {"PATH": "/bin"}
        look = Lookup()
        env = claude.with_oauth_token(base, run=look)
        self.assertEqual(look.argv, ["secret-tool", "lookup", "service", "claude-code", "account", "oauth-token"])
        self.assertEqual(env["CLAUDE_CODE_OAUTH_TOKEN"], TOKEN)
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", base)

    def test_AC_11_2_no_token_no_change(self):
        for look in (Lookup(rc=1, out=""), Lookup(out="\n"), Lookup(exc=FileNotFoundError("secret-tool"))):
            env = claude.with_oauth_token({"PATH": "/bin"}, run=look)
            self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", env)
        env = claude.with_oauth_token({"CLAUDE_CODE_OAUTH_TOKEN": "already"}, run=Lookup())
        self.assertEqual(env["CLAUDE_CODE_OAUTH_TOKEN"], "already")

    def test_AC_11_2_inherited_token_is_moved_to_claude_children_only(self):
        environ = {"PATH": "/bin", "CLAUDE_CODE_OAUTH_TOKEN": "inherited"}
        tok = claude.take_token(environ)
        self.assertEqual(tok, "inherited")
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", environ, "opsctl's own env (hub CLI, gh, git) keeps it")
        look = Lookup()
        env = claude.with_oauth_token(environ, run=look, token=tok)
        self.assertEqual(env["CLAUDE_CODE_OAUTH_TOKEN"], "inherited")
        self.assertIsNone(look.argv, "an inherited token needs no keychain lookup")
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", environ)
        self.assertIsNone(claude.take_token({"PATH": "/bin", "CLAUDE_CODE_OAUTH_TOKEN": ""}))

    def test_AC_11_2_keychain_off_skips_lookup(self):
        look = Lookup()
        env = claude.with_oauth_token({"PATH": "/bin", "OPSCTL_KEYCHAIN": "off"}, run=look)
        self.assertIsNone(look.argv)
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", env)

    def test_AC_11_2_hanging_keychain_times_out_quickly(self):
        look = Lookup(exc=subprocess.TimeoutExpired(["secret-tool"], 5))
        env = claude.with_oauth_token({"PATH": "/bin"}, run=look)
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", env)
        self.assertLessEqual(claude.TOKEN_TIMEOUT, 5)



if __name__ == "__main__":
    unittest.main()
