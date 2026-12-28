# ops-controller

The PC side of the hub: a listener with no model polls ops-hub and starts one headless Claude Code agent per event.
Python 3 standard library only. Overview: `README.md`. Design and rules: `docs/design.md`.

## Commands
- Install: nothing to build for development. Setting up an OS user: `./install.sh --lane personal|work|hub`
  (`--dry-run` prints the plan).
- One test: `python3 -m unittest tests.test_claude_md`
- Full checks: `bash scripts/verify.sh` (generated hub docs are current, then every test; CI runs the same).

## Layout
- `opsctl/`: the CLI, the listener and the agent prompts (`opsctl/agents.py`).
- `agents/`: agent definitions. `agents-src/`: the Qualifier and ui-stage templates.
- `plugins/`: the agent kit (skills, subagents, hooks). `skills/`: the UI skills.
- `tests/`: unittest. `tests/__init__.py` drops the host's `OPSCTL_*`, `OPS_*` and GitHub token variables.

## Invariants
- Python standard library only.
- `agents/qualifier.md` and `agents/project-qualifier.md` are generated: edit `agents-src/qualifier.md.tmpl`, then
  run `python3 scripts/gen_qualifiers.py`.
- `agents/ui-tokens.md`, `ui-components`, `ui-layout`, `ui-state` and `ui-qa` are generated: edit
  `agents-src/ui-stage.md.tmpl`, then run `python3 scripts/gen_ui_stages.py`.
- `docs/hub/opsctl.md` is generated: run `python3 scripts/gen_hub_docs.py`.
- `docs/workflow.json` (the website's Workflow page) is generated: run `python3 scripts/gen_workflow.py` after a
  change to a role's model, commands, permissions, agent file or guide line. The flow itself is in that script.
- Shared Builder sections are edited in `agents/shared/hub-builder.md`, then copied with
  `python3 scripts/sync-agent-sections.py`.
- Agent files have word caps in `scripts/verify.sh`: lower a cap when a file shrinks, raise one only with a reason
  in the PR; a new agent file adds a line. The task of a role in `opsctl/roles.json` has one too (`role:<name>`).
- Classic `ops-builder` jobs start from `opsctl/roles.json` and read `docs/hub/builder.md`: change those, not only
  `agents/builder.md`, which is kept for undo.
- A user-visible change gets an entry in `CHANGELOG.md`.

## Hub docs
How the hub works: `opsctl docs guide`.
Commands and flags: `opsctl docs opsctl`. Hub API: `opsctl docs api`.
