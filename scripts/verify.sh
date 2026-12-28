#!/usr/bin/env bash
# Green light = this script exits 0. The pre-push hook and CI both run it.
# It guesses your stack; replace the guesses with your real lint/typecheck/test commands as the project grows.
# Set VERIFY_REQUIRE_TESTS=1 to fail when no checks are found.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

# At most OPS_VERIFY_SLOTS full runs at once per user, so load does not fail timing tests (0 or CI: no limit).
# The lock stays on fd 9 while this script lives; the checks below run with it closed.
slots=${OPS_VERIFY_SLOTS:-2}
wait_s=${OPS_VERIFY_SLOT_WAIT:-600}
[[ $slots =~ ^[0-9]{1,3}$ ]] || slots=2
[[ $wait_s =~ ^[0-9]{1,4}$ ]] || wait_s=600
slot_dir=${OPS_VERIFY_SLOT_DIR:-${HOME:-}/.cache/ops-verify-slots}
if [ -z "${CI:-}${VERIFY_SLOT_HELD:-}" ] && ((10#$slots)) && command -v flock >/dev/null && mkdir -p "$slot_dir" 2>/dev/null; then
  end=$((SECONDS + 10#$wait_s))
  waiting=
  while :; do
    for ((i = 1; i <= 10#$slots; i++)); do
      { exec 9>>"$slot_dir/$i"; } 2>/dev/null || break 2
      rc=0; flock -n 9 || rc=$?
      [ "$rc" = 1 ] || break 2  # 0: got the slot; other than 1 (held): flock does not work here
    done
    if ((SECONDS >= end)); then echo "verify: no slot free after ${wait_s}s, running anyway"; break; fi
    [ -n "$waiting" ] || echo "verify: waiting for a free slot"
    waiting=1
    sleep 2
  done
fi
# A run started by these checks takes no second slot. Not named OPS_*: tests/__init__.py drops those.
export VERIFY_SLOT_HELD=1

ran=0

{ # the checks: no command in here inherits the slot lock
if [ -f package.json ]; then
  if [ -n "${CI:-}" ] && [ -f package-lock.json ]; then npm ci --silent
  elif [ ! -d node_modules ]; then npm install --silent; fi
  for s in lint typecheck test; do
    if node -e "process.exit(require('./package.json').scripts?.['$s'] ? 0 : 1)"; then
      npm run -s "$s"; ran=1
    fi
  done
fi

if [ -f scripts/gen_hub_docs.py ]; then
  python3 scripts/gen_hub_docs.py --check
fi

if [ -f scripts/gen_workflow.py ]; then
  python3 scripts/gen_workflow.py --check
fi

if [ -f scripts/instruction_size.py ]; then
  caps=(
    agents/Explore.md=181
    agents/agent-audit.md=650
    agents/agent-improver-research.md=314
    agents/agent-improver.md=1026
    agents/agent-maker.md=999
    agents/agent-research-reader.md=194
    agents/agent-researcher.md=1660
    agents/bigbosssteven.md=999
    agents/builder.md=1710
    agents/concierge-console.md=1125
    agents/devops.md=1000
    agents/hub-audit.md=567
    agents/hub-improver.md=892
    agents/lane-console-events.md=490
    agents/lane-console.md=999
    agents/local-builder.md=1401
    agents/project-console.md=804
    agents/project-manager.md=1000
    agents/project-planner.md=1250
    agents/project-qualifier.md=1704
    agents/project-scribe.md=420
    agents/qa-kevin.md=992
    agents/qualifier.md=1550
    agents/shared/hub-builder.md=562
    agents/taskmaster.md=1004
    agents/ui-components.md=1266
    agents/ui-layout.md=1248
    agents/ui-qa-checker.md=172
    agents/ui-qa.md=1300
    agents/ui-state.md=1297
    agents/ui-tokens.md=1243
    role:builder=150
    role:devops=40
    role:ops-builder=150
    role:qa-kevin=39
    role:pm=131
    role:taskmaster=30
  )
  python3 scripts/instruction_size.py "${caps[@]/#/--max-words=}" >/dev/null || {
    echo "verify: shorten the file (role:<name>: its task in opsctl/roles.json), or edit its cap line in scripts/verify.sh (deleted: remove the line)" >&2
    exit 1
  }
fi

# Python: stdlib unittest only (no pytest needed here or in CI).
if [ -d tests ]; then
  python3 -m unittest discover -s tests -t . -q
  ran=1
fi

[ -f Cargo.toml ] && { cargo test --quiet; ran=1; }
[ -f go.mod ] && { go test ./...; ran=1; }
} 9>&-

if [ "$ran" = 0 ]; then
  echo "verify: no checks found — add your test command to scripts/verify.sh"
  [ "${VERIFY_REQUIRE_TESTS:-}" = 1 ] && exit 1
fi
exit 0
