"""scripts/verify.sh caps the words of every agent file (minimal instructions F9)."""
import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAP_LINE = re.compile(r"^\s*(agents/\S+\.md|role:\S+)=(\d+)$", re.M)
F10_AGENTS = ("lane-console", "bigbosssteven", "project-manager", "devops", "qa-kevin", "agent-maker")


def caps():
    with open(os.path.join(ROOT, "scripts", "verify.sh"), encoding="utf-8") as f:
        return [(path, int(words)) for path, words in CAP_LINE.findall(f.read())]


class InstructionCapsTest(unittest.TestCase):
    def test_c108b4cd_every_agent_file_has_one_cap(self):
        agents = [os.path.relpath(p, ROOT) for pattern in ("agents/*.md", "agents/shared/*.md")
                  for p in glob.glob(os.path.join(ROOT, pattern))]
        self.assertEqual(sorted(path for path, _ in caps() if not path.startswith("role:")), sorted(agents))

    def test_every_role_of_the_table_has_one_cap(self):
        with open(os.path.join(ROOT, "opsctl", "roles.json"), encoding="utf-8") as f:
            roles = json.load(f)
        self.assertEqual(sorted(path for path, _ in caps() if path.startswith("role:")),
                         sorted("role:" + name for name in roles))
        self.assertLessEqual(dict(caps())["role:builder"], 150)

    def test_3fe638d5_f10_agents_at_most_1000_words(self):
        limits = dict(caps())
        for name in F10_AGENTS:
            with self.subTest(name):
                self.assertLessEqual(limits["agents/%s.md" % name], 1000)

    def test_c108b4cd_verify_fails_one_word_over_a_cap(self):
        self.assertTrue(caps(), "no caps in scripts/verify.sh")
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            for d in ("scripts", "agents/shared", "opsctl"):
                os.makedirs(os.path.join(tmp, d))
            for name in ("verify.sh", "instruction_size.py"):
                shutil.copy(os.path.join(ROOT, "scripts", name), os.path.join(tmp, "scripts"))
            tasks = {path[len("role:"):]: words for path, words in caps() if path.startswith("role:")}

            def write_roles(extra=0):
                with open(os.path.join(tmp, "opsctl", "roles.json"), "w") as f:
                    json.dump({name: {"task": "w " * (words + extra)} for name, words in tasks.items()}, f)

            write_roles()
            for path, words in caps():
                if not path.startswith("role:"):
                    with open(os.path.join(tmp, path), "w") as f:
                        f.write("w " * words)

            def verify():
                env = dict(os.environ, VERIFY_SLOT_HELD="1")
                return subprocess.run(["bash", "scripts/verify.sh"], cwd=tmp, env=env, capture_output=True,
                                      text=True, timeout=60)

            at_cap = verify()
            self.assertEqual(at_cap.returncode, 0, at_cap.stderr)
            write_roles(extra=1)
            over = verify()
            self.assertEqual(over.returncode, 1, over.stderr)
            self.assertTrue(tasks, "no role caps in scripts/verify.sh")
            for name in tasks:
                self.assertIn("role:" + name, over.stderr)
            write_roles()
            path = caps()[0][0]
            with open(os.path.join(tmp, path), "a") as f:
                f.write("w")
            over = verify()
            self.assertNotEqual(over.returncode, 0)
            self.assertIn(path, over.stderr)


if __name__ == "__main__":
    unittest.main()
