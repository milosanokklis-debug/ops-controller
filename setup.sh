#!/usr/bin/env bash
# One interactive setup for this OS user: tools, sign-ins, clones, secrets, Cloudflare, the coding setup, the PC
# agents, the website, the hub and the device. Run it as each user, on a new PC or an existing one. Nothing needs to
# be cloned first:
#
#   gh auth login --hostname github.com --git-protocol https --web
#   bash <(gh api repos/milosanokklis-debug/ops-controller/contents/setup.sh -H 'Accept: application/vnd.github.raw')
#
# Flags: --lane personal|work (asked if missing), --user-only (another user already set up this PC: skip the PC
# owner's pieces), --dry-run (print the plan, change nothing), --only <step>, --from <step>.
# Every step checks first and says "done" when there is nothing to do, says in one line what it does, does it,
# checks again, and on failure prints the exact fix and stops; the next run continues there. Progress (step names and
# yes/no answers, never a value) is kept in ~/.config/ops/setup.state. Secrets go only to the keyring (or 0600 files
# under ~/.config/ops when there is none), the website's .env and wrangler; nothing prints them.
# Step by step: docs/setup-user.md.
set -uo pipefail

STEPS=(tools github repos store claude secrets coding cloudflare pc-agents website hub webhook google email device finish)
OWNER=milosanokklis-debug
DOMAIN=milovonklis.cc
HUB_URL=https://hub.$DOMAIN
WEB_URL=https://golem.$DOMAIN
WEB_OPS=$WEB_URL/ops
ME=${USER:-$(id -un)}
CODE=${OPS_CODE_DIR:-$HOME/code}
OPSC=$CODE/ops-controller
PCA=$CODE/ops-pc-agents
PLANNER=$CODE/personal-planner
HUBREPO=$CODE/ops-hub
OPSDIR=$HOME/.config/ops
STATE=$OPSDIR/setup.state
SECRETS=$OPSDIR/secrets.env
CACHE=$OPSDIR/cloudflare.json
PROFILE=$HOME/.profile
KEYRING_TIMEOUT=${OPS_SETUP_KEYRING_TIMEOUT:-5}
GEN_SECRETS=(LINK_SECRET GITHUB_WEBHOOK_SECRET MCP_TOKEN_PERSONAL MCP_TOKEN_WORK REPLAN_SECRET)
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd)
if [ -n "$here" ] && [ -f "$here/setup/cf.py" ]; then HELP=$here/setup; else HELP=$OPSC/setup; fi

usage() {
  cat <<EOF
usage: setup.sh [--lane personal|work] [--user-only] [--dry-run] [--only <step>] [--from <step>]
steps: ${STEPS[*]}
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
      [ -n "${2:-}" ] || { echo "setup: $1 needs a step name; the steps are: ${STEPS[*]}" >&2; exit 2; }
      if [ "$1" = --only ]; then only=$2; else from=$2; fi
      shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "setup: unknown flag $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

is_step() { local s; for s in "${STEPS[@]}"; do [ "$s" = "$1" ] && return 0; done; return 1; }
if [ -n "$only" ] && [ -n "$from" ]; then echo "setup: use --only or --from, not both; the steps are: ${STEPS[*]}" >&2; exit 2; fi
for v in "$only" "$from"; do
  if [ -n "$v" ] && ! is_step "$v"; then
    echo "setup: unknown step '$v'; the steps are: ${STEPS[*]}" >&2; exit 2
  fi
done

if [ -t 1 ]; then G=$'\e[32m' R=$'\e[31m' Y=$'\e[33m' N=$'\e[0m'; else G="" R="" Y="" N=""; fi

# ask VAR "question": one visible line from stdin; empty when nothing is typed.
ask() { local __v=""; printf '%s' "$2"; IFS= read -r __v || true; [ -t 0 ] || echo; printf -v "$1" '%s' "$__v"; }
# ask_secret VAR "question": one hidden line from stdin (not echoed on a terminal); never printed.
ask_secret() { local __v=""; printf '%s' "$2"; IFS= read -rs __v || true; echo; printf -v "$1" '%s' "$__v"; }
# wait_done "what to do": waits until the owner types done (or y); 1 when they type anything else.
wait_done() { local v; ask v "  $1 Type done when it is done: "; case "$v" in done|DONE|Done|y|yes) return 0 ;; esac; return 1; }

