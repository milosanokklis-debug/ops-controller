"""`opsctl docs [guide|opsctl|pm|devops|api|builder]`: the hub guide, command reference, PM's and DevOps' pages and Builder
procedures of this checkout, and ops-hub's API doc."""
import os
import subprocess

from opsctl import config
from opsctl.updater import HUB_SLUG

API = ("gh", "api", "-H", "Accept: application/vnd.github.raw+json",
       "repos/%s/contents/docs/api.md" % HUB_SLUG)
TIMEOUT = 30


def main(page, out, err, run=subprocess.run):
    if page != "api":
        with open(os.path.join(config.HERE, "docs", "hub", page + ".md"), encoding="utf-8") as f:
            out.write(f.read())
        return 0
    try:
        p = run(list(API), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=TIMEOUT)
        why = None if p.returncode == 0 else " ".join(p.stderr.split()) or "gh exit %d" % p.returncode
    except subprocess.TimeoutExpired:
        why = "gh timed out after %d s" % TIMEOUT
    except OSError as e:
        why = str(e)
    if why:
        err.write("opsctl docs api: not available (%s); see docs/contract.md in ops-hub\n" % why)
        return 1
    out.write(p.stdout)
    return 0
