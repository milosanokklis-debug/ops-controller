"""`opsctl docs [guide|opsctl|api|builder]`: read-only, from any cwd, with no job env."""
import io
import os
import stat
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class DocsCliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def opsctl(self, *args, gh=None):
        """bin/opsctl from an unrelated cwd without OPSCTL_*; gh: the body of a fake gh."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("OPSCTL_")}
        if gh is not None:
            path = os.path.join(self.tmp, "gh")
            with open(path, "w") as f:
                f.write("#!/bin/sh\n" + gh)
            os.chmod(path, stat.S_IRWXU)
            env["PATH"] = self.tmp + os.pathsep + env["PATH"]
        return subprocess.run([os.path.join(ROOT, "bin", "opsctl")] + list(args), cwd=self.tmp, env=env,
                              capture_output=True, text=True, timeout=60)

    def test_guide_and_commands_print_the_committed_files(self):
        for args, name in ((("docs",), "guide.md"), (("docs", "guide"), "guide.md"), (("docs", "opsctl"), "opsctl.md"),
                           (("docs", "builder"), "builder.md"), (("docs", "devops"), "devops.md")):
            r = self.opsctl(*args)
            self.assertEqual((r.returncode, r.stdout), (0, read("docs", "hub", name)), args)

    def test_api_prints_what_gh_returns_for_ops_hubs_file(self):
        r = self.opsctl("docs", "api", gh='echo "# Hub API"\necho "$*"\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("# Hub API", r.stdout)
        self.assertIn("repos/milosanokklis-debug/ops-hub/contents/docs/api.md", r.stdout)

    def test_api_failure_is_one_line(self):
        r = self.opsctl("docs", "api", gh='echo "gh: Not Found (HTTP 404)" >&2\nexit 1\n')
        self.assertEqual(r.returncode, 1)
        said = (r.stdout + r.stderr).strip()
        self.assertEqual(len(said.splitlines()), 1, said)
        self.assertIn("HTTP 404", said)
        self.assertIn("docs/contract.md", said)

    def test_api_timeout_or_missing_gh_is_one_line(self):
        from opsctl import hubdocs
        for error, why in ((subprocess.TimeoutExpired("gh", 1), "timed out"), (FileNotFoundError("no gh"), "no gh")):
            def run(*a, **kw):
                self.assertTrue(kw["timeout"])
                raise error
            out, err = io.StringIO(), io.StringIO()
            self.assertEqual(hubdocs.main("api", out, err, run=run), 1)
            self.assertEqual(out.getvalue(), "")
            self.assertEqual(len(err.getvalue().strip().splitlines()), 1)
            self.assertIn(why, err.getvalue())


if __name__ == "__main__":
    unittest.main()
