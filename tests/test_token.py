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
    def setUp(self):  # an empty HOME, so the real user's token file is never read
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_AC_11_1_token_goes_to_child_env_only(self):
        base = {"PATH": "/bin", "HOME": self.home}
        look = Lookup()
        env = claude.with_oauth_token(base, run=look)
        self.assertEqual(look.argv, ["secret-tool", "lookup", "service", "claude-code", "account", "oauth-token"])
        self.assertEqual(env["CLAUDE_CODE_OAUTH_TOKEN"], TOKEN)
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", base)

    def test_AC_11_2_no_token_no_change(self):
        for look in (Lookup(rc=1, out=""), Lookup(out="\n"), Lookup(exc=FileNotFoundError("secret-tool"))):
            env = claude.with_oauth_token({"PATH": "/bin", "HOME": self.home}, run=look)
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
        env = claude.with_oauth_token({"PATH": "/bin", "HOME": self.home, "OPSCTL_KEYCHAIN": "off"}, run=look)
        self.assertIsNone(look.argv)
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", env)

    def test_AC_11_2_hanging_keychain_times_out_quickly(self):
        look = Lookup(exc=subprocess.TimeoutExpired(["secret-tool"], 5))
        env = claude.with_oauth_token({"PATH": "/bin", "HOME": self.home}, run=look)
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", env)
        self.assertLessEqual(claude.TOKEN_TIMEOUT, 5)


class TokenFileTest(unittest.TestCase):
    """The token file setup.sh writes (no keyring): $XDG_CONFIG_HOME/ops/claude-token, 0600."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(self.home)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, rel, text):
        p = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        os.chmod(p, 0o600)

    def test_AC_1_1_file_token_when_no_keyring(self):
        self.put(".config/ops/claude-token", TOKEN)
        env = claude.with_oauth_token({"HOME": self.home, "PATH": "/bin"}, run=Lookup(rc=1, out=""))
        self.assertEqual(env.get("CLAUDE_CODE_OAUTH_TOKEN"), TOKEN)
        env = claude.with_oauth_token({"HOME": self.home, "OPSCTL_KEYCHAIN": "off"}, run=Lookup())
        self.assertEqual(env.get("CLAUDE_CODE_OAUTH_TOKEN"), TOKEN)

    def test_AC_1_2_xdg_config_home_is_used(self):
        self.put(".config/ops/claude-token", "wrong-home-token")
        self.put("xdg/ops/claude-token", TOKEN)
        env = claude.with_oauth_token({"HOME": self.home, "XDG_CONFIG_HOME": os.path.join(self.home, "xdg")},
                                      run=Lookup(exc=FileNotFoundError("secret-tool")))
        self.assertEqual(env.get("CLAUDE_CODE_OAUTH_TOKEN"), TOKEN)

    def test_AC_1_4_keyring_wins_and_bad_files_are_ignored(self):
        self.put(".config/ops/claude-token", "file-token")
        env = claude.with_oauth_token({"HOME": self.home}, run=Lookup())
        self.assertEqual(env["CLAUDE_CODE_OAUTH_TOKEN"], TOKEN)
        for bad in ("", "\n", "a\nb\n"):
            self.put(".config/ops/claude-token", bad)
            env = claude.with_oauth_token({"HOME": self.home}, run=Lookup(rc=1, out=""))
            self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", env, repr(bad))

    def test_AC_1_4_binary_file_is_ignored(self):
        p = os.path.join(self.home, ".config/ops/claude-token")
        os.makedirs(os.path.dirname(p))
        with open(p, "wb") as f:
            f.write(b"\xff\xfe\x00bad")
        env = claude.with_oauth_token({"HOME": self.home}, run=Lookup(rc=1, out=""))
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", env)

    def test_AC_1_3_status_reports_the_file_store_without_the_value(self):
        from tests import fake_tools
        log = os.path.join(self.tmp.name, "calls.jsonl")
        bindir = fake_tools.make_bin(os.path.join(self.tmp.name, "bin"))
        env = {"HOME": self.home, "USER": "alice", "PATH": bindir + os.pathsep + "/usr/bin:/bin",
               "FAKE_LOG": log, "LANG": "C.UTF-8"}
        self.put(".config/ops/claude-token", TOKEN)
        p = subprocess.run([sys.executable, "-m", "opsctl", "status"], cwd=ROOT, env=env, capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("token found (file)", p.stdout)
        self.assertNotIn(TOKEN, p.stdout + p.stderr)
        os.remove(os.path.join(self.home, ".config/ops/claude-token"))
        p = subprocess.run([sys.executable, "-m", "opsctl", "status"], cwd=ROOT, env=env, capture_output=True,
                           text=True, timeout=60)
        self.assertIn("no token in keychain", p.stdout)
        self.assertNotIn("token found", p.stdout)


if __name__ == "__main__":
    unittest.main()
