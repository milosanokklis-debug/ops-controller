"""plugins/kit-core/scripts/orchestrator-guard.py run as the PreToolUse hook: event JSON on stdin (F9)."""
import json
import os
import resource
import shlex
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARD = os.path.join(ROOT, "plugins", "kit-core", "scripts", "orchestrator-guard.py")
CPU_LIMIT = 5.0
REFERENCE_LOOP = "sum(i * i % 7 for i in range(10_000_000))"
# CPU seconds of REFERENCE_LOOP on an unslowed core of the owner's i7-8700: the lowest of 148 runs (load 13).
NOMINAL = 0.88


def child_cpu(run):
    """(what `run` returned, the CPU seconds of the child processes it waited for): waiting for a core costs none."""
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    result = run()
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    return result, after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime


def reference_cpu():
    return child_cpu(lambda: subprocess.run([sys.executable, "-c", REFERENCE_LOOP], check=True, timeout=60))[1]


def cpu_limit(cpu, reference=reference_cpu):
    """A busy or shared core also costs more CPU time: up to 4x the limit, by how much slower the reference loop runs."""
    if cpu <= CPU_LIMIT:
        return CPU_LIMIT
    return CPU_LIMIT * min(4, max(1, reference() / NOMINAL))


def run_guard(event, home, cwd=None, **extra_env):
    """Run the guard with `event` on stdin, HOME and the state dir in `home`, from `cwd` (default: home)."""
    cwd = cwd or home
    event = dict(event)
    event.setdefault("cwd", cwd)
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "AGENT_KIT_ALLOW_WAITS", "ORCH_GUARD_TEST_CRASH")}
    env.update(HOME=home, XDG_STATE_HOME=os.path.join(home, ".local", "state"), **extra_env)
    return subprocess.run([sys.executable, GUARD], input=json.dumps(event), cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=60)


def bash(cmd, agent=""):
    return {"tool_name": "Bash", "tool_input": {"command": cmd}, "agent_type": agent, "session_id": "s1"}


class GuardCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.realpath(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def guard(self, event, cwd=None, **extra_env):
        return run_guard(event, self.home, cwd, **extra_env)

    def quick_guard(self, event, cwd=None):
        r, cpu = child_cpu(lambda: self.guard(event, cwd))
        limit = cpu_limit(cpu)
        self.assertLess(cpu, limit, f"guard CPU seconds, limit factor {limit / CPU_LIMIT:.2f}")
        return r

    def decision(self, r):
        if not r.stdout.strip():
            return None
        return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"]

    def assertDenied(self, r, text=""):
        """Exit 2, the reason on stderr (what Claude Code reads on exit 2), and the JSON deny still on stdout."""
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(self.decision(r), "deny", r.stdout + r.stderr)
        reason = json.loads(r.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn(reason, r.stderr)
        self.assertIn(text, r.stderr)

    def assertAllowed(self, r):
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)


class CpuLimit(unittest.TestCase):
    def test_a_slowed_device_gets_a_longer_limit(self):
        self.assertLess(12, cpu_limit(12, lambda: 3 * NOMINAL))

    def test_slow_code_fails_on_a_device_at_nominal_speed(self):
        self.assertGreater(12, cpu_limit(12, lambda: NOMINAL))

    def test_the_limit_is_capped(self):
        self.assertGreater(25, cpu_limit(25, lambda: 10 * NOMINAL))


class Baseline(GuardCase):
    def test_orchestrator_write_denied(self):
        r = self.guard({"tool_name": "Write", "agent_type": "orchestrator",
                        "tool_input": {"file_path": os.path.join(self.home, "f.txt"), "content": "x"}})
        self.assertEqual(self.decision(r), "deny", r.stdout + r.stderr)

    def test_orchestrator_sed_in_place_denied(self):
        r = self.guard(bash("sed -i s/a/b/ f", "orchestrator"))
        self.assertEqual(self.decision(r), "deny", r.stdout + r.stderr)

    def test_force_push_denied_for_any_agent(self):
        r = self.guard(bash("git push --force origin x"))
        self.assertEqual(self.decision(r), "deny", r.stdout + r.stderr)

    def test_orchestrator_echo_allowed(self):
        self.assertAllowed(self.guard(bash("echo hi", "orchestrator")))


class DenyReachesClaudeCode(GuardCase):
    def test_deny_reason_on_stderr_with_exit_2(self):
        r = self.guard({"tool_name": "Write", "agent_type": "orchestrator",
                        "tool_input": {"file_path": os.path.join(self.home, "f.txt"), "content": "x"}})
        self.assertDenied(r, "The orchestrator doesn't change files itself (blocked: Write)")

    def test_push_deny_reason_on_stderr_with_exit_2(self):
        self.assertDenied(self.guard(bash("git push --force origin x")), "a force-push")


class SessionWithoutAnAgent(GuardCase):
    """A role started from opsctl/roles.json has no --agent, so its events carry an empty agent_type."""

    def setUp(self):
        super().setUp()
        main = os.path.join(self.home, "app")
        self.work = os.path.join(self.home, ".wt", "j1")
        for cmd in (["init", "-q", "-b", "main", main],
                    ["-C", main, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"],
                    ["-C", main, "worktree", "add", "-q", "-b", "ops/j1", self.work]):
            subprocess.run(["git"] + cmd, check=True, capture_output=True)

    def event(self, tool, mode, **tool_input):
        return {"tool_name": tool, "agent_type": "", "permission_mode": mode, "session_id": "s1", "tool_input": tool_input}

    def test_it_may_edit_but_not_push_to_main_or_read_secrets(self):
        keys = os.path.join(self.home, ".config", "ops", "secrets" + ".env")
        for mode in ("bypassPermissions", "dontAsk"):
            with self.subTest(mode):
                self.assertDenied(self.guard(self.event("Bash", mode, command="git push origin main"), self.work))
                self.assertDenied(self.guard(self.event("Bash", mode, command="cat " + keys), self.work))
                self.assertDenied(self.guard(self.event("Read", mode, file_path=keys), self.work))
                self.assertDenied(self.guard(self.event("Read", mode, file_path=os.path.join(self.work, "server.pem")), self.work))
                self.assertAllowed(self.guard(self.event("Edit", mode, file_path=os.path.join(self.work, "a.py"),
                                                         old_string="a", new_string="b"), self.work))


class OrchestratorBashWrites(GuardCase):
    DENIED = [
        "echo hi >&out.txt",
        "echo hi >& out.txt",
        "gsed -i s/a/b/ f",
        "gperl -pi -e s/a/b/ f",
        "sed sed\r\nx -i f",
        "echo perl perl\x0c\nx -i f",
        "sed sed \u2028\n\n-i f",
        'bash -c "echo x > f"',
        "sh -c 'sed -i s/a/b/ f'",
        '$SHELL -c "echo x > f"',
        "cat <<'EOF' | sh\necho x > f\nEOF",
        "bash <<EOF\necho x > f\nEOF",
        "echo 'echo x > f' | bash",
        'bash <<< "echo x > f"',
        'echo "echo x > f" | sudo bash',
        'echo "echo x > f" |& sh',
        'echo "echo x > f" | bash -s arg',
        "sh<<EOF\necho x>f\nEOF",
        "sh -c '\"$@\"' sh sh -c 'echo x > f'",
        "echo 'echo x > f' | \"bash\"",
        "sudo -u a bash <<EOF\necho x > f\nEOF",
        "nice -n 5 bash <<EOF\necho x > f\nEOF",
        "timeout 5 bash <<EOF\necho x > f\nEOF",
        "sudo -u ${USER} bash <<EOF\necho x > f\nEOF",
        "cat <<E |{ bash; }\necho x > f\nE",
        "sudo -u {x} bash <<E\necho x > f\nE",
        "sudo -u a!b bash <<E\necho x > f\nE",
    ]
    ALLOWED = [
        "echo hi >&2",
        "echo hi 2>&1",
        "echo hi > /dev/null",
        'bash -c "echo x"',
        "cat <<'EOF' | grep x\necho x > f\nEOF",
        "git log --oneline | head -5",
        "sha256sum f | cut -c1-8",
        "bash scripts/verify.sh",
        'echo "a > b" | bash scripts/x.sh',
        "bash scripts/x.sh <<EOF\nfoo > bar\nEOF",
        'echo "a > b" | sh -c cat',
        "sudo -u a bash scripts/x.sh <<EOF\nfoo > bar\nEOF",
        "timeout 5 bash scripts/verify.sh",
    ]

    def test_writes_denied(self):
        for cmd in self.DENIED:
            with self.subTest(cmd=cmd):
                self.assertDenied(self.guard(bash(cmd, "orchestrator")), "The orchestrator doesn't change files itself")

    def test_harmless_still_allowed(self):
        for cmd in self.ALLOWED:
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.guard(bash(cmd, "orchestrator")))


class PushPolicy(GuardCase):
    DENIED = [
        '$SHELL -c "git push --force origin x"',
        "bash -s <<<'git push -f origin x'",
        'sh <<<"git push --mirror origin"',
        "cat <<<'git push -f origin x' | sh",
        "bash 0<<<'git push -f origin x'",
        "bash<<<'git push -f origin x'",
        "bash -s<<<'git push -f origin x'",
        "bash 2>&1 <<<'git push -f origin x'",
        "bash >/dev/null <<<'git push -f origin x'",
        "echo git push -f origin x | bash 2>&1",
        "cat <<EOF | bash 2> /dev/null\ngit push -f origin x\nEOF",
        "<<<'git push -f origin x' bash",
        "echo 'git push -f origin main <<<x' | sh",
        "echo 'git push --mirror origin 0<<<x' | bash -s",
        "bash>f<<<'git push -f origin x'",
        "echo 'git push -f origin x' | bash>/dev/null",
        "bash >| f <<<'git push -f origin x'",
        "bash >&f <<<'git push -f origin x'",
        "bash {fd}>f <<<'git push -f origin x'",
        "2>/dev/null bash <<<'git push -f origin x'",
        "echo 'git push -f origin x' | 2>&1 bash",
        "<<<'git push -f origin x' 2>&1 bash",
        "< /dev/stdin bash <<<'git push -f origin x'",
        "echo 'git push -f origin x' | bash &>/dev/null",
        "bash <<<'git push -f origin x' /dev/stdin",
        "echo 'git push -f origin x' | bash /dev/fd/0",
        "cat <<EOF | sh /proc/self/fd/0\ngit push -f origin x\nEOF",
        "bash <<<'ok' <<<'git push -f origin x'",
        "bash<<<'ok'<<<'git push -f origin x'",
        "bash >a\\ b <<<'git push -f origin x'",
        "echo 'git push -f origin x' | bash 2>a\\ b",
        "bash <<<git\\ push\\ -f\\ origin\\ x",
        "echo 'git push -f origin x' | bash \\\n 2>&1",
        "echo 'git push -f origin x' | bash -o pipefail",
        "bash +x <<<'git push -f origin x'",
        "bash --rcfile f <<<'git push -f origin x'",
        "bash /dev//stdin <<<'git push -f origin x'",
        "bash /proc/$$/fd/0 <<<'git push -f origin x'",
        "bash /dev/stdin arg <<<'git push -f origin x'",
        "if true; then bash <<<'git push -f origin x'; fi",
        "bash -euo pipefail <<<'git push -f origin x'",
        "echo 'git push -f origin x' | bash -eo pipefail",
        "bash +o posix <<<'git push -f origin x'",
        "bash -o pipefail -s x <<<'git push -f origin x'",
        "echo 'git push -f origin x' | \\bash",
        "b\\ash <<<'git push -f origin x'",
        "echo 'git push -f origin x' | bash -oe pipefail",
        "ba''sh <<<'git push -f origin x'",
        'echo "git push -f origin x" | ba""sh',
        "b''a''sh <<<'git push -f origin x'",
        "ba''s''h <<<'git push -f origin x'",
        "''''bash <<<'git push -f origin x'",
        '""\\bash <<<"git push -f origin x"',
        "$'bash' <<<'git push -f origin x'",
        "ba$''sh <<<'git push -f origin x'",
        "echo 'git push -f origin x' | $'sh'",
        "$'\\x62ash' <<<'git push -f origin x'",
        "$'\\u62'ash <<<'git push -f origin x'",
        '$"bash" <<<"git push -f origin x"',
        "source /dev/stdin <<<'git push -f origin x'",
        "echo 'git push -f origin x' | . /dev/stdin",
        "/usr/bin/env bash <<<'git push -f origin x'",
        "/usr/bin/sudo bash <<<'git push -f origin x'",
        "echo 'git push -f origin x' | /usr/bin/timeout 5 bash",
        "echo 'git push -f origin x' | bash -Oo extglob pipefail",
        '${SHELL} -c "git push --force origin x"',
        "git push --mirr origin",
        "git push --delet origin x",
        "git push --forc origin x",
        "git push --force-w origin x",
        "git push --pru origin x",
        "git push --al origin",
        "git push origin 'refs/heads/*:refs/heads/*'",
        "git push origin 'feat*'",
        "cat <<'EOF' | bash\ngit push --force origin x\nEOF",
        "bash <<EOF\ngit push origin main\nEOF",
        "echo 'git push --force origin x' | sh",
        "echo 'git push --force origin x' | \"$SHELL\"",
        "bash x.sh eval 'git push --force origin x'",
        '$SHELL -c "git push origin feature-x"',
        "$SHELL x.sh; git push origin feature-x",
        "SHELL=cd; $SHELL /tmp && git push origin feature-x",
        "$SHELL -c true; git push origin feature-x",
        "echo git push -f origin x | bash",
        "echo git push --force origin x | sh",
        "echo git push origin main | bash",
        "printf '%s ' git push -f origin x | bash",
        "sudo -u a bash <<EOF\ngit push -f origin x\nEOF",
        "nice -n 5 bash <<EOF\ngit push -f origin x\nEOF",
        "timeout 5 bash <<EOF\ngit push -f origin x\nEOF",
        "echo 'git push -f origin x' | timeout 5 bash",
        "git push -qd origin x",
        "git push -dq origin x",
        "echo 'echo a' 'git push -f origin x' | bash",
        "'git push -f origin x' | bash",
        "echo git push -f origin x | ionice bash",
        "echo git push -f origin x | doas bash",
        "echo git push -f origin x | setsid bash",
        "echo git push -f origin x | { bash; }",
        "echo git push -f origin x |{ bash; }",
        "cat <<E |{ bash; }\ngit push -f origin x\nE",
        "sudo -u {x} bash <<E\ngit push -f origin x\nE",
        "echo git push -f origin x | env X=a!b sh",
        "echo git push -f origin x | env -u !a sh",
        "sh -c 'true' sh -c 'git push --force origin x'",
        "sh -c true eval 'git push --force origin x'",
    ]
    ALLOWED = [
        "git push origin feature-x",
        "git push -u origin feature-x",
        "git push --dry-run origin feature-x",
        "git push --pro origin feature-x",
        "git push --follow-tags origin feature-x",
        "git push -- origin feature-x",
        "cat <<'EOF' | bash\ngit push origin feature-x\nEOF",
        "cat <<'EOF' | grep push\ngit push --force origin x\nEOF",
        "echo git push origin feature-x | bash",
        "bash -s <<<'git push origin feature-x'",
        "cat <<<'git push -f origin x'",
        "bash 2>/dev/null scripts/verify.sh",
        "bash scripts/x.sh 2>&1 <<<'git push -f origin x'",
        "bash -o pipefail scripts/x.sh",
        "bash -euo pipefail scripts/x.sh",
        "source scripts/x.sh <<<'git push -f origin x'",
        "printf $'a\\tb\\n' | grep a",
        "bash <<<'" + "echo hi; " * 7000 + "'",
        "timeout 5 bash scripts/verify.sh",
    ]

    def test_denied_for_every_agent(self):
        for agent in ("", "coder"):
            for cmd in self.DENIED:
                with self.subTest(cmd=cmd, agent=agent):
                    self.assertDenied(self.guard(bash(cmd, agent)), "Push policy for every agent")

    def test_long_wrapper_chains_are_checked_quickly(self):
        for cmd in ("sudo " + "-n 5 " * 40 + "echo x", "sudo " + "-u env " * 40 + "bash x", "env " + "A=1 " * 200 + "true"):
            with self.subTest(cmd=cmd[:20]):
                self.assertAllowed(self.quick_guard(bash(cmd, "orchestrator")))

    def test_long_code_string_chains_are_checked_quickly(self):
        """Decided in seconds: a hook that runs into Claude Code's timeout lets the call through."""
        for cmd in ("sh -" + "1" * 80000 + " x; echo 'git push -f origin main' | sh", "echo x | bash -" + "o" * 100000, "echo x | bash -" + "oe" * 50000 + " a", "eval " * 200 + "true", "sh " * 200 + "-c true", "eval sh -c true " * 100, "eval " * 2000 + "true", "sh " * 5000 + "-c true",
                    "".join(f"{'eval ' * 32}true{i}; " for i in range(100))):
            with self.subTest(cmd=cmd[:20]):
                r = self.quick_guard(bash(cmd, "orchestrator"))
                self.assertIn(r.returncode, (0, 2), r.stderr[-500:])

    def test_nested_piped_shells_are_checked_quickly(self):
        """Each level of `echo '...' | sh` holds the next: walking it again per level must not multiply the work."""
        cmd = " ; ".join(["echo a b c d"] * 12000)
        for _ in range(4):
            cmd = "echo " + shlex.quote(cmd + " | sh") + " | sh"
        r = self.quick_guard(bash(cmd + " ; echo x > out.txt", "orchestrator"))
        self.assertEqual(r.returncode, 2, r.stderr[-500:])

    def test_push_hidden_past_the_nested_code_budget_denied(self):
        cmd = "echo a b c d ; " * 6000 + "git push -f origin x"
        for _ in range(4):
            cmd = "echo " + shlex.quote(cmd + " | sh") + " | sh"
        for agent in ("", "orchestrator"):
            with self.subTest(agent=agent):
                self.assertDenied(self.guard(bash(cmd, agent)), "more nested shell code")

    def test_long_separator_runs_are_checked_quickly(self):
        for unit in ("x=;", "|", "a/;", "sh -x;", "&", "\n", "{", "{a,b}", "{ sudo ", "{ x=1 ", "{ sudo /a/", "x=1 !{ ", "x=1 -s !{ ", "env a!{ ", "x=1 a! ", "env !a ", '\\" ', '\\"&eval &', "gsed ", "gperl ", "sed ", "1", "{a", "2>&1 ", "<<<", "sh 2>"):
            for agent in ("", "orchestrator"):
                with self.subTest(unit=unit, agent=agent):
                    r = self.quick_guard(bash(unit * 30000 + "echo hi", agent))
                    self.assertIn(r.returncode, (0, 2), r.stderr[-500:])

    def test_short_eval_chain_still_allowed(self):
        self.assertAllowed(self.guard(bash("eval " * 30 + "true")))

    def test_push_option_value_is_not_a_delete(self):
        self.assertDenied(self.guard(bash("git push -od origin main")), "a direct push to main")

    def test_ordinary_push_still_allowed(self):
        for cmd in self.ALLOWED:
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.guard(bash(cmd)))


