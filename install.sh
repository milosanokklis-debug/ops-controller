#!/usr/bin/env bash
# Set up this OS user for the event-driven coding setup (a new PC is just its first user).
#
#   ./install.sh --lane personal|work|hub [--user-only] [--github OWNER/*=LOGIN] [--dry-run]
#
# The same as `bin/opsctl setup` (opsctl/setup.py). Each step is skipped when already done: this checkout (pulled),
# the ops-hub client, the agents (agents/*.md to ~/.claude/agents), this repo's skills (skills/*/ to ~/.claude/skills),
# the kit's Claude plugins the Builders use (marketplace agent-kit from this checkout's plugins/, user scope; the plugins
# step, then a guard that nothing points into the kit's former repo), the kit's CLI tools (semgrep, graphify as uv
# tools), this user's Claude login and keychain token, gh login and repo-to-account map, settings (~/.config/opsctl), the secrets file under ~/.config/ops (created empty, never
# read), what an earlier version left (migrated; the listener is stopped and started again), the systemd --user
# units, linger, and the device key and registration. Nothing else is cloned or installed (Claude Code keeps the
# plugins' marketplaces itself); opsctl clones each job's
# repo itself. Everything is under this user's home; the one system-wide change is `loginctl enable-linger <user>`.
# Sign-ins and the registration are printed as the next command to run: it never handles a password or a token.
# --user-only adds a user to a PC that is already set up (machine prerequisites only checked).
# --dry-run prints the plan and changes nothing.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
case "${1:-}" in -h|--help) sed -n '2,17p' "$0"; exit 0 ;; esac
exec "$here/bin/opsctl" setup "$@"
