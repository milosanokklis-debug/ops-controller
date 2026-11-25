import glob
import json
import os
import subprocess
import sys
import unittest

from opsctl import kit
from tests.fakes import make_kit, tmpdir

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
        env = kit.with_oauth_token(base, run=look)
        self.assertEqual(look.argv, ["secret-tool", "lookup", "service", "claude-code", "account", "oauth-token"])
        self.assertEqual(env["CLAUDE_CODE_OAUTH_TOKEN"], TOKEN)
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", base)
        self.assertEqual(kit.child_env(env)["CLAUDE_CODE_OAUTH_TOKEN"], TOKEN)

    def test_AC_11_2_no_token_no_change(self):
        for look in (Lookup(rc=1, out=""), Lookup(out="\n"), Lookup(exc=FileNotFoundError("secret-tool"))):
            env = kit.with_oauth_token({"PATH": "/bin"}, run=look)
            self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", env)
        env = kit.with_oauth_token({"CLAUDE_CODE_OAUTH_TOKEN": "already"}, run=Lookup())
        self.assertEqual(env["CLAUDE_CODE_OAUTH_TOKEN"], "already")

    def test_AC_11_2_inherited_token_is_moved_to_claude_children_only(self):
        environ = {"PATH": "/bin", "CLAUDE_CODE_OAUTH_TOKEN": "inherited"}
        tok = kit.take_token(environ)
        self.assertEqual(tok, "inherited")
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", environ, "opsctl's own env (hub CLI, gh, git, agent-kit.sh) keeps it")
        look = Lookup()
        env = kit.with_oauth_token(environ, run=look, token=tok)
        self.assertEqual(env["CLAUDE_CODE_OAUTH_TOKEN"], "inherited")
        self.assertIsNone(look.argv, "an inherited token needs no keychain lookup")
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", environ)
        self.assertIsNone(kit.take_token({"PATH": "/bin", "CLAUDE_CODE_OAUTH_TOKEN": ""}))

    def test_AC_11_2_keychain_off_skips_lookup(self):
        look = Lookup()
        env = kit.with_oauth_token({"PATH": "/bin", "OPSCTL_KEYCHAIN": "off"}, run=look)
        self.assertIsNone(look.argv)
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", env)

    def test_AC_11_2_hanging_keychain_times_out_quickly(self):
        look = Lookup(exc=subprocess.TimeoutExpired(["secret-tool"], 5))
        env = kit.with_oauth_token({"PATH": "/bin"}, run=look)
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", env)
        self.assertLessEqual(kit.TOKEN_TIMEOUT, 5)

    def test_AC_11_3_token_reaches_claude_but_no_output_or_file(self):
        with tmpdir() as t:
            k, _ = make_kit(t)
            bindir = os.path.join(t, "bin")
            os.makedirs(bindir)
            seen = os.path.join(t, "claude-saw-token")
            with open(os.path.join(bindir, "secret-tool"), "w") as f:
                f.write("#!/bin/sh\necho %s\n" % TOKEN)
            with open(os.path.join(bindir, "claude"), "w") as f:
                f.write("#!%s\nimport json, os, sys\nsys.stdin.read()\n"
                        "open(%r, 'w').write('yes' if os.environ.get('CLAUDE_CODE_OAUTH_TOKEN') == %r else 'no')\n"
                        "print(json.dumps({'result': 'OPSCTL DONE %s', 'session_id': '123e4567-e89b-12d3-a456-426614174099'}))\n"
                        % (sys.executable, seen, TOKEN, PR))
            for n in ("secret-tool", "claude"):
                os.chmod(os.path.join(bindir, n), 0o755)
            job = os.path.join(t, "job.json")
            with open(job, "w") as f:
                json.dump({"id": "tok1", "repo": "me/app", "path": "", "title": "t", "prompt": "p"}, f)
            st = os.path.join(t, "state")
            env = dict(os.environ, PATH=bindir + os.pathsep + "/usr/bin:/bin", OPSCTL_KIT=k, OPSCTL_STATE_DIR=st)
            env.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
            p = subprocess.run([sys.executable, "-m", "opsctl", "run", "--job-file", job], cwd=ROOT, env=env,
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            with open(seen) as f:
                self.assertEqual(f.read(), "yes")
            self.assertNotIn(TOKEN, p.stdout + p.stderr)
            for path in glob.glob(os.path.join(st, "**", "*"), recursive=True):
                if os.path.isfile(path):
                    with open(path, errors="replace") as f:
                        self.assertNotIn(TOKEN, f.read(), path)


if __name__ == "__main__":
    unittest.main()
