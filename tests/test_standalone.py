"""ops-standalone: ops-controller runs coding jobs with no agent kit installed or cloned."""
import importlib
import os
import pkgutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class NoKitModulesTest(unittest.TestCase):
    def test_AC_1_1_no_kit_or_v1_modules(self):
        import opsctl
        names = {m.name for m in pkgutil.iter_modules(opsctl.__path__)}
        for gone in ("kit", "run", "daemon", "localhub"):
            self.assertNotIn(gone, names)
        for n in sorted(x for x in names if not x.startswith("_")):
            importlib.import_module("opsctl." + n)  # every module imports with no kit around
        from opsctl import config
        self.assertFalse(hasattr(config, "kit_root"))
        self.assertTrue(hasattr(importlib.import_module("opsctl.claude"), "with_oauth_token"))

    def test_AC_1_2_opsctl_run_is_gone(self):
        p = subprocess.run([sys.executable, "-m", "opsctl", "run"], cwd=ROOT, capture_output=True, text=True,
                           timeout=60, env=dict(os.environ, OPSCTL_KEYCHAIN="off"))
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("opsctl listen", p.stdout + p.stderr)


class IsOursTest(unittest.TestCase):
    def test_AC_1_3_is_ours(self):
        from opsctl import proc
        sid = "123e4567-e89b-12d3-a456-426614174000"
        # a process whose argv looks like a claude agent: argv[0] "claude", then the session id
        p = subprocess.Popen(["bash", "-c", 'exec -a claude python3 -c "import time; time.sleep(30)" "$0"', sid])
        try:
            import time
            for _ in range(50):  # wait for the exec
                if proc.is_ours(p.pid, sid):
                    break
                time.sleep(0.05)
            self.assertTrue(proc.is_ours(p.pid, sid))
            self.assertFalse(proc.is_ours(p.pid, "00000000-0000-0000-0000-000000000000"))
            self.assertFalse(proc.is_ours(os.getpid(), sid))
        finally:
            p.kill()
            p.wait()
        self.assertFalse(proc.is_ours(p.pid, sid))


class AgentsTest(unittest.TestCase):
    def test_AC_3_1_agents_need_no_plugin(self):
        import re
        for n in sorted(os.listdir(os.path.join(ROOT, "agents"))):
            with open(os.path.join(ROOT, "agents", n)) as f:
                text = f.read()
            fm = text.split("---", 2)[1]
            self.assertNotIn("skills:", fm, n)  # a plugin skill (name:skill) would need a plugin installed
            self.assertIsNone(re.search(r"[a-z-]+:[a-z-]+-?[a-z]*\b(?=\s*$)", fm.split("description:")[0]), n)
        with open(os.path.join(ROOT, "agents", "devops.md")) as f:
            devops = f.read()
        self.assertNotIn(" vet ", devops)
        self.assertIn("ops-controller", devops)
        with open(os.path.join(ROOT, "agents", "builder.md")) as f:
            builder = f.read().lower()
        self.assertIn("smallest change", builder)
        self.assertIn("short progress notes", builder)


# owned by the parallel part ops-setup-one (bootstrap.sh is deleted there); kept out of this part's grep
NOT_OURS = {"bootstrap.sh", "docs/setup-user.md", "tests/fake_boot.py", "tests/test_setup_user_doc.py"}
KIT_NAMES = ["new" + "_ai_setup", "agent" + "-kit", "kit" + "-core", "kit" + "-code", "kit" + "-design"]


class DocsGrepTest(unittest.TestCase):
    def test_AC_7_1_no_kit_names_left(self):
        import re
        files = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True,
                               check=True).stdout.split("\0")
        pat = re.compile("|".join(KIT_NAMES))
        hits = {}
        for rel in filter(None, files):
            if rel in NOT_OURS or re.match(r"tests/test_bootstrap_.*\.py$", rel):
                continue
            path = os.path.join(ROOT, rel)
            if not os.path.isfile(path):
                continue
            with open(path, "rb") as f:
                data = f.read()
            if b"\0" in data:  # binary, as grep -I
                continue
            n = sum(1 for line in data.decode("utf-8", "replace").splitlines() if pat.search(line))
            if n:
                hits[rel] = n
        self.assertEqual(hits, {"CHANGELOG.md": 1, "docs/owner-steps.md": 1})

    def test_AC_7_2_owner_steps_this_pc(self):
        with open(os.path.join(ROOT, "docs", "owner-steps.md")) as f:
            t = f.read()
        self.assertIn("git pull", t)
        self.assertIn("./install.sh --lane personal", t)


if __name__ == "__main__":
    unittest.main()
