"""scripts/verify.sh fails when a generated doc is stale."""
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class VerifyHubDocsTest(unittest.TestCase):
    def verify(self, generator_exit, generator="gen_hub_docs.py"):
        """verify.sh's exit code in a throwaway repo; None: the repo has no generator."""
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            os.makedirs(os.path.join(tmp, "scripts"))
            os.makedirs(os.path.join(tmp, "tests"))
            shutil.copy(os.path.join(ROOT, "scripts", "verify.sh"), os.path.join(tmp, "scripts"))
            open(os.path.join(tmp, "tests", "__init__.py"), "w").close()
            with open(os.path.join(tmp, "tests", "test_ok.py"), "w") as f:
                f.write("import unittest\n\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        pass\n")
            if generator_exit is not None:
                with open(os.path.join(tmp, "scripts", generator), "w") as f:
                    f.write("import sys\nsys.exit(%d if '--check' in sys.argv else 0)\n" % generator_exit)
            env = dict(os.environ, VERIFY_SLOT_HELD="1")
            return subprocess.run(["bash", "scripts/verify.sh"], cwd=tmp, env=env, capture_output=True,
                                  timeout=60).returncode

    def test_stale_doc_fails(self):
        self.assertNotEqual(self.verify(1), 0)

    def test_stale_workflow_file_fails(self):
        self.assertNotEqual(self.verify(1, "gen_workflow.py"), 0)
        self.assertEqual(self.verify(0, "gen_workflow.py"), 0)

    def test_current_doc_or_no_generator_passes(self):
        self.assertEqual(self.verify(0), 0)
        self.assertEqual(self.verify(None), 0)


if __name__ == "__main__":
    unittest.main()
