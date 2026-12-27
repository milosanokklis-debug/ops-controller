# kit-code
Code pack for the agent-kit marketplace. Adds the coder agent, a read-only correctness and security
reviewer, and a sonnet-model simplicity-reviewer that runs ponytail-review over the diff. Two haiku agents
keep routine work off the bigger models: runner (checks, tests, git status/diff, log digging; read-only) and
coder-lite (clear-step work in up to about three files: renames, doc/copy/config tweaks, tests that copy a
pattern, bug fixes with a known cause; it bounces design decisions and multi-module changes to the coder). Still nothing
is injected every turn: no ponytail or caveman hooks. Skills are preloaded per agent instead (`skills:` in the agent
file), so only that agent pays for them:

- `code-principles` (kit-owned, the single source of code rules, the comment keep-list and the self-review
  checklist): coder, coder-lite, reviewer, verifier, kit-design's designer, and the kit builder.
- `dev-loop` (kit-owned, the build loop in light and critical mode with the kit and hub adapters): the kit builder
  and the hub builders. A main session does not preload `skills:`, so builders load it (and code-principles) themselves.
- `ponytail` (vendored ruleset, smallest complete change; points at code-principles for the rules): coder.
- `caveman-report` (adapted from caveman, short reports in complete sentences, labels unchanged): runner, reviewer,
  simplicity-reviewer, verifier, kit-design's design-auditor.
- `code-graph` (kit-owned): asks the CodeGraph map that `opsctl` builds; coder refreshes and queries, reviewer queries.
The reviewer also gets the Semgrep MCP server (`semgrep mcp`, from the semgrep binary that `setup` installs).

Scripts the loop runs from this plugin (`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/<name>.py`, no agent-kit.sh needed):
- `tdd-check.py <red-sha> --tests <f1,f2> [--run "<cmd>"]`: red commit holds only tests, they fail at red, unchanged
  since. `agent-kit.sh tdd-check` wraps it.
- `check-diff.py <base>`: added comments, lint suppressions and new dependencies since `<base>`; `ok` when none.
