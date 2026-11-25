"""Test package setup.

A git hook (the pre-push gate runs scripts/verify.sh) exports GIT_DIR and friends. The tests build throwaway
repos with `git init` in temp dirs; with those vars set, git would re-initialise the real repo instead (it
flipped core.bare once). Drop the repo-locating vars so every git call in the tests sees only its own cwd.
"""
import os
import subprocess

for _var in subprocess.run(["git", "rev-parse", "--local-env-vars"], capture_output=True, text=True,
                           cwd=os.path.dirname(os.path.abspath(__file__))).stdout.split():
    os.environ.pop(_var, None)
