# Changelog

## Unreleased
- Standalone: ops-controller no longer needs the old agent kit (`new_ai_setup`): no kit clone, setup.sh or plugins.
  Agents run straight from `~/.claude/agents`; job repos are cloned to `~/code/<repo>` (settings `work_root`) with a
  worktree per job; run state lives under opsctl's own state dir. `opsctl run` (v1) and `--kit` are removed; setup
  migrates a home set up by an earlier version (see docs/owner-steps.md).
