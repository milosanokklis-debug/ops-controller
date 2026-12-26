# The agent kit (marketplace `agent-kit`)

The hub's Builders, the Qualifier and the other roles load the kit's plugins: `kit-code` (dev-loop, code-principles,
ponytail, caveman-report, code-graph; the runner, reviewer, simplicity-reviewer, verifier, coder and coder-lite
agents; Semgrep MCP), `kit-core` (hooks, devops, Context7, Playwright, Chrome DevTools), `kit-design` (designer,
design-auditor, shadcn, emil-design-eng and its agent digest emil-design-eng-digest, ui-references; shadcn and Motion MCP) and the pinned `taste-skill` and
`vercel-react-skills` entries. Names stay as they were (`kit-code:runner` etc.).

## Where it lives
This checkout is the kit's only home: `.claude-plugin/marketplace.json` (marketplace `agent-kit`, every entry with
its pinned upstream source) and `plugins/kit-core`, `plugins/kit-code`, `plugins/kit-design`, `plugins/kit-stack`.
Vendored skills and their licences: `plugins/VENDORED.md`. It moved here from milosanokklis-debug/new_ai_setup at
commit ded6a716c091 (0.20.1), byte for byte apart from the 0.21.0 version bump and the kit-core supervise hook, which
no longer puts the `agent-kit.sh` line into hub job sessions (`OPSCTL_JOB_ID` set).

## How install and update register and refresh it
`./install.sh` and `opsctl update` (setup `--no-pull`) run these setup steps (opsctl/setup.py):
- **prune**: drops plugin registry entries that point into /tmp scratch dirs (outside this home and checkout): a
  marketplace whose directory source is under /tmp (`claude plugin marketplace remove <name>`) and the
  `installed_plugins.json` entries whose `projectPath` is under /tmp (an atomic write that keeps the file mode; an
  unreadable or oddly shaped file is a `next:` line). Nothing else is removed, and no file under /tmp is deleted.
- **plugins**: reads `claude plugin marketplace list --json`. When `agent-kit` is missing or is not a directory
  source at this checkout (a directory elsewhere, or GitHub new_ai_setup), it runs `claude plugin marketplace add
  <this checkout>` and `claude plugin marketplace update agent-kit`. The other marketplaces (addy-agent-skills,
  hallmark, design-plugins) are added only when missing. A user-scope `kit-core`, `kit-code` or `kit-design` whose
  installed version differs from `plugins/<name>/.claude-plugin/plugin.json` gets `claude plugin update <id> --scope
  user`. Missing plugins are installed and disabled ones enabled, at user scope.
- **guard**: fails setup and names the path when anything the hub uses still points into new_ai_setup: the
  `agent-kit` source in `~/.claude/plugins/known_marketplaces.json` or in `extraKnownMarketplaces` in
  `~/.claude/settings.json`, the `installPath` of a user-scope kit plugin in `installed_plugins.json`, or a symlink in
  `~/.claude/agents` or `~/.claude/skills`. Another marketplace that points there is listed as info only.
- **tools**: semgrep 1.183.0 (the reviewer's and verifier's MCP server) as a uv tool (without `uv` a `next:`
  line for the owner), and CodeGraph 1.6.7 (npm, kit-code's code-graph) in `~/.local/share/opsctl-codegraph`, started
  by the wrapper `~/.local/bin/codegraph`: no telemetry, daemon, download or caller's token reaches it. A failed
  CodeGraph download is a `next:` line, never a failed setup.

The npx MCP servers and the Playwright browser download on first use.

`opsctl status` lists, read-only, what this user's sessions load from outside the hub repos (`outside:`): agents and
skills in `~/.claude` not from `agents/` or `skills/`, marketplaces and enabled plugins not from a hub repo, settings
hooks and systemd user units whose paths are outside the hub checkouts. Not listed: agent-skills@addy-agent-skills,
hallmark@hallmark, design-and-refine@design-plugins and figma@synced (the claude.ai Figma connector), which the roles
use on purpose (`ALLOWED` in opsctl/footprint.py). The owner's own marketplaces are on the `personal:` line.

## The codebase map
ops-hub, ops-controller and personal-planner get a CodeGraph index in `.codegraph/` (`opsctl/codemap.py`; why this
tool: `docs/codemap-comparison.md`). It is built or refreshed when a Builder's worktree is prepared, new or resumed,
and after the update pass fast-forwards one of their checkouts. There is no hook, watcher or poll. The folder is listed
in the clone's `.git/info/exclude`, so `git status` stays clean. A refresh stops after 60 seconds. When it fails, the
map is removed, one line goes to the log, and the job or the pass goes on without a map. Other repos get none. To
rebuild one by hand, delete its `.codegraph/` and run `codegraph init --local-only .`.

## Changing a kit plugin
Edit it under `plugins/`, then bump its version in `plugins/<name>/.claude-plugin/plugin.json` and the same entry
(and `metadata.version`) in `.claude-plugin/marketplace.json`. Installed caches only refresh on a version change: the
plugins step compares versions and runs `claude plugin update`. Keep `EXTERNAL_AGENT_SERVERS` in opsctl/agents.py in
step with an agent's `tools:` line. `tests/test_kit.py` checks the layout and that every kit name the roles use
resolves.

## Left in new_ai_setup, not used by the hub
Nothing here deletes them; a later clean-up can.
- `agent-kit.sh` and the controller flow (controller, supervisor, orchestrator, lead, solo, ui-guide in
  `.claude/agents`), `templates/`, `scripts/`, `tests/` and `docs/`.
- The frozen `plugins/` and `.claude-plugin/` copy (0.20.1). Its `setup.sh` now points `agent-kit` at
  ops-controller (`$OPS_CONTROLLER_DIR`, default `~/code/ops-controller`) and uses the frozen copy only when that is
  missing. Its other steps (the npx MCP pre-fetch, the two guideline skills, bypassPermissions as the default) serve
  its own sessions only.
- The `~/.local/state/agent-kit/kit-dir` file (written by its `setup.sh`; the kit-core hook reads it only outside
  hub jobs).
- The local `projects/` folder, including the stale clone `projects/ops-controller`.
- The user marketplaces `agent-kit-ab` and `agent-kit-v2` (scratch directory sources). The owner's other user
  marketplaces (mattpocock, superpowers-marketplace, basicmachines-co, claude-plugins-official) are not the kit's.
- Entries in `marketplace.json` the hub does not use (kit-stack, typescript-lsp, pyright-lsp, session-report,
  differential-review, gsap-skills) moved too, so new_ai_setup's own sessions keep resolving `@agent-kit`.

Order when both changes land: merge ops-controller first, then new_ai_setup. If the old `./setup.sh` runs before
the new_ai_setup change, `agent-kit` points back at new_ai_setup; the guard fails the next setup and names the path,
and running setup again (or `opsctl update --force`) repoints it.
