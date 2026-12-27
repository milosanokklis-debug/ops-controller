"""`opsctl web read|shot`: a web page's text or screenshot, through agent-browser.

`read` uses the light Lightpanda engine and falls back to Chrome when that fails; `shot` and `read --chrome` use
Chrome. Every engine runs in a session of its own that is closed again, also after an error, a timeout or SIGTERM.
Exit 0 done, 1 the page could not be read, 2 refused.
"""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

from opsctl import config, state
from opsctl.jobcli import Refused, _Parser
from opsctl.research import is_web_url

# the pins opsctl/setup.py installs; Lightpanda's file and SHA-256 per platform.machine()
AGENT_BROWSER = "0.45.1"
LIGHTPANDA = "1.0.11"
LIGHTPANDA_ASSETS = {
    "x86_64": ("lightpanda-x86_64-linux", "8734662871929c56651670a4ce382d5a08e8aa701db5cff333fff8296a1ec120"),
    "aarch64": ("lightpanda-aarch64-linux", "8b0f4797f8a9f90bcfa8e76b7bf05603395df282cd9fd171df0d522a792de43e")}
TIMEOUT = {"lightpanda": 30, "chrome": 50}  # seconds per page; with both closes under the Bash tool's default 120
CLOSE_TIMEOUT = 10


class Failed(Exception):
    pass


def parser():
    p = _Parser(prog="opsctl web", description="read a web page or take a screenshot of it")
    sub = p.add_subparsers(dest="action", parser_class=_Parser, required=True)
    r = sub.add_parser("read", help="print the page's text (Lightpanda; Chrome when that fails)")
    r.add_argument("url")
    r.add_argument("--chrome", action="store_true", help="use Chrome, in a throwaway session")
    s = sub.add_parser("shot", help="save a screenshot of the page (Chrome)")
    s.add_argument("url")
    s.add_argument("file", help="the .png to write")
    return p


def main(argv, env=None, out=None, err=None):
    env = dict(os.environ if env is None else env)
    out, err = out or sys.stdout, err or sys.stderr
    try:
        args = parser().parse_args(list(argv))
        if not is_web_url(args.url):
            raise Refused("only http and https URLs, not %r" % args.url)
        if args.action == "shot" and not args.file.endswith(".png"):
            raise Refused("the screenshot file must end in .png")
        if not shutil.which("agent-browser", path=env.get("PATH")):
            raise Failed("agent-browser is not installed (`opsctl setup` installs it); use the WebFetch tool")
        if args.action == "shot":
            path = os.path.abspath(args.file)
            _browse("chrome", args.url, ["screenshot", path], env, err)
            out.write("saved: %s\n" % path)
        else:
            out.write(_read(args.url, args.chrome, env, err) + "\n")
        return 0
    except Refused as e:
        err.write("opsctl web: refused: %s\n" % e)
        return 2
    except Failed as e:
        err.write("opsctl web: failed: %s\n" % e)
        return 1


def _read(url, chrome, env, err):
    if not chrome:
        try:
            return _text("lightpanda", url, env, err)
        except Failed as e:
            err.write("opsctl web: Lightpanda failed (%s); reading with Chrome\n" % e)
            try:
                _note_failure(config.state_dir(env), urlsplit(url).hostname)
            except OSError as why:
                err.write("opsctl web: the host was not noted: %s\n" % why)
    return _text("chrome", url, env, err)


def _text(engine, url, env, err):
    text = _browse(engine, url, ["get", "text", "body"], env, err).strip()
    if not text:
        raise Failed("%s: the page has no text" % engine)
    return text


def _note_failure(state_dir, host):
    path = os.path.join(state_dir, "lightpanda-failures")
    with state.locked(path + ".lock"), open(path, "a+") as f:
        f.seek(0)
        if host not in f.read().split():
            f.write(host + "\n")


def _browse(engine, url, then, env, err):
    """Open url in a new session of engine, run one more command there and return its output."""
    env = {k: v for k, v in env.items() if not k.startswith("AGENT_BROWSER_")}
    env["LIGHTPANDA_DISABLE_TELEMETRY"] = "true"
    session = "opsctl-%s-%d" % (engine, os.getpid())
    deadline = time.monotonic() + TIMEOUT[engine]
    with tempfile.TemporaryDirectory() as d:
        conf = os.path.join(d, "config.json")  # an empty one: no user or repo config picks a profile or an engine
        with open(conf, "w") as f:
            f.write("{}")
        base = ["agent-browser", "--session", session, "--config", conf]
        before = signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
        try:
            for cmd in (["open", url], then):
                text = _call(base + ["--engine", engine, "--idle-timeout", "2m"] + cmd, env,
                             deadline - time.monotonic())
            return text
        finally:
            _close(base, env, err)
            signal.signal(signal.SIGTERM, before)


def _call(argv, env, timeout):
    """The command's stdout. It goes through files: the session's background process keeps a pipe open."""
    with tempfile.TemporaryFile("w+") as o, tempfile.TemporaryFile("w+") as e:
        try:
            rc = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, stdout=o, stderr=e, timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            raise Failed("timed out")
        o.seek(0)
        e.seek(0)
        if rc:
            raise Failed(" ".join((e.read() or o.read()).split())[:300] or "exit %d" % rc)
        return o.read()


def _close(base, env, err):
    try:
        _call(base + ["close"], env, CLOSE_TIMEOUT)
    except Failed as e:
        err.write("opsctl web: the browser session was not closed (%s); it ends after 2 idle minutes\n" % e)
