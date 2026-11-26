#!/usr/bin/env bash
# Install the event-driven coding setup on this PC (the same script on the personal PC and the work PC).
#
#   ./install.sh --lane personal|work [--kit <new_ai_setup checkout>] [--dry-run]
#
# It installs: the four agents (agents/*.md -> ~/.claude/agents/), the kit's plugins at user scope (skills ponytail,
# code-graph, caveman-report and the kit's guard, which keeps every agent but Devops out of the secrets file), the
# ops-hub client, the device's lane in opsctl's settings, and the systemd user units: the listener (always on, no
# model), the watchdog (every 30 min) and the cleaner (daily 04:00). It never reads or writes a secret, and never
# registers the device: that, the secrets file and the GitHub logins are owner steps (docs/owner-steps.md).
# --dry-run prints every step and changes nothing.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
lane="" kit="" dry=0
while [ $# -gt 0 ]; do
  case "$1" in
    --lane) lane="${2:-}"; shift 2 ;;
    --kit) kit="${2:-}"; shift 2 ;;
    --dry-run) dry=1; shift ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "install.sh: unknown option $1" >&2; exit 2 ;;
  esac
done
case "$lane" in personal|work) ;; *) echo "install.sh: --lane personal or --lane work is required" >&2; exit 2 ;; esac
if [ -z "$kit" ]; then
  cand="$(cd "$here/../.." 2>/dev/null && pwd || true)"
  if [ -n "$cand" ] && [ -f "$cand/agent-kit.sh" ]; then kit="$cand"; else kit="$HOME/code/new_ai_setup"; fi
fi

say() { printf 'install: %s\n' "$*"; }
run() {  # run a step, or print it under --dry-run
  if [ "$dry" = 1 ]; then printf 'would run: %s\n' "$*"; else say "$*"; "$@"; fi
}

units="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
agents_dir="$HOME/.claude/agents"
opsctl="$here/bin/opsctl"

say "lane $lane, kit $kit, this checkout $here$( [ "$dry" = 1 ] && echo ' (dry run: nothing changes)')"

# 1. tools
for t in python3 git gh claude npm; do
  command -v "$t" >/dev/null 2>&1 || say "missing tool: $t (install it, then run this again)"
done

# 2. the ops-hub client (signs device calls; the key stays in the keychain)
if [ ! -x "$here/node_modules/.bin/ops-hub" ]; then
  run gh release download client-v0.4.0 -R milosanokklis-debug/ops-hub -p 'ops-hub-client-*.tgz' --clobber -D "$here"
  run npm install --prefix "$here" --no-save "$here/ops-hub-client-0.4.0.tgz"
fi

# 3. agents
run mkdir -p "$agents_dir"
for f in "$here"/agents/*.md; do
  run install -m 0644 "$f" "$agents_dir/$(basename "$f" .md | sed 's/^builder$/ops-builder/').md"
done

# 4. the kit's plugins at user scope, so the agents get its skills and its guard in any repo
if [ -f "$kit/.claude-plugin/marketplace.json" ]; then
  # a re-run finds them already there; that is fine, so a failure here only warns
  run claude plugin marketplace add "$kit" --scope user || say "marketplace add failed (already added?)"
  run claude plugin install kit-core@agent-kit --scope user || say "kit-core install failed (already installed?)"
  run claude plugin install kit-code@agent-kit --scope user || say "kit-code install failed (already installed?)"
else
  say "no kit at $kit: install kit-core and kit-code by hand (docs/owner-steps.md)"
fi

# 5. the device's lane (settings.json holds account names only, never tokens)
run env PYTHONPATH="$here" python3 -c 'import sys; from opsctl import settings; settings.save(lane=sys.argv[1])' "$lane"

# 6. systemd user units (the units get this shell's PATH, so the listener finds claude, gh and ops-hub)
case "$opsctl" in *[[:space:]%\"\\]*) echo "install.sh: move the checkout to a path without spaces, %, quotes or backslashes" >&2; exit 2 ;; esac
case "$PATH" in *[%\"\\]*) echo "install.sh: PATH holds %, a quote or a backslash; fix it first" >&2; exit 2 ;; esac
run mkdir -p "$units"
for u in "$here"/systemd/*.service "$here"/systemd/*.timer; do
  if [ "$dry" = 1 ]; then
    printf 'would write: %s/%s\n' "$units" "$(basename "$u")"
  else
    python3 -c 'import sys; s = open(sys.argv[1]).read(); s = s.replace("@OPSCTL@", sys.argv[2]).replace("@PATH@", sys.argv[3]); open(sys.argv[4], "w").write(s)' \
      "$u" "$opsctl" "$PATH" "$units/$(basename "$u")"
  fi
done
run systemctl --user daemon-reload
run systemctl --user enable --now opsctl-listen.service opsctl-watchdog.timer opsctl-clean.timer
say "keep the units running after logout: loginctl enable-linger $USER (owner step if it asks for a password)"
say "next: docs/owner-steps.md (device key and registration, GitHub login, secrets file)"
