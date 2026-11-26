#!/usr/bin/env bash
# One guided setup for this OS user: tools, sign-ins, clones, the coding setup, the PC agents, the hub, the website
# and the device. Run it as each user, on a new PC or an existing one. Before anything is cloned:
#
#   gh auth login --hostname github.com --git-protocol https --web
#   bash <(gh api repos/milosanokklis-debug/ops-controller/contents/bootstrap.sh -H 'Accept: application/vnd.github.raw') --lane personal
#
# Flags: --lane personal|work (asked if missing), --user-only (another user already set up this PC: skip the machine
# pieces), --dry-run (print the plan, change nothing), --only <step>, --from <step>.
# Each step checks first and says "done" when there is nothing to do; a failed step prints the fix and stops, and the
# next run continues there. Progress (step names and yes/no answers only) is kept in ~/.config/ops/bootstrap.state.
# Sign-ins use each tool's own browser flow; tokens are pasted into the tool that stores them, never into this script.
# Step by step: docs/setup-user.md.
set -uo pipefail

STEPS=(tools github repos kit claude secrets coding pc-agents hub website device finish)
OWNER=milosanokklis-debug
HUB_URL=https://hub.milovonklis.cc
WEB_URL=https://golem.milovonklis.cc/ops
ME=${USER:-$(id -un)}
CODE=${OPS_CODE_DIR:-$HOME/code}
KIT=$CODE/new_ai_setup
PROJ=$KIT/projects
OPSC=$PROJ/ops-controller
PCA=$PROJ/ops-pc-agents
PLANNER=$PROJ/personal-planner
HUBREPO=$PROJ/ops-hub
OPSDIR=$HOME/.config/ops
STATE=$OPSDIR/bootstrap.state
SECRETS=$OPSDIR/secrets.env
PROFILE=$HOME/.profile
MARK="# >>> ops bootstrap: Claude Code token from the keychain >>>"
HUB_SECRETS=(LINK_SECRET REPLAN_SECRET GITHUB_WEBHOOK_SECRET MCP_TOKEN_PERSONAL MCP_TOKEN_WORK)
WEB_NAMES=(APP_URL ACCESS_TEAM_DOMAIN ACCESS_AUD CONCIERGE_URL CONCIERGE_ACCESS_CLIENT_ID CONCIERGE_ACCESS_CLIENT_SECRET)

usage() {
  cat <<'EOF'
usage: bootstrap.sh [--lane personal|work] [--user-only] [--dry-run] [--only <step>] [--from <step>]
steps: tools github repos kit claude secrets coding pc-agents hub website device finish
EOF
}

lane="" user_only=0 dry=0 only="" from=""
while [ $# -gt 0 ]; do
  case "$1" in
    --lane) lane=${2:-}; shift ;;
    --lane=*) lane=${1#--lane=} ;;
    --user-only) user_only=1 ;;
    --dry-run) dry=1 ;;
    --only|--from)
      [ -n "${2:-}" ] || { echo "bootstrap: $1 needs a step name; the steps are: ${STEPS[*]}" >&2; exit 2; }
      if [ "$1" = --only ]; then only=$2; else from=$2; fi
      shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "bootstrap: unknown flag $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

is_step() { local s; for s in "${STEPS[@]}"; do [ "$s" = "$1" ] && return 0; done; return 1; }
for v in "$only" "$from"; do
  if [ -n "$v" ] && ! is_step "$v"; then
    echo "bootstrap: unknown step '$v'; the steps are: ${STEPS[*]}" >&2; exit 2
  fi
done

if [ -t 1 ]; then G=$'\e[32m' R=$'\e[31m' Y=$'\e[33m' N=$'\e[0m'; else G="" R="" Y="" N=""; fi

# ask VAR "question": one line from the terminal (stdin); empty when nothing is typed.
ask() { local __v=""; printf '%s' "$2"; IFS= read -r __v || true; [ -t 0 ] || echo; printf -v "$1" '%s' "$__v"; }

if [ -z "$lane" ]; then ask lane "Which lane is this user, personal or work? "; fi
case "$lane" in
  personal|work) ;;
  *) echo "bootstrap: --lane personal|work is needed (got '${lane}')" >&2; exit 2 ;;
esac
uo=""; [ "$user_only" = 1 ] && uo=" --user-only"
echo "lane: $lane${uo:+ (user-only)}$([ "$dry" = 1 ] && echo ', dry run: nothing is changed')"

