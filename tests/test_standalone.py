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
    def test_AC_2_5_agent_skills_come_from_the_plugins_setup_enables(self):
        from opsctl.setup import KIT_PLUGINS
        # what `opsctl setup` enables (plugins step) and installs (skills step: this repo's skills/)
        enabled = {p.split("@", 1)[0] for p in KIT_PLUGINS} | set(os.listdir(os.path.join(ROOT, "skills")))
        for n in sorted(n for n in os.listdir(os.path.join(ROOT, "agents")) if n.endswith(".md")):
            with open(os.path.join(ROOT, "agents", n)) as f:
                text = f.read()
            fm = text.split("---", 2)[1]
            for line in fm.splitlines():
                if line.startswith("skills:"):
                    for s in filter(None, (x.strip() for x in line.split(":", 1)[1].split(","))):
                        self.assertIn(s.split(":", 1)[0], enabled, "%s: %s" % (n, s))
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


# The kit's plugins are enabled by `opsctl setup` and named by the agent definitions; the runtime (listener, jobs,
# workspaces) still runs with no kit checkout.
KIT_OK = ("agents/", "agents-src/", "plugins/", ".claude-plugin/", "docs/", "tests/", "README.md", "CHANGELOG.md", "install.sh", "opsctl/setup.py",
          "opsctl/agents.py", "scripts/gen_workflow.py", "skills/make-agent/templates/")


class DocsGrepTest(unittest.TestCase):
    def test_AC_2_6_kit_names_only_in_agents_setup_docs_tests(self):
        import re
        files = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True,
                               check=True).stdout.split("\0")
        pat = re.compile("|".join(KIT_NAMES))
        bad, agents_hit = [], False
        for rel in filter(None, files):
            path = os.path.join(ROOT, rel)
            if not os.path.isfile(path):
                continue
            with open(path, "rb") as f:
                data = f.read()
            if b"\0" in data or not pat.search(data.decode("utf-8", "replace")):
                continue
            agents_hit |= rel.startswith("agents/")
            if not rel.startswith(KIT_OK) and rel not in NOT_OURS:
                bad.append(rel)
        self.assertEqual(bad, [])
        self.assertTrue(agents_hit, "the builders name the kit-code skills they use")

    def test_AC_5_1_docs_name_the_plugins_step(self):
        def read(*p):
            with open(os.path.join(ROOT, *p)) as f:
                return " ".join(f.read().split())
        for rel in (("docs", "owner-steps.md"), ("docs", "setup-user.md"), ("docs", "design.md"), ("README.md",)):
            self.assertNotIn("no claude plugins are needed", read(*rel).lower(), rel)
        steps = read("docs", "owner-steps.md")
        self.assertIn("plugins: enables the agent kit's Claude plugins", steps)
        self.assertIn("claude plugin install kit-code@agent-kit --scope user", steps)
        self.assertIn("claude plugin marketplace add <this checkout>", steps)
        user = read("docs", "setup-user.md")
        self.assertIn("plugins step", user)
        self.assertIn("no extra repo access is needed", user)
        self.assertIn("tools step", user)

    def test_AC_7_2_owner_steps_this_pc(self):
        with open(os.path.join(ROOT, "docs", "owner-steps.md")) as f:
            t = f.read()
        self.assertIn("git pull", t)
        self.assertIn("./install.sh --lane personal", t)


if __name__ == "__main__":
    unittest.main()
