#!/usr/bin/env python3
"""Compare codebase maps on the hub repos: no map, graphify, CodeGraph and SpannerCG (docs/codemap-comparison.md).

    python3 scripts/codemap_bench.py [--out docs/codemap-results.json] [--work DIR] [--arms none,graphify,...]

Installs the pinned tools and clones the pinned commits of scripts/codemap_questions.json in a work folder outside the
repos, builds each map, then asks each question once per arm with headless `claude -p` (read-only tools, capped) and
grades the answer in code. Uses the Claude login, never an API key. Needs git, npm, uv, claude and, for SpannerCG,
Docker (about 1.7 GB image).

SpannerCG runs on a local Spanner Omni container, removed at the end. Omni's terms (3.4) forbid publishing benchmark
results, so its rows go only to private-spannercg.json in the work folder and are never printed.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MODEL = "claude-sonnet-5-6"
MAX_TURNS, MAX_USD, RUN_TIMEOUT = "30", "1", 600
OMNI_NAME = "codemap-bench-omni"
OMNI_IMAGE = ("us-docker.pkg.dev/spanner-omni/images/spanner-omni"
              "@sha256:22ece4b77a8de04b47d9506b9c09e675d909a184e1cf98a20cc41bf2259aef48")  # 2026.r4-lts.1
WITHHELD = "measured locally; results withheld (Spanner Omni licence terms, 3.4)"
VERSIONS = {"graphify": "0.9.133", "codegraph": "1.6.7", "spannercg": "0.1.19"}
NPM = {"codegraph": "@colbymchenry/codegraph", "spannercg": "@google-cloud/spannercg"}
INDEX = {"graphify": ("update", "."), "codegraph": ("init", "--local-only", "."),
         "spannercg": ("index", "--store-source")}
MAP_FOLDER = {"graphify": "graphify-out", "codegraph": ".codegraph", "spannercg": ".spannercg"}
QUERIES = {"graphify": ("affected", "query", "path", "explain"),
           "codegraph": ("callers", "impact", "explore", "node")}
HINTS = {
    "none": "",
    "graphify": 'A code map of this repo is built. Query it in Bash: `graphify affected "<symbol>" --depth 1` (callers), '
                '`graphify path "<A>" "<B>"`, `graphify explain "<symbol>"`, `graphify query "<question>" --budget 1500`.',
    "codegraph": "A code map of this repo is built. Query it in Bash: `codegraph callers <symbol>`, "
                 "`codegraph impact <symbol> --depth 1`, `codegraph node <symbol>`, `codegraph explore \"<A> <B>\"`.",
    "spannercg": "A code map of this repo is built. Query it with the spannercg_explore tool.",
}
ARMS = tuple(HINTS)
NAMES = {"none": "No map", "graphify": "graphify", "codegraph": "CodeGraph"}


class ToolError(Exception):
    pass


def run(argv, env=None, cwd=None, timeout=900):
    """(stdout, seconds, peak MB of its largest process). ToolError names the command only: output may hold
    measurements."""
    start = time.monotonic()
    with tempfile.TemporaryFile("w+") as out:
        try:
            p = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                                 start_new_session=True)
        except OSError as e:
            raise ToolError("%s: %s" % (argv[0], e.strerror))
        while True:
            pid, status, usage = os.wait4(p.pid, os.WNOHANG)
            if pid:
                p.returncode = os.waitstatus_to_exitcode(status)
                break
            if time.monotonic() - start > timeout:
                os.killpg(p.pid, 9)
                p.wait()
                raise ToolError("%s timed out after %d s" % (" ".join(map(os.path.basename, argv[:2])), timeout))
            time.sleep(0.02)
        out.seek(0)
        if p.returncode:
            raise ToolError("%s failed (exit %d)" % (" ".join(map(os.path.basename, argv[:2])), p.returncode))
        return out.read(), round(time.monotonic() - start, 1), round(usage.ru_maxrss / 1024)


def norm(item):
    item = re.sub(r"[`*\s]|\(\)", "", item).removeprefix("./")
    path, _, name = item.rpartition(":")
    return "%s:%s" % (path, name.rpartition(".")[2]) if path else item


def last_answer(text):
    """What the last ANSWER line lists; None without one."""
    found = re.findall(r"^\W*ANSWER\W*:(.*)$", text or "", re.M)
    return found[-1].strip(" *") if found else None


def grade(text, expect):
    """The last ANSWER line lists exactly the expected items, in any order."""
    answer = last_answer(text)
    return answer is not None and {norm(x) for x in answer.split(",") if norm(x)} == {norm(x) for x in expect}


class Bench:
    def __init__(self, work, spec):
        self.work, self.spec = work, spec
        self.home = os.path.join(work, "home")
        os.makedirs(self.home)

    def tool_env(self, arm, repo=None):
        """All a downloaded tool sees: a throwaway HOME, no key and no telemetry."""
        env = {"HOME": self.home, "PATH": "/usr/local/bin:/usr/bin:/bin", "GRAPHIFY_BACKEND": "none",
               "CODEGRAPH_TELEMETRY": "0", "SPANNERCG_TELEMETRY": "0", "DO_NOT_TRACK": "1",
               "CODEGRAPH_NO_DAEMON": "1", "SPANNERCG_NO_DAEMON": "1"}
        if arm == "spannercg" and repo:
            env["SPANNERCG_REGISTRY_REPO_ID"] = "bench/" + repo
        return env

    def real(self, arm):
        sub = ("bin",) if arm == "graphify" else ("node_modules", ".bin")
        return os.path.join(self.work, "tools", arm, *sub, arm)

    def install(self, arm):
        d = os.path.join(self.work, "tools", arm)
        os.makedirs(d)
        env = {k: v for k, v in os.environ.items() if not re.search("KEY|TOKEN|SECRET", k)}
        env["HOME"] = self.home
        if arm in NPM:
            argv = ["npm", "install", "--silent", "--no-audit", "--no-fund", "--ignore-scripts", "--prefix", d,
                    "%s@%s" % (NPM[arm], VERSIONS[arm])]
        else:
            env.update(UV_TOOL_DIR=os.path.join(d, "env"), UV_TOOL_BIN_DIR=os.path.join(d, "bin"),
                       UV_CACHE_DIR=os.path.join(d, "cache"))
            argv = ["uv", "tool", "install", "graphifyy==" + VERSIONS[arm]]
        seconds = run(argv, env)[1]
        shim = os.path.join(self.work, "bin", arm, arm)  # what the agent runs: claude's own env never reaches the tool
        os.makedirs(os.path.dirname(shim))
        with open(shim, "w") as f:
            f.write('#!/bin/sh\nexec env -i %s %s "$@"\n' % (
                " ".join("%s=%s" % kv for kv in self.tool_env(arm).items()), self.real(arm)))
        os.chmod(shim, 0o755)
        return seconds

    def clone(self, arm, repo):
        d = os.path.join(self.work, "src", arm, repo)
        r = self.spec["repos"][repo]
        run(["git", "clone", "-q", r["url"], d])
        run(["git", "-C", d, "checkout", "-q", "--detach", r["commit"]])
        with open(os.path.join(d, ".git", "info", "exclude"), "a") as f:
            f.write("".join("/%s/\n" % m for m in MAP_FOLDER.values()))
        return d

    def ask(self, arm, q):
        d = os.path.join(self.work, "src", arm, q["repo"])
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDECODE")}
        allowed, extra = ["Read", "Grep", "Glob"], []
        if arm in QUERIES:
            env["PATH"] = os.path.join(self.work, "bin", arm) + os.pathsep + env["PATH"]
            allowed += ["Bash(%s %s:*)" % (arm, c) for c in QUERIES[arm]]
        elif arm == "spannercg":
            allowed.append("mcp__spannercg__spannercg_explore")
            pairs = ["%s=%s" % kv for kv in self.tool_env(arm, q["repo"]).items()]
            server = {"command": "env", "args": ["-i", *pairs, self.real(arm), "serve", "--mcp"]}
            extra = ["--mcp-config", json.dumps({"mcpServers": {"spannercg": server}})]
        argv = ["claude", "-p", "--model", MODEL, "--output-format", "json", "--no-session-persistence",
                "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands", "--tools",
                "Read,Grep,Glob,Bash", "--allowedTools", ",".join(allowed), "--permission-mode", "dontAsk",
                "--max-turns", MAX_TURNS, "--max-budget-usd", MAX_USD, *extra]
        prompt = "\n\n".join(x for x in (
            q["ask"], "Ignore tests. Answer from the code in this folder.", HINTS[arm],
            "End with one line: ANSWER: <the items, comma-separated, nothing else>") if x)
        row = {"arm": arm, "repo": q["repo"], "id": q["id"]}
        try:
            p = subprocess.run(argv, input=prompt, cwd=d, env=env, capture_output=True, text=True, timeout=RUN_TIMEOUT)
            got = json.loads(p.stdout)
        except (subprocess.TimeoutExpired, ValueError) as e:
            raise ToolError("claude gave no result (%s)" % type(e).__name__)
        if got.get("api_error_status") or not got.get("usage"):
            raise ToolError("claude API error")
        u = got["usage"]
        tokens = {k: u[k] for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
                                    "output_tokens")}
        text = got.get("result")
        return dict(row, correct=grade(text, q["expect"]), answer=last_answer(text),
                    **tokens, total_tokens=sum(tokens.values()), cost_usd=round(got["total_cost_usd"], 4),
                    turns=got["num_turns"], seconds=round(got["duration_ms"] / 1000, 1))

    def start_omni(self):
        run(["docker", "volume", "create", OMNI_NAME])
        run(["docker", "run", "-d", "--name", OMNI_NAME, "--network", "host", "--cpus=4", "--memory=14g",
             "-v", OMNI_NAME + ":/spanner", OMNI_IMAGE, "start-single-server"])
        for _ in range(60):
            if "Spanner is ready" in run(["docker", "logs", OMNI_NAME])[0]:
                return
            time.sleep(2)
        raise ToolError("Spanner Omni was not ready after 120 s")

    def stop_omni(self):
        for argv in (["docker", "rm", "-f", OMNI_NAME], ["docker", "volume", "rm", OMNI_NAME]):
            try:
                run(argv)
            except ToolError as e:
                print("clean up by hand: %s" % e, file=sys.stderr)

    def arm(self, arm, say):
        """One arm's {install, index, rows}."""
        res = {"install": [], "index": [], "rows": []}
        if arm != "none":
            res["install"].append({"arm": arm, "version": VERSIONS[arm], "seconds": self.install(arm)})
        if arm == "spannercg":
            run([self.real(arm), "setup", "--backend", "omni"], self.tool_env(arm))
        for repo in self.spec["repos"]:
            d = self.clone(arm, repo)
            if arm != "none":
                _, seconds, peak = run([self.real(arm), *INDEX[arm]], self.tool_env(arm, repo), d)
                res["index"].append({"arm": arm, "repo": repo, "seconds": seconds, "peak_mb": peak})
        for q in self.spec["questions"]:
            row = self.ask(arm, q)
            res["rows"].append(row)
            say(row)
        return res