# ---- state: step=done|skipped|failed lines and yes/no answers; never a value ------------------------------------
state_get() { [ -f "$STATE" ] && sed -n "s/^$1=//p" "$STATE" | tail -n 1; }
state_set() {
  [ "$dry" = 1 ] && return 0
  [ -f "$STATE" ] && grep -qxF "$1=$2" "$STATE" && return 0   # unchanged: leave the file alone
  mkdir -p "$OPSDIR" && chmod 700 "$OPSDIR"
  local tmp; tmp=$(mktemp "$OPSDIR/.state.XXXXXX") || return 1
  { [ -f "$STATE" ] && grep -v "^$1=" "$STATE"; printf '%s=%s\n' "$1" "$2"; } > "$tmp"
  chmod 600 "$tmp" && mv "$tmp" "$STATE"
}

# ---- small read-only checks -----------------------------------------------------------------------------------
have() { command -v "$1" >/dev/null 2>&1; }
in_keychain() { timeout 10 secret-tool lookup service "$1" account "$2" >/dev/null 2>&1; }
linger_on() { [ "$(loginctl show-user "$ME" --property=Linger --value 2>/dev/null)" = yes ]; }
dev_name() {
  local u h
  u=$(printf '%s' "$ME" | tr 'A-Z' 'a-z' | sed 's/[^a-z0-9._-]\{1,\}/-/g; s/^-*//; s/-*$//')
  h=$(uname -n | cut -d. -f1 | tr 'A-Z' 'a-z' | sed 's/[^a-z0-9-]\{1,\}/-/g; s/^-*//; s/-*$//')
  printf '%s@%s' "${u:-user}" "${h:-device}"
}
env_has() { [ -f "$1" ] && grep -q "^$2=." "$1"; }   # the name has a value; the value is never read out
ops_pc() { (cd "$PCA" && ./bin/ops-pc "$@"); }

# ---- the steps: skip_X (prints why, when it does not apply), check_X (0 = done), plan_X (what happens next) ------

tools_needed() {
  local t=(git gh node npm secret-tool claude)   # python3 and the rest: install.sh checks them
  if [ "$user_only" = 0 ]; then t+=(docker sqlite3); [ "$lane" = personal ] && t+=(cloudflared); fi
  printf '%s\n' "${t[@]}"
}
tools_missing() { local t; for t in $(tools_needed); do have "$t" || printf '%s\n' "$t"; done; }
check_tools() { [ -z "$(tools_missing)" ]; }
plan_tools() { echo "check that these are installed: $(tools_needed | paste -sd' ')"; }
install_hint() {  # the install command for one missing tool on this distro; never run by this script
  local id="" like="" pm=apt pkg=$1
  [ -r /etc/os-release ] && { id=$(sed -n 's/^ID=//p' /etc/os-release | tr -d '"'); like=$(sed -n 's/^ID_LIKE=//p' /etc/os-release | tr -d '"'); }
  case " $id $like " in *" fedora "*|*" rhel "*|*" centos "*) pm=dnf ;; *" arch "*) pm=pacman ;; esac
  case "$1" in
    claude) echo "curl -fsSL https://claude.ai/install.sh | bash"; return ;;
    cloudflared) echo "install cloudflared: https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/"; return ;;
    gh) [ "$pm" = apt ] && { echo "install gh (GitHub's apt repo): https://github.com/cli/cli/blob/trunk/docs/install_linux.md"; return; } ;;
    node|npm) pkg="nodejs npm" ;;
    secret-tool) pkg=libsecret; [ "$pm" = apt ] && pkg+=-tools ;;
    docker) [ "$pm" = apt ] && pkg=docker.io || pkg=docker ;;
    sqlite3) [ "$pm" = apt ] || pkg=sqlite ;;
  esac
  case "$pm" in
    apt) echo "sudo apt install -y $pkg" ;;
    dnf) echo "sudo dnf install -y $pkg" ;;
    pacman) echo "sudo pacman -S --needed $pkg" ;;
  esac
}
do_tools() {
  local t; FIX=""
  for t in $(tools_missing); do echo "  missing: $t"; FIX+="$(install_hint "$t")"$'\n'; done
  FIX=$(printf '%s' "$FIX" | sort -u)
  return 1   # this script never installs packages: you run the commands above once per PC
}

