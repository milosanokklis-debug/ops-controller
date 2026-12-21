#!/usr/bin/env bash
# Green light = this script exits 0. The pre-push hook and CI both run it.
# It guesses your stack; replace the guesses with your real lint/typecheck/test commands as the project grows.
# Set VERIFY_REQUIRE_TESTS=1 to fail when no checks are found.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
ran=0

if [ -f package.json ]; then
  if [ -n "${CI:-}" ] && [ -f package-lock.json ]; then npm ci --silent
  elif [ ! -d node_modules ]; then npm install --silent; fi
  for s in lint typecheck test; do
    if node -e "process.exit(require('./package.json').scripts?.['$s'] ? 0 : 1)"; then
      npm run -s "$s"; ran=1
    fi
  done
fi

# docs/hub/opsctl.md must match the opsctl parsers.
if [ -f scripts/gen_hub_docs.py ]; then
  python3 scripts/gen_hub_docs.py --check
fi

# Python: stdlib unittest only (no pytest needed here or in CI).
if [ -d tests ]; then
  python3 -m unittest discover -s tests -t . -q
  ran=1
fi

[ -f Cargo.toml ] && { cargo test --quiet; ran=1; }
[ -f go.mod ] && { go test ./...; ran=1; }

if [ "$ran" = 0 ]; then
  echo "verify: no checks found — add your test command to scripts/verify.sh"
  [ "${VERIFY_REQUIRE_TESTS:-}" = 1 ] && exit 1
fi
exit 0