if [ -z "$lane" ]; then ask lane "Which lane is this user, personal or work? "; fi
case "$lane" in
  personal|work) ;;
  *) echo "setup: --lane personal|work is needed (got '${lane}')" >&2; exit 2 ;;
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
owner_pc() { [ "$lane" = personal ] && [ "$user_only" = 0 ]; }
not_owner_pc() {  # why the PC owner's pieces do not apply to this user; 1 when they do
  if [ "$lane" = work ]; then echo "work lane"
  elif [ "$user_only" = 1 ]; then echo "--user-only: the PC's first user does this"
  else return 1; fi
}
linger_on() { [ "$(loginctl show-user "$ME" --property=Linger --value 2>/dev/null)" = yes ]; }
dev_name() {
  local u h
  u=$(printf '%s' "$ME" | tr 'A-Z' 'a-z' | sed 's/[^a-z0-9._-]\{1,\}/-/g; s/^-*//; s/-*$//')
  h=$(uname -n | cut -d. -f1 | tr 'A-Z' 'a-z' | sed 's/[^a-z0-9-]\{1,\}/-/g; s/^-*//; s/-*$//')
  printf '%s@%s' "${u:-user}" "${h:-device}"
}
helper() { [ -f "$HELP/$1" ] || { echo "setup: $HELP/$1 is missing; run with --only repos first" >&2; return 1; }; python3 "$HELP/$1" "${@:2}"; }

# ---- the steps: skip_X (prints why, when it does not apply), check_X (0 = done), plan_X, do_X --------------------

tools_needed() {
  local t=(git gh python3 curl openssl node npm npx claude)
  owner_pc && t+=(docker)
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
    gh) [ "$pm" = apt ] && { echo "install gh (GitHub's apt repo): https://github.com/cli/cli/blob/trunk/docs/install_linux.md"; return; } ;;
    node|npm|npx) pkg="nodejs npm" ;;
    docker) [ "$pm" = apt ] && pkg=docker.io || pkg=docker ;;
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
    gh auth login --hostname github.com --git-protocol https --web </dev/null ||
      { FIX="run: gh auth login --hostname github.com --git-protocol https --web"; return 1; }
  fi
  gh auth setup-git </dev/null || { FIX="run: gh auth setup-git"; return 1; }
  local v k
  for k in user.name user.email; do
    [ -n "$(git config --global --get "$k" 2>/dev/null)" ] && continue
    if [ "$k" = user.name ]; then ask v "  Your name for git commits: "; else ask v "  Your email for git commits: "; fi
    [ -n "$v" ] || { FIX="run: git config --global $k \"<your ${k#user.}>\""; return 1; }
    git config --global "$k" "$v" || { FIX="run: git config --global $k \"<your ${k#user.}>\""; return 1; }
  done
}

