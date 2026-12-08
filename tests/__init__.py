"""Test package setup.

A git hook (the pre-push gate runs scripts/verify.sh) exports GIT_DIR and friends. The tests build throwaway
repos with `git init` in temp dirs; with those vars set, git would re-initialise the real repo instead (it
flipped core.bare once). Drop the repo-locating vars so every git call in the tests sees only its own cwd.

The host's own config must not leak either: every OPSCTL_*/OPS_* variable and the gh token is dropped, and
OPSCTL_SETTINGS points at a missing file, so a test that injects no settings sees no lane instead of the device's.
"""
import os
import subprocess

for _var in subprocess.run(["git", "rev-parse", "--local-env-vars"], capture_output=True, text=True,
                           cwd=os.path.dirname(os.path.abspath(__file__))).stdout.split():
    os.environ.pop(_var, None)

import tempfile

for _var in [k for k in os.environ if k.startswith(("OPSCTL_", "OPS_"))] + ["GH_TOKEN", "GITHUB_TOKEN"]:
    os.environ.pop(_var, None)
NO_SETTINGS = os.path.join(tempfile.mkdtemp(prefix="opsctl-test-"), "no-settings.json")
os.environ["OPSCTL_SETTINGS"] = NO_SETTINGS
