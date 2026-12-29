"""Real claude processes: each in its own process group, prompt on stdin, JSON result in a log file."""
import itertools
import json
import os
import signal
import subprocess
import sys
import threading
import time

from opsctl import usage

PID_MAX = 2 ** 22  # Linux's highest pid_max
SLICE = "opsctl-agents.slice"
SCOPE = ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--slice=" + SLICE]


def _cmdline(pid):
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            return f.read().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        pass
    try:  # no /proc (macOS)
        return subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True,
                              timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _pid_ok(pid):
    return isinstance(pid, int) and not isinstance(pid, bool) and 1 < pid < PID_MAX


def _parent(pid):
    """The pid of the parent, 0 when it cannot be read."""
    try:
        with open("/proc/%d/stat" % pid, "rb") as f:
            return int(f.read().rpartition(b")")[2].split()[1])  # the name before it can hold spaces and ")"
    except OSError:
        pass
    try:  # no /proc (macOS)
        out = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True, timeout=10).stdout
        return int(out.strip() or 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def ancestors():
    """The pids above this process, the nearest first."""
    pid = os.getppid()
    while pid > 0:
        yield pid
        pid = _parent(pid)


def start_env(pid):
    """The environment pid was started with, which its children cannot change: {} when it cannot be read, None on a
    system without /proc."""
    if not os.path.isdir("/proc/self"):
        return None
    try:
        with open("/proc/%d/environ" % pid, "rb") as f:
            words = os.fsdecode(f.read()).split("\0")
    except OSError:
        return {}
    return dict(w.split("=", 1) for w in words if "=" in w)


def is_ours(pid, needle):
    """is_claude, and safe to signal: not this process or its group."""
    return _pid_ok(pid) and pid not in (os.getpid(), os.getpgrp()) and is_claude(pid, needle)


def is_claude(pid, needle):
    """pid is a live claude process whose command line names needle (a slug or session id). A recorded pid can be
    stale or reused after a reboot, so a bare kill(pid, 0) is not enough."""
    if not _pid_ok(pid):
        return False
    try:
        os.kill(pid, 0)
    except (OSError, OverflowError):  # gone, not ours, or out of range
        return False
    words = _cmdline(pid).split()
    return any("claude" in w for w in words) and bool(needle) and str(needle) in words


class ProcHandle:
    def __init__(self, popen, out_path, memory_max=None):
        """memory_max: the MemoryMax in bytes the process runs under, None without one."""
        self.popen, self.out_path, self.pid, self.memory_max = popen, out_path, popen.pid, memory_max
        self.reaper = None

    def poll(self):
        return self.popen.poll()

    def result(self):
        """(result text, session id) from the last result line of claude's stream-json output (or a whole-file
        --output-format json object), or ("", None)."""
        try:
            with open(self.out_path) as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = None
        if not isinstance(d, dict):
            _, d = usage.read_stream(self.out_path)
        if not isinstance(d, dict):
            return "", None
        return str(d.get("result") or ""), d.get("session_id")

    def rate_limit(self):
        """The last rate_limit_info claude printed, or None."""
        return usage.read_stream(self.out_path)[0]

    def memory_note(self):
        """What to say when the ended process was likely killed for its memory use: a SIGKILL (137 from a shell) that
        kill() did not send, under a memory limit. Else None. Nothing proves that the limit was the cause."""
        if not self.memory_max or self.reaper is not None or self.poll() not in (-signal.SIGKILL, 128 + signal.SIGKILL):
            return None
        return ("killed (SIGKILL): likely over its memory limit of %.1f GB (setting agent_memory_max_pct)"
                % (self.memory_max / 2 ** 30))

    def kill(self, grace=10):
        """SIGTERM the process group now; SIGKILL it after grace seconds if it is still there. Never blocks, and
        repeat calls start no second timer."""
        try:
            os.killpg(self.pid, signal.SIGTERM)
        except OSError:
            pass
        if self.reaper is None:
            self.reaper = threading.Timer(grace, self._sigkill)
            self.reaper.daemon = True
            self.reaper.start()

    def _sigkill(self):
        try:
            os.killpg(self.pid, signal.SIGKILL)
        except OSError:
            pass


def _run(argv, env):
    """None when argv exits 0, else why it failed."""
    try:
        p = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    return None if p.returncode == 0 else (p.stderr.strip() or "exit %d" % p.returncode)


class ProcLauncher:
    def __init__(self, log_dir, prefix="", limits=None, scope=True, log=None):
        """prefix keeps another launcher's logs in the same dir apart (the console's), since both count from 1.
        limits (settings.limits()): every agent gets OPSCTL_CHECK_JOBS and the build tools' job caps, and with scope
        runs in a systemd user scope under opsctl-agents.slice with MemoryMax/CPUQuota. When systemd-run --user does
        not work (probed once), agents start plainly and log says so once."""
        self.log_dir, self.prefix, self.limits, self.log = log_dir, prefix, limits, log or (
            lambda m: sys.stderr.write("opsctl: %s\n" % m))
        self.scoped = None if limits and scope else False
        self.seq = itertools.count(1)

    def _probe(self, env):
        """True when a systemd user scope starts here; then caps the slice all agents share."""
        lim = self.limits
        why = _run(SCOPE + ["--", "true"], env)
        if why is not None:
            self.log("systemd-run --user failed (%s): agents start without RAM/CPU limits" % why)
            return False
        why = _run(["systemctl", "--user", "set-property", "--runtime", SLICE, "MemoryMax=%d" % lim["slice_memory_max_bytes"],
                    "CPUQuota=%d%%" % lim["slice_cpu_quota_pct"]], env)
        if why is not None:
            self.log("%s limits not set: %s" % (SLICE, why))
        return True

    def launch(self, cmd, env):
        argv = cmd.argv
        if self.limits:
            n = str(self.limits["check_jobs"])
            env = dict(env, OPSCTL_CHECK_JOBS=n, MAKEFLAGS="-j" + n, CARGO_BUILD_JOBS=n, UV_CONCURRENT_BUILDS=n)
            if self.scoped is None:
                self.scoped = self._probe(env)
            if self.scoped:
                argv = SCOPE + ["-p", "MemoryMax=%d" % self.limits["memory_max_bytes"],
                                "-p", "CPUQuota=%d%%" % self.limits["cpu_quota_pct"], "--"] + list(argv)
        os.makedirs(self.log_dir, mode=0o700, exist_ok=True)
        base = os.path.join(self.log_dir, "%s%d-%d" % (self.prefix, int(time.time()), next(self.seq)))
        out, err = open(base + ".json", "w"), open(base + ".err", "w")
        try:
            p = subprocess.Popen(argv, cwd=cmd.cwd, env=env, stdin=subprocess.PIPE, stdout=out, stderr=err,
                                 start_new_session=True, text=True)
        finally:
            out.close()
            err.close()
        try:
            p.stdin.write(cmd.stdin)
        except BrokenPipeError:
            pass
        finally:
            try:
                p.stdin.close()
            except BrokenPipeError:
                pass
        return ProcHandle(p, base + ".json", self.limits["memory_max_bytes"] if self.scoped else None)