full_name() { case "$1" in */*) echo "$1" ;; *) echo "$OWNER/$1" ;; esac; }
repo_list() {  # owner/name dir, one per line
  echo "ops-controller $OPSC"
  if [ "$lane" = personal ]; then
    echo "ops-hub $HUBREPO"; echo "ops-pc-agents $PCA"; echo "personal-planner $PLANNER"
  else
    local r; for r in $(state_get work_repos); do echo "$r $CODE/${r##*/}"; done
  fi
}
check_repos() {
  [ "$lane" = work ] && [ -z "$(state_get work_repos_asked)" ] && return 1
  local name dir hidden; hidden=" $(state_get repos_hidden) "
  while read -r name dir; do
    [ -d "$dir/.git" ] && continue
    [[ "$hidden" == *" ${name##*/} "* ]] || return 1
    gh repo view "$(full_name "$name")" --json name </dev/null >/dev/null 2>&1 && return 1   # visible now: clone it
  done < <(repo_list)
  [ -d "$OPSC/.git" ]
}
plan_repos() {
  if [ "$lane" = personal ]; then echo "clone or update under ~/code: ops-controller ops-hub ops-pc-agents personal-planner"
  else echo "clone or update under ~/code: ops-controller, plus the work repos you name"; fi
}
do_repos() {
  local v name dir full hidden=""
  if [ "$lane" = work ] && [ -z "$(state_get work_repos_asked)" ]; then
    ask v "  Work repos to clone too, as owner/name separated by spaces (empty for none): "
    local list; read -ra list <<< "$v"
    for full in "${list[@]}"; do
      [[ "$full" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ && ! "${full##*/}" =~ ^\.+$ ]] || { FIX="type each work repo as owner/name, then run again"; return 1; }
      [ "${full##*/}" != ops-controller ] || { FIX="ops-controller is cloned already; leave it out of the work repos"; return 1; }
    done
    state_set work_repos "$v"; state_set work_repos_asked yes
  fi
  mkdir -p "$CODE"
  while read -r name dir; do
    full=$(full_name "$name"); name=${name##*/}
    if [ -d "$dir/.git" ]; then
      git -C "$dir" pull --ff-only -q </dev/null || echo "  note: $name could not be fast-forwarded; left as it is"
    elif gh repo view "$full" --json name </dev/null >/dev/null 2>&1; then
      echo "  cloning $full"
      gh repo clone "$full" "$dir" </dev/null || { FIX="run: gh repo clone $full $dir (and read the error above)"; return 1; }
    elif [ "$name" = ops-controller ]; then
      FIX="this GitHub account can't see $full: gh auth status shows who you are signed in as; sign in with the right one (gh auth login) or ask for access"
      return 1
    else
      echo "  ${Y}skipped${N}: $full (this GitHub account can't see it)"; hidden+="$name "
    fi
  done < <(repo_list)
  state_set repos_hidden "${hidden% }"
}

check_store() { case "$(state_get secret_store)" in keyring|file) return 0 ;; esac; return 1; }
plan_store() { echo "find out in ${KEYRING_TIMEOUT}s whether this user's keyring answers; if not, offer to install one or keep secrets in 0600 files under ~/.config/ops"; }
do_store() { FIX="not built yet"; return 1; }

check_claude() { return 1; }
plan_claude() { echo "sign in to Claude Code in the browser, make its long-lived token (claude setup-token), paste it at a hidden prompt and keep it in the secret store; ~/.profile loads it"; }
do_claude() { FIX="not built yet"; return 1; }

skip_secrets() { not_owner_pc; }
check_secrets() { return 1; }
plan_secrets() { echo "make the missing ones of ${GEN_SECRETS[*]} with openssl rand -hex 32 in ~/.config/ops/secrets.env (0600, existing values kept)"; }
do_secrets() { FIX="not built yet"; return 1; }

check_coding() { [ "$(state_get coding_install)" = "$lane$uo" ] && linger_on; }
plan_coding() { echo "run ops-controller's ./install.sh --lane $lane$uo (agents, units, device key), then turn on linger; this user's device is $(dev_name)"; }
do_coding() { FIX="not built yet"; return 1; }

skip_cloudflare() { not_owner_pc; }
check_cloudflare() { return 1; }
plan_cloudflare() { echo "sign in to the cloudflare API once (a token you make in the dashboard, pasted hidden), read the account, zone, Access team and the AUD of golem, ops-hub, ops-pc concierge and ops-pc tts, check the tunnel routes, and create the service token and Service Auth policy planner-concierge and ops-pc-concierge if missing"; }
do_cloudflare() { FIX="not built yet"; return 1; }