check_github() {
  gh auth status >/dev/null 2>&1 &&
    git config --global --get-all credential.https://github.com.helper 2>/dev/null | grep -q gh &&
    [ -n "$(git config --global --get user.name 2>/dev/null)" ] &&
    [ -n "$(git config --global --get user.email 2>/dev/null)" ]
}
plan_github() { echo "sign in to GitHub in the browser (gh auth login), let git use it, and set your git name and email"; }
do_github() {
  if ! gh auth status >/dev/null 2>&1; then
    echo "  A browser window opens: sign in to GitHub with this user's account and enter the code gh shows."
    gh auth login --hostname github.com --git-protocol https --web ||
      { FIX="run: gh auth login --hostname github.com --git-protocol https --web"; return 1; }
  fi
  gh auth setup-git || { FIX="run: gh auth setup-git"; return 1; }
  local v k
  for k in user.name user.email; do
    [ -n "$(git config --global --get "$k" 2>/dev/null)" ] && continue
    if [ "$k" = user.name ]; then ask v "  Your name for git commits: "; else ask v "  Your email for git commits: "; fi
    [ -n "$v" ] || { FIX="run: git config --global $k \"<your ${k#user.}>\""; return 1; }
    git config --global "$k" "$v" || { FIX="run: git config --global $k \"<your ${k#user.}>\""; return 1; }
  done
}

full_name() { case "$1" in */*) echo "$1" ;; *) echo "$OWNER/$1" ;; esac; }
repo_list() {  # name dir, one per line
  echo "new_ai_setup $KIT"
  echo "ops-controller $OPSC"
  if [ "$lane" = personal ]; then
    echo "ops-pc-agents $PCA"; echo "personal-planner $PLANNER"; echo "ops-hub $HUBREPO"
  else
    local r; for r in $(state_get work_repos); do echo "$r $PROJ/${r##*/}"; done
  fi
}
check_repos() {
  [ "$lane" = work ] && [ -z "$(state_get work_repos_asked)" ] && return 1
  local name dir hidden; hidden=" $(state_get repos_hidden) "
  while read -r name dir; do
    [ -d "$dir/.git" ] && continue
    [[ "$hidden" == *" ${name##*/} "* ]] || return 1
    gh repo view "$(full_name "$name")" --json name >/dev/null 2>&1 && return 1   # visible now: clone it
  done < <(repo_list)
  [ -d "$KIT/.git" ] && [ -d "$OPSC/.git" ]
}
plan_repos() {
  if [ "$lane" = personal ]; then
    echo "clone or update under ~/code: new_ai_setup, and into its projects/: ops-controller, ops-pc-agents, personal-planner, ops-hub"
  else
    echo "clone or update under ~/code: new_ai_setup, and into its projects/: ops-controller, plus the work repos you name"
  fi
}

