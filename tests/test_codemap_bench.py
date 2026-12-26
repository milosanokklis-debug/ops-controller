"""Job cfa01c7d steps 1 and 2: scripts/codemap_bench.py compares the codebase maps with fake tools, grades answers in
code, and never publishes a number measured on Spanner Omni; the report holds the raw rows' tables."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "codemap_bench.py")

FAKES = {
    "npm": """
import os, sys
a = sys.argv[1:]
d = os.path.join(a[a.index("--prefix") + 1], "node_modules", ".bin")
os.makedirs(d)
name = "spannercg" if "spannercg" in a[-1] else "codegraph"
with open(os.path.join(d, name), "w") as f:
    f.write(open(os.path.join(os.environ["FAKES"], "map")).read())
os.chmod(os.path.join(d, name), 0o755)
""",
    "uv": """
import os
d = os.environ["UV_TOOL_BIN_DIR"]
os.makedirs(d, exist_ok=True)
with open(os.path.join(d, "graphify"), "w") as f:
    f.write(open(os.path.join(os.environ["FAKES"], "map")).read())
os.chmod(os.path.join(d, "graphify"), 0o755)
""",
    "map": """
import json, os, sys
with open(os.environ["HOME"] + "/calls.jsonl", "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "tool": os.path.basename(sys.argv[0]), "env": sorted(os.environ)}) + "\\n")
""",
    "docker": """
import json, os, sys
with open(os.environ["FAKES"] + "/docker.jsonl", "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1] == "run" and os.environ.get("DOCKER_FAILS"):
    sys.exit("no space: 987654 bytes")
if sys.argv[1] == "logs":
    print("Spanner is ready")
if sys.argv[1] == "exec":
    print(987654321)
""",
    "claude": """
import json, os, sys
q = sys.stdin.read()
with open(os.environ["FAKES"] + "/claude.jsonl", "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "prompt": q, "cwd": os.getcwd(), "env": sorted(os.environ)}) + "\\n")
sp = "spannercg" in " ".join(sys.argv)
right = "ask one" in q
print(json.dumps({"is_error": False, "num_turns": 3, "duration_ms": 1000, "total_cost_usd": 987.654 if sp else 0.25,
    "result": "Because.\\n\\n**ANSWER:** " + ("`src/a.py:f`, src/b.py:B.g()" if right else "src/a.py:f"),
    "usage": {"input_tokens": 987654 if sp else 10, "cache_creation_input_tokens": 20, "cache_read_input_tokens": 30,
              "output_tokens": 40}}))
""",
}


def load():
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    try:
        import codemap_bench
    finally:
        sys.path.pop(0)
    return codemap_bench


class BenchRunTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name
        self.fakes = os.path.join(self.tmp, "fakes")
        os.makedirs(self.fakes)
        for name, code in FAKES.items():
            p = os.path.join(self.fakes, name)
            with open(p, "w") as f:
                f.write("#!%s\n%s" % (sys.executable, code))
            os.chmod(p, 0o755)
        repo = os.path.join(self.tmp, "origin")
        os.makedirs(repo)
        g = lambda *a: subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True,
                                      capture_output=True, text=True).stdout.strip()
        g("init", "-q", "-b", "main")
        with open(os.path.join(repo, "a.py"), "w") as f:
            f.write("def f(): pass\n")
        g("add", ".")
        g("commit", "-qm", "one")
        sha = g("rev-parse", "HEAD")
        g("commit", "-qm", "two", "--allow-empty")
        self.sha = sha
        self.questions = os.path.join(self.tmp, "q.json")
        with open(self.questions, "w") as f:
            json.dump({"repos": {"r": {"url": repo, "commit": sha}}, "questions": [
                {"id": "q1", "repo": "r", "ask": "ask one", "expect": ["src/b.py:g", "src/a.py:f"]},
                {"id": "q2", "repo": "r", "ask": "ask two", "expect": ["src/b.py:g", "src/a.py:f"]}]}, f)

    def bench(self, *args, **env):
        self.out, self.work = os.path.join(self.tmp, "out.json"), os.path.join(self.tmp, "work")
        e = dict(os.environ, PATH=self.fakes + os.pathsep + os.environ["PATH"], FAKES=self.fakes,
                 ANTHROPIC_API_KEY="k", **env)
        p = subprocess.run([sys.executable, SCRIPT, "--questions", self.questions, "--out", self.out, "--work",
                            self.work, *args], env=e, capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.printed = p.stdout + p.stderr
        with open(self.out) as f:
            return json.load(f)

    def lines(self, name):
        with open(os.path.join(self.fakes, name)) as f:
            return [json.loads(x) for x in f]

    def test_rows_grades_and_nothing_from_omni_published(self):
        got = self.bench()
        self.assertEqual({(r["arm"], r["id"]): r["correct"] for r in got["rows"]},
                         {(a, q): q == "q1" for a in ("none", "graphify", "codegraph") for q in ("q1", "q2")})
        self.assertEqual({r["total_tokens"] for r in got["rows"]}, {100})
        self.assertEqual({(i["arm"], i["repo"]) for i in got["index"]}, {("graphify", "r"), ("codegraph", "r")})
        text = json.dumps(got) + self.printed
        self.assertNotIn("987", text)
        self.assertIn("withheld", got["spannercg"])
        private = [os.path.join(self.work, n) for n in os.listdir(self.work) if n.startswith("private")]
        self.assertEqual(len(private), 1)
        with open(private[0]) as f:
            mine = json.load(f)
        self.assertEqual([r["correct"] for r in mine["rows"]], [True, False])
        self.assertEqual(os.stat(private[0]).st_mode & 0o777, 0o600)

    def test_each_arm_runs_isolated_and_the_container_is_removed(self):
        self.bench()
        calls = self.lines("claude.jsonl")
        self.assertEqual(len(calls), 8)
        for c in calls:
            a = c["argv"]
            self.assertEqual(a[a.index("--model") + 1], "claude-sonnet-5-6")
            self.assertEqual(a[a.index("--permission-mode") + 1], "dontAsk")
            self.assertIn("--max-turns", a)
            self.assertIn("--max-budget-usd", a)
            self.assertIn("--strict-mcp-config", a)
            self.assertNotIn("ANTHROPIC_API_KEY", c["env"])
            self.assertEqual("--mcp-config" in a, "spannercg_explore" in " ".join(a))
            head = subprocess.run(["git", "-C", c["cwd"], "rev-parse", "HEAD"], capture_output=True, text=True)
            self.assertIn(head.stdout.strip(), (self.sha, ""))
        self.assertEqual(sum("--mcp-config" in c["argv"] for c in calls), 2)
        docker = self.lines("docker.jsonl")
        run = next(d for d in docker if d[0] == "run")
        self.assertIn("--cpus=4", run)
        self.assertRegex(" ".join(run), r"spanner-omni@sha256:[0-9a-f]{64}")
        self.assertEqual([v for v in run if ":/" in v and "@" not in v], ["codemap-bench-omni:/spanner"])
        self.assertEqual([d[:2] for d in docker[-2:]], [["rm", "-f"], ["volume", "rm"]])

    def test_map_tools_get_a_throwaway_home_and_no_keys(self):
        self.bench()
        with open(os.path.join(self.work, "home", "calls.jsonl")) as f:
            calls = [json.loads(x) for x in f]
        self.assertEqual({c["tool"] for c in calls}, {"graphify", "codegraph", "spannercg"})
        for c in calls:
            self.assertNotIn("ANTHROPIC_API_KEY", c["env"])
            self.assertNotIn("install", c["argv"])
            self.assertIn("CODEGRAPH_TELEMETRY", c["env"])
            self.assertIn("GRAPHIFY_BACKEND", c["env"])

    def test_omni_that_fails_is_not_run_and_the_rest_goes_on(self):
        got = self.bench(DOCKER_FAILS="1")
        self.assertRegex(got["spannercg"], "^not run: ")
        self.assertNotIn("987", json.dumps(got) + self.printed)
        self.assertEqual(len(got["rows"]), 6)
        self.assertEqual([d[:2] for d in self.lines("docker.jsonl")[-2:]], [["rm", "-f"], ["volume", "rm"]])


class GradeTest(unittest.TestCase):
    def test_only_the_exact_set_on_the_last_answer_line_is_right(self):
        grade = load().grade
        want = ["src/a.py:f", "g"]
        self.assertTrue(grade("ANSWER: x\nANSWER: `g`, `./src/a.py:C.f()`", want))
        self.assertFalse(grade("ANSWER: g", want))
        self.assertFalse(grade("ANSWER: g, src/a.py:f, h", want))
        self.assertFalse(grade("g, src/a.py:f", want))
        self.assertFalse(grade("", want))


class ReportTest(unittest.TestCase):
    def test_report_holds_the_tables_of_the_raw_rows_and_no_omni_number(self):
        with open(os.path.join(ROOT, "docs", "codemap-results.json")) as f:
            results = json.load(f)
        with open(os.path.join(ROOT, "docs", "codemap-comparison.md")) as f:
            report = f.read()
        bench = load()
        self.assertIn(bench.summary_table(results), report)
        self.assertIn(bench.question_table(results), report)
        self.assertEqual({r["arm"] for r in results["rows"] + results["index"]}, {"none", "graphify", "codegraph"})
        self.assertEqual(len(results["rows"]), 27)
        for line in report.splitlines():
            if line.startswith("| SpannerCG"):
                self.assertIn("withheld", line)


if __name__ == "__main__":
    unittest.main()
