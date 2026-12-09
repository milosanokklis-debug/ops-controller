"""590398cf: kit-code's check-diff.py lists removed or weakened tests as `test-removed`."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "plugins", "kit-code", "scripts", "check-diff.py")


class CheckDiffTestRemovedTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@t")
        self.git("config", "user.name", "t")
        self.write("tests/test_a.py", "def test_a():\n    x = 1\n    assert x == 1\n    assert x > 0\n")
        self.write("tests/test_b.py", "def test_b():\n    assert True\n")
        self.write("app.py", "def f():\n    assert_ok = 1\n    return assert_ok\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.git("checkout", "-q", "-b", "work")

    def git(self, *a):
        subprocess.run(["git", "-C", self.repo, *a], check=True, capture_output=True)

    def write(self, path, text):
        p = os.path.join(self.repo, path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def check(self):
        p = subprocess.run([sys.executable, SCRIPT, "main"], cwd=self.repo, capture_output=True, text=True)
        return p.returncode, p.stdout

    def test_590398cf_removed_assert_and_deleted_test_file(self):
        self.write("tests/test_a.py", "def test_a():\n    x = 1\n    assert x == 1\n")
        os.remove(os.path.join(self.repo, "tests", "test_b.py"))
        self.write("app.py", "def f():\n    return 1\n")
        self.git("commit", "-qam", "drop")
        rc, out = self.check()
        self.assertEqual(rc, 1, out)
        found = [ln for ln in out.splitlines() if ln.startswith("test-removed ")]
        self.assertEqual(len(found), 2, out)
        self.assertIn("test-removed tests/test_a.py:4 assert x > 0", found)
        self.assertTrue(any(ln.startswith("test-removed tests/test_b.py") for ln in found), out)

    def test_590398cf_added_test_is_ok(self):
        self.write("tests/test_c.py", "def test_c():\n    assert 2 == 2\n")
        self.git("add", ".")
        self.git("commit", "-qm", "add")
        self.assertEqual(self.check(), (0, "ok\n"))

    def test_590398cf_removed_plain_line_in_a_test_is_ok(self):
        self.write("tests/test_a.py", "def test_a():\n    assert x == 1\n    assert x > 0\n")
        self.git("commit", "-qam", "inline")
        self.assertEqual(self.check(), (0, "ok\n"))

    def test_590398cf_test_name_patterns(self):
        for path in ("src/foo_test.go", "web/a.test.ts", "web/b.spec.js", "__tests__/c.js", "test_d.py"):
            self.write(path, "it('works', () => {\n  expect(1).toBe(1)\n})\n")
        self.git("add", ".")
        self.git("commit", "-qm", "more")
        base = subprocess.run(["git", "-C", self.repo, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        self.git("branch", "-f", "main", base)
        for path in ("src/foo_test.go", "web/a.test.ts", "web/b.spec.js", "__tests__/c.js", "test_d.py"):
            self.write(path, "it('works', () => {\n})\n")
        self.git("commit", "-qam", "weaken")
        rc, out = self.check()
        self.assertEqual(rc, 1, out)
        self.assertEqual(sorted(ln.split(":")[0] for ln in out.splitlines()),
                         sorted("test-removed " + p for p in ("src/foo_test.go", "web/a.test.ts", "web/b.spec.js",
                                                               "__tests__/c.js", "test_d.py")))


if __name__ == "__main__":
    unittest.main()
