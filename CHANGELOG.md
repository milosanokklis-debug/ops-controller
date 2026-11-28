# Changelog

## Unreleased
- Job repos may be a bare name (`personal-planner`): resolved with the lane's `github.default` login; the job's hub
  note says which repo. setup.sh: restarts and checks the concierge (and offers to drop the old token drop-in), checks
  golem and `/api/health` after a website rebuild, and the finish table shows `email_to` from D1. `test_install` no
  longer depends on `node_modules/.bin/ops-hub`.
- Standalone: ops-controller no longer needs the old agent kit (`new_ai_setup`): no kit clone, setup.sh or plugins.
  Agents run straight from `~/.claude/agents`; job repos are cloned to `~/code/<repo>` (settings `work_root`) with a
  worktree per job; run state lives under opsctl's own state dir. `opsctl run` (v1) and `--kit` are removed; setup
  migrates a home set up by an earlier version (see docs/owner-steps.md).
