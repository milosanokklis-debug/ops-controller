#!/usr/bin/env bash
# gates.sh <site-dir> <round> [<banned-terms-file> [<refs-dir>]]: run every machine gate for a site and save
# gates.txt for the critic. Each *.html page is shot in its own Chromium, UI_FORGE_JOBS (default 4) at a time, with ?fx=static so
# animated pages give still frames; index.html gets 8 scroll stops, other pages 3. Exit 0 when every gate passed.
set -u
T=$(cd "$(dirname "$0")" && pwd)
S=$(cd "$1" && pwd) || exit 2
round=$2; banned=${3:-}; refs=${4:-}; out=$S/shots/$round; jobs=${UI_FORGE_JOBS:-4}
mkdir -p "$out"
shoot_page() {  # <page.html> <out-dir> <tools>: 1440 and 390, then 900/1100/1920/2560 into wide/ (one line each)
  local p=$1 out=$2 T=$3 b rc
  b=$(basename "$p" .html)
  node "$T/shoot.mjs" "file://$p?fx=static" "$out/$b" --widths 1440,390 --stops "$([ "$b" = index ] && echo 8 || echo 3)" >/dev/null
  rc=$?
  echo "exit=$rc ($b)"
  node "$T/shoot.mjs" "file://$p?fx=static" "$out/wide/$b" --widths 900,1100,1920,2560 --stops 1 >/dev/null
  echo "exit=$? (wide $b)"
}
export -f shoot_page
{
  echo "## shoot (exit 0 = no console errors, no external requests, no horizontal overflow)"
  find "$S" -maxdepth 1 -name '*.html' -print0 | sort -z | xargs -0 -P "$jobs" -I{} bash -c 'shoot_page "$1" "$2" "$3" | paste -sd" "' _ {} "$out" "$T" | sort
  echo "## shoot --reduced-motion (index, 1440)"
  node "$T/shoot.mjs" "$S/index.html" "$out/reduced" --widths 1440 --stops 8 --reduced-motion >/dev/null; echo "exit=$?"
  echo "## asset-check"
  node "$T/asset-check.mjs" "$S" --write-hashes ${banned:+--banned-file "$banned"}; echo "exit=$?"
  echo "## similar (assets vs reference captures; exit 3 = a score above 0.80, needs review)"
  if [ -n "$refs" ] && [ ! -d "$refs" ]; then echo "refs dir missing: $refs"; echo "exit=2"
  elif [ -n "$refs" ] && [ -d "$S/assets" ]; then node "$T/similar.mjs" "$S/assets" "$refs"; echo "exit=$?"
  else echo "skipped (no reference)"; fi
  echo "## done"
} > "$out/gates.txt" 2>&1
cat "$out/gates.txt"
! grep -Eq 'exit=[1-9]' "$out/gates.txt"