do_repos() {
  local v name dir full hidden=""
  if [ "$lane" = work ] && [ -z "$(state_get work_repos_asked)" ]; then
    ask v "  Work repos to clone too, as owner/name separated by spaces (empty for none): "
    for full in $v; do
      [[ "$full" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ && ! "${full##*/}" =~ ^\.+$ ]] || { FIX="type each work repo as owner/name, then run again"; return 1; }
    done
    state_set work_repos "$v"; state_set work_repos_asked yes
  fi
  mkdir -p "$CODE"
  while read -r name dir; do
    full=$(full_name "$name"); name=${name##*/}
    if [ -d "$dir/.git" ]; then
      git -C "$dir" pull --ff-only -q || echo "  note: $name could not be fast-forwarded; left as it is"
    elif gh repo view "$full" --json name >/dev/null 2>&1; then
      echo "  cloning $full"
      gh repo clone "$full" "$dir" || { FIX="run: gh repo clone $full $dir (and read the error above)"; return 1; }
    elif [ "$name" = new_ai_setup ] || [ "$name" = ops-controller ]; then
      FIX="this GitHub account can't see $full: gh auth status shows who you are signed in as; sign in with the right one (gh auth login) or ask for access"
      return 1
    else
      echo "  ${Y}skipped${N}: $full (this GitHub account can't see it)"; hidden+="$name "
    fi
  done < <(repo_list)
  state_set repos_hidden "${hidden% }"
}

check_kit() { [ -d "$KIT/.git" ] && [ -n "$(state_get kit_sha)" ] && [ "$(state_get kit_sha)" = "$(git -C "$KIT" rev-parse HEAD 2>/dev/null)" ]; }
plan_kit() { echo "run the kit's ./setup.sh in ~/code/new_ai_setup (plugins and MCP servers)"; }
do_kit() {
  [ -x "$KIT/setup.sh" ] || { FIX="the kit is not cloned yet: run this script with --only repos"; return 1; }
  (cd "$KIT" && ./setup.sh) || { FIX="cd $KIT && ./setup.sh, read its error, fix it, then run again"; return 1; }
  state_set kit_sha "$(git -C "$KIT" rev-parse HEAD)"
}

check_claude() {
  grep -q '"oauthAccount"' "$HOME/.claude.json" 2>/dev/null && in_keychain claude-code oauth-token &&
    grep -qF "$MARK" "$PROFILE" 2>/dev/null
}
plan_claude() { echo "sign in to Claude Code in the browser, make its long-lived token (claude setup-token) and keep it in your keychain"; }

check_secrets() { [ -s "$SECRETS" ] && [ "$(stat -c %a "$SECRETS" 2>/dev/null)" = 600 ]; }
plan_secrets() { echo "make your secrets file ~/.config/ops/secrets.env from a names-only template (mode 0600) and open it in your editor"; }

check_coding() { [ "$(state_get coding_install)" = "$lane$uo" ] && linger_on; }
plan_coding() { echo "run ops-controller's ./install.sh --lane $lane$uo (agents, units, device key), then turn on linger"; }
do_coding() {
  local args=(--lane "$lane" --kit "$KIT"); [ "$user_only" = 1 ] && args+=(--user-only)
  [ -x "$OPSC/install.sh" ] || { FIX="ops-controller is not cloned yet: run this script with --only repos"; return 1; }
  (cd "$OPSC" && ./install.sh "${args[@]}") ||
    { FIX="cd $OPSC && ./install.sh ${args[*]}, read its failed: lines, fix them, then run again"; return 1; }
  state_set coding_install "$lane$uo"
  if ! linger_on; then
    loginctl enable-linger "$ME" || { FIX="run: sudo loginctl enable-linger $ME"; return 1; }
  fi
}

skip_pc_agents() {
  if [ "$lane" = work ]; then echo "work lane"
  elif [ ! -d "$PCA/.git" ] && [ "$dry" = 0 ]; then echo "ops-pc-agents is not cloned"
  else return 1; fi
}
pc_installed() {
  if [ -x "$PCA/install.sh" ]; then [ "$(state_get pc_install)" = yes ]
  else [ -d "$PCA/node_modules" ] && ops_pc device show >/dev/null 2>&1; fi
}
pc_canvas() { [ -f "$HOME/.local/share/ops-pc-agents/canvas-session.json" ]; }
pc_gclient() { in_keychain ops-pc-agents google-client; }
pc_mail() { [ -s "$HOME/.config/ops-pc-agents/mailboxes.json" ]; }
pc_kokoro() { [ "$user_only" = 1 ] || docker ps -a --format '{{.Names}}' 2>/dev/null | grep -qx kokoro; }
pc_concierge() { in_keychain ops-pc-agents access-client-id; }
pc_timers() { systemctl --user is-enabled ops-pc-canvas.timer >/dev/null 2>&1; }
PC_PIECES=(installed canvas gclient mail kokoro concierge timers)
check_pc_agents() {
  [ -d "$PCA/.git" ] || return 1
  local p; for p in "${PC_PIECES[@]}"; do "pc_$p" || return 1; done
}
plan_pc_agents() { echo "set up the PC agents: install, Canvas sign-in, Google client, mailboxes, Kokoro voice, concierge token, feed timers"; }

skip_hub() {
  if [ "$lane" = work ]; then echo "work lane"
  elif [ "$user_only" = 1 ]; then echo "--user-only: the PC's first user runs the hub"
  elif [ ! -d "$HUBREPO/.git" ] && [ "$dry" = 0 ]; then echo "ops-hub is not cloned"
  elif [ "$(state_get hub_owner)" = no ]; then echo "this user does not own the hub"
  else return 1; fi
}
pre_hub() {  # ask once, outside the skip check's subshell
  [ "$dry" = 0 ] && [ "$lane" = personal ] && [ "$user_only" = 0 ] && [ -d "$HUBREPO/.git" ] || return 0
  [ -n "$(state_get hub_owner)" ] && return 0
  local o; ask o "Do you (this OS user) own and deploy the ops-hub? [y/N] "
  case "$o" in [yY]*) o=yes ;; *) o=no ;; esac
  state_set hub_owner "$o"
}
check_hub() { [ "$(state_get hub_deployed)" = yes ]; }
plan_hub() {
  local a=""; [ -z "$(state_get hub_owner)" ] && a="ask whether you own the hub; if so, "
  echo "${a}sign in to Cloudflare (wrangler login), send the hub secrets from secrets.env, back up the database, apply migrations, deploy and check /health"
}