class OwnerSecretsFile(GuardCase):
    def test_eval_after_a_script_shell_is_checked(self):
        r = self.guard(bash("bash x.sh eval 'cd ~/.config/ops && cat secrets.env'"))
        self.assertDenied(r, "The owner's secrets file")

    def test_every_code_string_in_a_command_is_checked(self):
        for cmd in ("sh -c '\"$@\"' sh sh -c 'cd ~/.config && cat op?/se*'", "sh -c '\"$@\"' sh sh -c 'cd ~/.config; cd o*; cat *'",
                    "eval eval eval eval eval 'cd ~/.config; cat op?/se*'"):
            with self.subTest(cmd=cmd):
                self.assertDenied(self.guard(bash(cmd)), "The owner's secrets file")

    def test_unrelated_eval_allowed(self):
        self.assertAllowed(self.guard(bash("bash x.sh eval 'cat README.md'")))


class SecretFiles(GuardCase):
    BRACES = "{a,b}" * 1500

    def nogo(self, cmd):
        event = bash(cmd)
        event["permission_mode"] = "bypassPermissions"
        return event

    def test_env_globs_denied(self):
        open(os.path.join(self.home, ".env"), "w").close()
        for cmd in ("cat .en?", "cat .e*", "cat .env*", "cat .[e]nv", "cat .e*.local", "cat .e{nv,x}", "cat .env{,.x}"):
            with self.subTest(cmd=cmd):
                self.assertDenied(self.guard(self.nogo(cmd)), "Hard no-go")

    def test_literal_brace_name_denied(self):
        for name in (".env.{example,sample}", ".env.{,}"):
            with self.subTest(name=name):
                event = {"tool_name": "Read", "tool_input": {"file_path": os.path.join(self.home, name)}, "agent_type": "",
                         "permission_mode": "bypassPermissions"}
                self.assertDenied(self.guard(event), "Hard no-go")

    def test_grep_tool_env_glob_denied(self):
        with tempfile.TemporaryDirectory() as work:   # not HOME: a Grep over HOME hits the owner-secrets rule first
            r = self.guard({"tool_name": "Grep", "agent_type": "", "permission_mode": "bypassPermissions",
                            "tool_input": {"pattern": "KEY", "glob": ".e*"}}, cwd=work)
        self.assertDenied(r, "searching secret files")

    def test_long_dot_glob_is_checked_quickly(self):
        for glob in ("{" + ".[a" * 36000 + ",.env}", "." + "[" * 20000):
            with self.subTest(glob=glob[:8]), tempfile.TemporaryDirectory() as work:
                r = self.quick_guard({"tool_name": "Grep", "agent_type": "", "permission_mode": "bypassPermissions",
                                      "tool_input": {"pattern": "KEY", "glob": glob}}, cwd=work)
                self.assertDenied(r, "searching secret files")

    def test_unclosed_brace_path_is_checked_quickly(self):
        with tempfile.TemporaryDirectory() as work:
            for tool, key, value in (("Read", "file_path", os.path.join(work, "{" + "," * 100000, "..", ".env")),
                                     ("Grep", "glob", "{" + "," * 100000 + "/.e*")):
                with self.subTest(tool=tool):
                    event = {"tool_name": tool, "agent_type": "", "permission_mode": "bypassPermissions",
                             "tool_input": {key: value, "pattern": "KEY"}}
                    r = self.quick_guard(event, cwd=work)
                    self.assertEqual(r.returncode, 2)

    def test_many_brace_words_stay_in_bounded_memory(self):
        """Run under a 1 GB address-space cap: building every word of `{,,,...}` before the 64-word limit needs ~20 GB."""
        capped = ("import resource, runpy, sys\n"
                  "resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))\n"
                  "runpy.run_path(sys.argv[1], run_name='__main__')\n")
        with tempfile.TemporaryDirectory() as work:
            for tool, key, value in (("Read", "file_path", work + "/" + "./" * 100000 + "{" + "," * 100000 + "}"),
                                     ("Grep", "glob", "{" + "," * 100000 + "}" + "*" * 100000 + ".env")):
                with self.subTest(tool=tool):
                    event = {"tool_name": tool, "agent_type": "", "permission_mode": "bypassPermissions", "cwd": work,
                             "tool_input": {key: value, "pattern": "KEY"}}
                    r = subprocess.run([sys.executable, "-c", capped, GUARD], input=json.dumps(event), cwd=work,
                                       env=dict(os.environ, HOME=self.home), capture_output=True, text=True, timeout=60)
                    self.assertEqual(r.returncode, 0, r.stderr[-300:])

    def test_harmless_still_allowed(self):
        with tempfile.TemporaryDirectory() as work:   # not HOME: a bare * in HOME reaches ~/.config/ops (owner-secrets rule)
            open(os.path.join(work, ".env"), "w").close()
            for cmd in ("cat README.md", "cat .gi*", "ls *.md", "cat .env.example", "ls *", "ls *.*", "cat *.l*", "ls *v",
                        "cat {README,CHANGES}.md"):
                with self.subTest(cmd=cmd):
                    self.assertAllowed(self.guard(self.nogo(cmd), cwd=work))

    def test_brace_explosion_naming_the_secrets_file_denied(self):
        r = self.guard(bash("cat " + self.BRACES + " .config/ops/secrets.env"))
        self.assertDenied(r, "The owner's secrets file")

    def test_brace_explosion_never_crashes(self):
        for event in (bash("echo " + self.BRACES), bash("echo " + self.BRACES, "orchestrator"), self.nogo("echo " + self.BRACES)):
            with self.subTest(agent=event["agent_type"], mode=event.get("permission_mode")):
                r = self.guard(event)
                self.assertIn(r.returncode, (0, 2), r.stderr[-500:])
                self.assertNotIn("Traceback", r.stderr)