def omni_arm(bench):
    """The SpannerCG arm: its measurements go to the private file; returns the one line that may be published."""
    try:
        bench.start_omni()
        res = bench.arm("spannercg", lambda row: print("spannercg %s done" % row["id"], flush=True))
        res["server_peak_bytes"] = int(run(["docker", "exec", OMNI_NAME, "cat", "/sys/fs/cgroup/memory.peak"])[0])
        fd = os.open(os.path.join(bench.work, "private-spannercg.json"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(res, f, indent=1)
        return WITHHELD
    except ToolError as e:
        return "not run: %s" % e
    finally:
        bench.stop_omni()


def table(head, rows):
    return "\n".join("| %s |" % " | ".join(map(str, r)) for r in [head, ["---"] * len(head), *rows])


def summary_table(results):
    out = []
    for arm in dict.fromkeys(r["arm"] for r in results["rows"]):
        of = lambda part: [r for r in results[part] if r["arm"] == arm]
        rows, index = of("rows"), of("index")
        out.append([NAMES[arm], "%d of %d" % (sum(r["correct"] for r in rows), len(rows)),
                    "{:,}".format(sum(r["total_tokens"] for r in rows)),
                    "{:,}".format(sum(r["output_tokens"] for r in rows)),
                    "$%.2f" % sum(r["cost_usd"] for r in rows),
                    "%.1f s + %.1f s" % (sum(i["seconds"] for i in of("install")), sum(i["seconds"] for i in index))
                    if index else "none", "%d MB" % max(i["peak_mb"] for i in index) if index else "none"])
    return table(["Arm", "Correct", "All tokens", "Output tokens", "List price of the runs",
                  "Setup (install + index of all repos)", "Peak memory"], out)


def question_table(results):
    return table(["Question", "Arm", "Correct", "Input", "Cache write", "Cache read", "Output", "All tokens", "Turns",
                  "Seconds"],
                 [[r["id"], NAMES[r["arm"]], "yes" if r["correct"] else "no", r["input_tokens"],
                   r["cache_creation_input_tokens"], r["cache_read_input_tokens"], r["output_tokens"],
                   r["total_tokens"], r["turns"], r["seconds"]] for r in results["rows"]])


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", default=os.path.join(ROOT, "docs", "codemap-results.json"), help="the published raw rows")
    p.add_argument("--work", help="a new folder outside the repos (default: one under the temp folder)")
    p.add_argument("--questions", default=os.path.join(HERE, "codemap_questions.json"))
    p.add_argument("--arms", default=",".join(ARMS), help="comma-separated (default: %(default)s)")
    a = p.parse_args(argv)
    arms = a.arms.split(",")
    if not set(arms) <= set(ARMS):
        p.error("--arms: choose from %s" % ", ".join(ARMS))
    with open(a.questions) as f:
        spec = json.load(f)
    if a.work:
        os.makedirs(a.work, mode=0o700)
    bench = Bench(a.work or tempfile.mkdtemp(prefix="codemap-bench-"), spec)
    results = {"date": time.strftime("%Y-%m-%d"), "model": MODEL, "versions": {k: VERSIONS[k] for k in QUERIES},
               "commits": {n: r["commit"] for n, r in spec["repos"].items()}, "install": [], "index": [], "rows": []}
    for arm in arms:
        if arm == "spannercg":
            results["spannercg"] = omni_arm(bench)
            print("SpannerCG: " + results["spannercg"])
            continue
        res = bench.arm(arm, lambda r: print("%(arm)s %(id)s correct=%(correct)s tokens=%(total_tokens)d" % r,
                                             flush=True))
        for part, rows in res.items():
            results[part] += rows
    with open(a.out, "w") as f:
        json.dump(results, f, indent=1)
        f.write("\n")
    print(summary_table(results), question_table(results), sep="\n\n")
    for d in ("src", "tools", "bin"):
        shutil.rmtree(os.path.join(bench.work, d), ignore_errors=True)
    print("raw rows: %s; work folder: %s" % (a.out, bench.work))


if __name__ == "__main__":
    try:
        main()
    except ToolError as e:
        sys.exit("codemap_bench: %s" % e)