skip_website() {
  if [ "$lane" = work ]; then echo "work lane"
  elif [ "$user_only" = 1 ]; then echo "--user-only: the PC's first user runs the website"
  elif [ ! -d "$PLANNER/.git" ] && [ "$dry" = 0 ]; then echo "personal-planner is not cloned"
  else return 1; fi
}
web_missing() { local n; for n in "${WEB_NAMES[@]}"; do env_has "$PLANNER/.env" "$n" || printf '%s\n' "$n"; done; }
check_website() { [ -z "$(web_missing)" ] && [ "$(state_get website_built)" = yes ]; }
plan_website() { echo "check the website's .env has ${WEB_NAMES[*]} (names only) and rebuild its container"; }

check_device() { [ -x "$OPSC/bin/opsctl" ] && "$OPSC/bin/opsctl" status 2>/dev/null | grep -q "registered as"; }
plan_device() { echo "show this user's device id $(dev_name), lane $lane and public key, open the website's Devices page, and link the device once you register it"; }

plan_finish() { echo "print a summary of every step and opsctl status"; }
finish_report() {
  line finish "summary"
  local s st
  for s in "${STEPS[@]}"; do
    [ "$s" = finish ] && continue
    st=$(state_get "$s")
    case "$st" in done|skipped) ;; *) st="needs you" ;; esac
    [ -n "$(state_get "${s}_needs")" ] && st="needs you: $(state_get "${s}_needs")"
    printf '  %-10s %s\n' "$s" "$st"
  done
  if [ -x "$OPSC/bin/opsctl" ]; then echo "opsctl status:"; "$OPSC/bin/opsctl" status | sed 's/^/  /'; fi
}

# ---- the run --------------------------------------------------------------------------------------------------
selected() {
  local s on=1; [ -n "$from" ] && on=0
  for s in "${STEPS[@]}"; do
    [ "$s" = "$from" ] && on=1
    if [ -n "$only" ]; then [ "$s" = "$only" ] && echo "$s"; elif [ "$on" = 1 ]; then echo "$s"; fi
  done
}
step_no() { local i=0 s; for s in "${STEPS[@]}"; do i=$((i + 1)); [ "$s" = "$1" ] && { echo "$i"; return; }; done; }
line() { printf '[%2d/%d] %s: %s\n' "$(step_no "$1")" "${#STEPS[@]}" "$1" "$2"; }

run_step() {
  local s=$1 f=${1//-/_} why
  if declare -F "pre_$f" >/dev/null; then "pre_$f"; fi
  if declare -F "skip_$f" >/dev/null && why=$("skip_$f"); then
    line "$s" "${Y}skipped${N} ($why)"; state_set "$s" skipped; return 0
  fi
  if [ "$s" = finish ]; then
    if [ "$dry" = 1 ]; then line "$s" "would $(plan_finish)"; else finish_report; fi
    return 0
  fi
  if "check_$f"; then line "$s" "${G}done${N}"; state_set "$s" "done"; return 0; fi
  if [ "$dry" = 1 ]; then line "$s" "would $("plan_$f")"; return 0; fi
  line "$s" "$("plan_$f")"
  FIX=""
  if declare -F "do_$f" >/dev/null && "do_$f" && "check_$f"; then
    line "$s" "${G}done${N}"; state_set "$s" "done"; return 0
  fi
  state_set "$s" failed
  echo "${R}failed${N}: $s"
  printf '%s\n' "${FIX:-read the error above, fix it}" | sed '/^$/d; s/^/fix: /'
  echo "Then run the same command again: it continues from $s."
  return 1
}

for s in $(selected); do run_step "$s" || exit 1; done
