"""Is the hosted image generator signed in for this OS user? A job that needs Figma image generation uses
generate_image through the claude.ai Figma connector, which headless `claude -p` sessions of every lane user on the
owner's Claude account reach once the owner connects it. opsctl never signs in; setup only says how to connect it.
Signed out, `opsctl job imagegen` raises a HELPMEE with the link (or, when the check or Figma itself fails, a
"failing" HELPMEE with the error); the job waits until Figma works and the owner answers `done`."""
import re
import subprocess

SIGNIN_URL = "https://claude.ai/settings/connectors"
STEP = "connect Figma there and sign in with a free Figma account"
HELPMEE_PREFIX = "HELPMEE (image generator sign-in)"
FAILING_PREFIX = "HELPMEE (image generator failing)"
_FIGMA = re.compile(r"^(claude\.ai )?figma\b[^:]*:", re.I)
CONNECTED = "✔ Connected"


def mcp_list(env=None, timeout=60):
    """(rc, stdout) of `claude mcp list` (it checks every server, so it takes some seconds)."""
    try:
        p = subprocess.run(["claude", "mcp", "list"], env=env, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, ""
    except OSError:
        return 127, ""
    return p.returncode, p.stdout


def state(probe):
    """probe() -> (rc, `claude mcp list` output). One of signed-in, signed-out, missing, unknown."""
    rc, out = probe()
    if rc != 0:
        return "unknown"
    lines = [line for line in (out or "").splitlines() if _FIGMA.match(line.strip())]
    if not lines:
        return "missing"
    return "signed-in" if any(CONNECTED in line for line in lines) else "signed-out"


def helpmee(user):
    return ("%s: a job needs Figma image generation for OS user %s. Open %s, %s. The job waits until "
            "Figma works; answer `done` once signed in." % (HELPMEE_PREFIX, user or "?", SIGNIN_URL, STEP))


def failing(user, error):
    return ("%s: %s. Figma image generation fails for OS user %s. Check %s (sign in again, or wait for "
            "the quota). The job waits until Figma works; answer `done` once it does."
            % (FAILING_PREFIX, error, user or "?", SIGNIN_URL))
