"""Real claude processes: each in its own process group, prompt on stdin, JSON result in a log file."""
import itertools
import json
import os
import signal
import subprocess
import time


class ProcHandle:
    def __init__(self, popen, out_path):
        self.popen, self.out_path, self.pid = popen, out_path, popen.pid

    def poll(self):
        return self.popen.poll()

    def result(self):
        """(result text, session id) from claude's --output-format json, or ("", None)."""
        try:
            with open(self.out_path) as f:
                d = json.load(f)
        except (OSError, ValueError):
            return "", None
        if not isinstance(d, dict):
            return "", None
        return str(d.get("result") or ""), d.get("session_id")

    def kill(self):
        try:
            os.killpg(self.pid, signal.SIGTERM)
        except OSError:
            pass


class ProcLauncher:
    def __init__(self, log_dir):
        self.log_dir = log_dir
        self.seq = itertools.count(1)

    def launch(self, cmd, env):
        os.makedirs(self.log_dir, mode=0o700, exist_ok=True)
        base = os.path.join(self.log_dir, "%d-%d" % (int(time.time()), next(self.seq)))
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
