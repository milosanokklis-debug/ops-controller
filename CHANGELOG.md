# Changelog

## Unreleased
- Job repos may be a bare name (`personal-planner`): resolved with the lane's `github.default` login; the job's hub
  note says which repo. setup.sh: restarts and checks the concierge (and offers to drop the old token drop-in), checks
  golem and `/api/health` after a website rebuild, and the finish table shows `email_to` from D1. `test_install` no
  longer depends on `node_modules/.bin/ops-hub`.
- `opsctl update`: one pass that brings the device up to date (pull `--ff-only`, re-run the installers of repos
  that moved, restart, health-check, roll back on a failed check, report). A weekly `opsctl-update.timer` runs it,
  and the listener runs it for a hub "update" command (contract v3.11, docs/update.md; the hub and website parts
  follow). Results go to the hub through the outbox and show in `opsctl status`; failures post one devops-flagged
  board job per device per day. `opsctl setup --no-pull` leaves the checkout as it is.
- Standalone: ops-controller no longer needs the old agent kit (`new_ai_setup`): no kit clone, setup.sh or plugins.
  Agents run straight from `~/.claude/agents`; job repos are cloned to `~/code/<repo>` (settings `work_root`) with a
  worktree per job; run state lives under opsctl's own state dir. `opsctl run` (v1) and `--kit` are removed; setup
  migrates a home set up by an earlier version (see docs/owner-steps.md).