skip_pc_agents() {
  if [ "$lane" = work ]; then echo "work lane"
  elif [ ! -d "$PCA/.git" ] && [ "$dry" = 0 ]; then echo "ops-pc-agents is not cloned"
  else return 1; fi
}
check_pc_agents() { return 1; }
plan_pc_agents() { echo "run ops-pc-agents' ./install.sh --lane personal$uo, put the concierge's AUD into its concierge.env, then the Canvas, Google client and mailbox sign-ins and the Kokoro voice"; }
do_pc_agents() { FIX="not built yet"; return 1; }

skip_website() {
  not_owner_pc && return 0
  if [ ! -d "$PLANNER/.git" ] && [ "$dry" = 0 ]; then echo "personal-planner is not cloned"; else return 1; fi
}
check_website() { return 1; }
plan_website() { echo "fill the website's .env from the names in its .env.example (existing values kept, Cloudflare values read, the rest asked hidden), back it up first, keep the rollback image and rebuild it"; }
do_website() { FIX="not built yet"; return 1; }

hub_owner_no() { [ "$(state_get hub_owner)" = no ] && echo "this user does not own the hub"; }
skip_hub() {
  not_owner_pc && return 0
  if [ ! -d "$HUBREPO/.git" ] && [ "$dry" = 0 ]; then echo "ops-hub is not cloned"; else hub_owner_no; fi
}
pre_hub() {  # ask once, outside the skip check's subshell
  [ "$dry" = 0 ] && owner_pc && [ -d "$HUBREPO/.git" ] || return 0
  [ -n "$(state_get hub_owner)" ] && return 0
  local o; ask o "Do you (this OS user) own and deploy the ops-hub? [Y/n] "
  case "$o" in [nN]*) o=no ;; *) o=yes ;; esac
  state_set hub_owner "$o"
}
check_hub() { return 1; }
plan_hub() { echo "sign in to Cloudflare for wrangler, wrangler secret put each hub secret from secrets.env and ACCESS_AUD, back up the database, apply migrations, deploy and check /health"; }
do_hub() { FIX="not built yet"; return 1; }

skip_webhook() { not_owner_pc || hub_owner_no; }
check_webhook() { return 1; }
plan_webhook() { echo "add the GitHub webhook $HUB_URL/p/github (pull requests, the generated secret) to each cloned repo with gh api"; }
do_webhook() { FIX="not built yet"; return 1; }

skip_google() { not_owner_pc; }
check_google() { [ "$(state_get google_uris)" = yes ]; }
plan_google() { echo "show the four Google OAuth redirect URIs to add to the planner's OAuth client, open the console and wait for done"; }
do_google() { FIX="not built yet"; return 1; }

skip_email() { not_owner_pc || hub_owner_no; }
check_email() { return 1; }
plan_email() { echo "add your address as an Email Routing destination for $DOMAIN and wait until you click the verification link"; }
do_email() { FIX="not built yet"; return 1; }

check_device() { return 1; }
plan_device() { echo "show this user's device id $(dev_name), lane $lane and public key, open the website's Devices page, and link the device once you register it"; }
do_device() { FIX="not built yet"; return 1; }

plan_finish() { echo "print a summary of every step: done, skipped or needs you"; }
finish_report() { :; }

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
  if "do_$f" && "check_$f"; then
    line "$s" "${G}done${N}"; state_set "$s" "done"; return 0
  fi
  state_set "$s" failed
  echo "${R}failed${N}: $s"
  printf '%s\n' "${FIX:-read the error above, fix it}" | sed '/^$/d; s/^/fix: /'
  echo "Then run the same command again: it continues from $s."
  return 1
}

for s in $(selected); do run_step "$s" || exit 1; done