class CrashFailsClosed(GuardCase):
    GUARDED = [
        bash("echo hi"),
        bash("git push origin feature-x"),
        {"tool_name": "Monitor", "tool_input": {"command": "true"}, "agent_type": ""},
        {"tool_name": "Edit", "tool_input": {"file_path": "/tmp/x", "old_string": "a", "new_string": "b"}, "agent_type": ""},
        {"tool_name": "Write", "tool_input": {"file_path": "/tmp/x", "content": "a"}, "agent_type": ""},
        {"tool_name": "Agent", "tool_input": {"subagent_type": "Explore", "prompt": "x"}, "agent_type": ""},
        {"tool_name": "Task", "tool_input": {"subagent_type": "Explore", "prompt": "x"}, "agent_type": ""},
    ]

    def test_natural_crash_on_a_guarded_tool_denied(self):
        r = self.guard({"tool_name": "Agent", "agent_type": "supervisor", "tool_input": {"subagent_type": ["x"]}})
        self.assertDenied(r, "The guard failed while checking this Agent call (TypeError)")

    def test_crash_on_every_guarded_tool_denied(self):
        for event in self.GUARDED:
            with self.subTest(tool=event["tool_name"], cmd=event["tool_input"].get("command")):
                r = self.guard(event, ORCH_GUARD_TEST_CRASH="1")
                self.assertDenied(r, f"The guard failed while checking this {event['tool_name']} call")

    def test_crash_on_an_unguarded_tool_still_exits_1(self):
        """The crash is injected in a wrapper (os.path.realpath raises), not through the guard's test hook."""
        inject = ("import os, runpy, sys\n"
                  "def boom(*a, **k): raise RuntimeError('injected crash')\n"
                  "os.path.realpath = boom\n"
                  "runpy.run_path(sys.argv[1], run_name='__main__')\n")
        env = {k: v for k, v in os.environ.items() if k != "ORCH_GUARD_TEST_CRASH"}
        env["HOME"] = self.home
        for tool in ("Read", "Grep", "Glob"):
            with self.subTest(tool=tool):
                event = {"tool_name": tool, "tool_input": {"file_path": "/tmp/x", "path": "/tmp", "pattern": "x"},
                         "agent_type": "", "cwd": self.home}
                r = subprocess.run([sys.executable, "-c", inject, GUARD], input=json.dumps(event), cwd=self.home, env=env,
                                   capture_output=True, text=True, timeout=60)
                self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)
                self.assertIn("injected crash", r.stderr)

    def test_test_hook_never_skips_the_secret_checks_of_unguarded_tools(self):
        with tempfile.TemporaryDirectory() as work:
            env_file = os.path.join(work, ".env")
            open(env_file, "w").close()
            for event in ({"tool_name": "Read", "tool_input": {"file_path": env_file}},
                          {"tool_name": "Grep", "tool_input": {"pattern": "KEY", "glob": ".e*"}}):
                event.update(agent_type="", permission_mode="bypassPermissions")
                with self.subTest(tool=event["tool_name"]):
                    self.assertDenied(self.guard(event, cwd=work, ORCH_GUARD_TEST_CRASH="1"), "Hard no-go")

    def test_no_crash_without_the_test_hook(self):
        self.assertAllowed(self.guard(bash("echo hi")))
        self.assertAllowed(self.guard({"tool_name": "Read", "tool_input": {"file_path": "/tmp/x"}, "agent_type": ""}))


if __name__ == "__main__":
    unittest.main()
