"""Job proofs (hub v3.76): a Builder's machine-checkable evidence for each handoff step, Done-when item and its
simplicity check. `opsctl job proof run|add` records them; the merge and `done` hold until every one is proven.

A proof is `{step, kind, repo, sha, command, exit_code, excerpt, link}`. `step` is `1`..`n` (a handoff step),
`done:1`..`done:k` (a Done-when item in order), `simplicity`, or `qa` (QA Kevin's or the verifier's re-runs).
"""
import re

KINDS = ("test-red", "test-green", "lint", "typecheck", "ci", "commit", "screenshot", "command", "file",
         "simplicity", "rerun")
STEP = re.compile(r"[1-9]\d{0,2}|done:[1-9]\d{0,2}|simplicity|qa")
COMMAND_MAX, EXCERPT_MAX, LINK_MAX = 500, 2000, 500
