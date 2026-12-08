"""Agent audit 2026-12-07 (rest): fixes in plugins/kit-core."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "plugins", "kit-core", "scripts")

FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
with open(os.environ["GH_LOG"], "a") as f:
    f.write(json.dumps(a) + "\n")
if "PATCH" in a:
    print("{}")
elif any(x.endswith("/protection") for x in a):
    sys.stderr.write("HTTP 404: Not Found\n"); sys.exit(1)
elif any(x.endswith("/rulesets") for x in a) and "--paginate" in a:
    print("[]")
elif any(x.endswith("/rulesets") for x in a):
    print("{}")
else:
    print(json.dumps({"permissions": {"admin": True}, "default_branch": "main"}))
'''


class AutomergeSettings(unittest.TestCase):
    def test_auto_merge_settings_are_sent_as_booleans(self):
        with tempfile.TemporaryDirectory() as d:
            wf = os.path.join(d, "repo", ".github", "workflows")
            os.makedirs(wf)
            with open(os.path.join(wf, "ci.yml"), "w") as f:
                f.write("on: pull_request\njobs:\n  test:\n    runs-on: ubuntu-latest\n")
            bin_dir = os.path.join(d, "bin")
            os.makedirs(bin_dir)
            gh = os.path.join(bin_dir, "gh")
            with open(gh, "w") as f:
                f.write(FAKE_GH)
            os.chmod(gh, os.stat(gh).st_mode | stat.S_IEXEC)
            log = os.path.join(d, "gh.log")
            env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ["PATH"], GH_LOG=log)
            r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "automerge.py"), "o/r", "--root",
                                os.path.join(d, "repo")], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            with open(log) as f:
                calls = [json.loads(l) for l in f]
            patch = next(c for c in calls if "PATCH" in c)
            for field in ("allow_auto_merge=true", "delete_branch_on_merge=true"):
                i = patch.index(field)
                self.assertEqual(patch[i - 1], "-F", patch)


if __name__ == "__main__":
    unittest.main()
