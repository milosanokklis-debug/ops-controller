"""Real claude processes: each in its own process group, prompt on stdin, JSON result in a log file."""
import itertools
import json
import os
import signal
import subprocess
import time

from opsctl import usage

PID_MAX = 2 ** 22  # Linux's highest pid_max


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


def is_ours(pid, needle):
    """pid is a live claude process whose command line names needle (a slug or session id). A recorded pid can be
    stale or reused after a reboot, so a bare kill(pid, 0) is not enough."""
    if not _pid_ok(pid) or pid == os.getpid() or pid == os.getpgrp():
        return False
    try:
        os.kill(pid, 0)
    except (OSError, OverflowError):  # gone, not ours, or out of range
        return False
    words = _cmdline(pid).split()
    return any("claude" in w for w in words) and bool(needle) and str(needle) in words


class ProcHandle:
    def __init__(self, popen, out_path):
        self.popen, self.out_path, self.pid = popen, out_path, popen.pid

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

    def kill(self):
        try:
            os.killpg(self.pid, signal.SIGTERM)
        except OSError:
            pass


class ProcLauncher:
    def __init__(self, log_dir, prefix=""):
        """prefix keeps another launcher's logs in the same dir apart (the console's), since both count from 1."""
        self.log_dir, self.prefix = log_dir, prefix
        self.seq = itertools.count(1)

    def launch(self, cmd, env):
        os.makedirs(self.log_dir, mode=0o700, exist_ok=True)
        base = os.path.join(self.log_dir, "%s%d-%d" % (self.prefix, int(time.time()), next(self.seq)))
        out, err = open(base + ".json", "w"), open(base + ".err", "w")
        try:
            p = subprocess.Popen(cmd.argv, cwd=cmd.cwd, env=env, stdin=subprocess.PIPE, stdout=out, stderr=err,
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
        return ProcHandle(p, base + ".json")
