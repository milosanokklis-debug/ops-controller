#!/usr/bin/env bash
# One interactive setup for this OS user: tools, sign-ins, clones, secrets, Cloudflare, the coding setup, the PC
# agents, the website, the hub and the device. Run it as each user, on a new PC or an existing one. Nothing needs to
# be cloned first:
#
#   gh auth login --hostname github.com --git-protocol https --web
#   bash <(gh api repos/milosanokklis-debug/ops-controller/contents/setup.sh -H 'Accept: application/vnd.github.raw')
#
# Flags: --lane personal|work (asked if missing), --user-only (another user already set up this PC: skip the PC
# owner's pieces), --dry-run (print the plan, change nothing), --only <step>, --from <step>, --github OWNER/REPO=LOGIN
# (repeatable; OWNER/*=LOGIN for every repo of an owner: the GitHub account jobs use there, passed to ./install.sh).
# Every step checks first and says "done" when there is nothing to do, says in one line what it does, does it,
# checks again, and on failure prints the exact fix and stops; the next run continues there. Progress (step names and
# yes/no answers, never a value) is kept in ~/.config/ops/setup.state. Secrets go only to the keyring (or 0600 files
# under ~/.config/ops when there is none), the website's .env and wrangler; nothing prints them.
# Step by step: docs/setup-user.md.
set -uo pipefail

STEPS=(tools github repos store claude secrets coding cloudflare qol-agents website hub webhook google device email finish)
OWNER=milosanokklis-debug
DOMAIN=${OPS_DOMAIN:-example.com}   # your Cloudflare zone: export OPS_DOMAIN=<your domain> before running
export OPS_DOMAIN=$DOMAIN
HUB_URL=https://hub.$DOMAIN
WEB_URL=https://golem.$DOMAIN
WEB_OPS=$WEB_URL/ops
ME=${USER:-$(id -un)}
CODE=${OPS_CODE_DIR:-$HOME/code}
OPSC=$CODE/ops-controller
PCA=$CODE/ops-qol-agents
LEGACY_PCA=$CODE/ops-pc-agents   # the checkout before the rename; the repos step moves it
PLANNER=$CODE/personal-planner
HUBREPO=$CODE/ops-hub
OPSDIR=${XDG_CONFIG_HOME:-$HOME/.config}/ops   # the same base opsctl reads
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
                [--github OWNER/REPO=LOGIN | --github OWNER/*=LOGIN ...]
steps: ${STEPS[*]}
EOF
}

lane="" user_only=0 dry=0 only="" from="" github=()
add_github() {  # the same check as opsctl setup: OWNER/REPO=LOGIN or OWNER/*=LOGIN
  [[ "$1" =~ ^[A-Za-z0-9_.-]+/(\*|[A-Za-z0-9_.-]+)=[A-Za-z0-9][A-Za-z0-9-]{0,38}$ ]] ||
    { echo "setup: --github takes OWNER/REPO=LOGIN or OWNER/*=LOGIN, not '$1'" >&2; exit 2; }
  github+=("$1")
}
while [ $# -gt 0 ]; do
  case "$1" in
    --github) [ -n "${2:-}" ] || { echo "setup: --github needs OWNER/REPO=LOGIN" >&2; exit 2; }
      add_github "$2"; shift ;;
    --github=*) add_github "${1#--github=}" ;;
    --lane) lane=${2:-}; shift ;;
    --lane=*) lane=${1#--lane=} ;;
    --user-only) user_only=1 ;;
    --dry-run) dry=1 ;;
    --only|--from)
      [ -n "${2:-}" ] || { echo "setup: $1 needs a step name; the steps are: ${STEPS[*]}" >&2; exit 2; }
      v=$2; [ "$v" = pc-agents ] && v=qol-agents   # the step's name before the rename
      if [ "$1" = --only ]; then only=$v; else from=$v; fi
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
sys_off() { local u; for u in "$@"; do systemctl is-enabled "$u" </dev/null >/dev/null 2>&1 || printf ' %s' "$u"; done; }
need_sys() {  # the system units that start the stack at boot; enabling them needs root, so the owner runs it
  local off; off=$(sys_off "$@")
  [ -z "$off" ] || { FIX="run: sudo systemctl enable --now${off} (so the stack starts after a reboot), then run again"; return 1; }
}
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
    echo "ops-hub $HUBREPO"; echo "ops-qol-agents $PCA"; echo "personal-planner $PLANNER"
  else
    local r; for r in $(state_get work_repos); do echo "$r $CODE/${r##*/}"; done
  fi
}
check_repos() {
  [ "$lane" = work ] && [ -z "$(state_get work_repos_asked)" ] && return 1
  [ "$lane" = personal ] && [ -d "$LEGACY_PCA/.git" ] && [ ! -L "$LEGACY_PCA" ] && [ ! -e "$PCA" ] && return 1
  local name dir hidden; hidden=" $(state_get repos_hidden) "
  while read -r name dir; do
    [ -d "$dir/.git" ] && continue
    [[ "$hidden" == *" ${name##*/} "* ]] || return 1
    gh repo view "$(full_name "$name")" --json name </dev/null >/dev/null 2>&1 && return 1   # visible now: clone it
  done < <(repo_list)
  [ -d "$OPSC/.git" ]
}
plan_repos() {
  if [ "$lane" = personal ]; then echo "clone or update under ~/code: ops-controller ops-hub ops-qol-agents personal-planner"
  else echo "clone or update under ~/code: ops-controller, plus the work repos you name"; fi
}
migrate_pca() {  # moves the checkout from before the rename, leaves a symlink, points a GitHub origin at the new name
  local url
  { [ -L "$LEGACY_PCA" ] || [ ! -d "$LEGACY_PCA/.git" ]; } && return 0
  if [ -e "$PCA" ] || [ -L "$PCA" ]; then echo "  ${Y}warning${N}: both $LEGACY_PCA and $PCA exist; left as they are"; return 0; fi
  mv "$LEGACY_PCA" "$PCA" || { FIX="move it by hand: mv $LEGACY_PCA $PCA && ln -s $PCA $LEGACY_PCA, then run again"; return 1; }
  ln -s "$PCA" "$LEGACY_PCA" || { FIX="run: ln -s $PCA $LEGACY_PCA, then run again"; return 1; }
  echo "  moved $LEGACY_PCA to $PCA (a symlink is left at the old path)"
  url=$(git -C "$PCA" config --get remote.origin.url </dev/null) || return 0
  if [[ "$url" =~ ^(.*github\.com[:/][^/]+/)ops-pc-agents(\.git)?/*$ ]]; then
    git -C "$PCA" remote set-url origin "${BASH_REMATCH[1]}ops-qol-agents.git" </dev/null ||
      { FIX="point $PCA's origin at the ops-qol-agents repo (git -C $PCA remote set-url origin <its URL>)"; return 1; }
    echo "  origin now names ops-qol-agents"
  fi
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
  if [ "$lane" = personal ]; then migrate_pca || return 1; fi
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

# ---- secret store: the keyring when it answers, else 0600 files under ~/.config/ops ------------------------------
skind() { state_get secret_store; }
sfile() { case "$1/$2" in claude-code/oauth-token) echo "$OPSDIR/claude-token" ;; *) echo "$OPSDIR/$2" ;; esac; }
store_get() {  # the value on stdout, for a pipe only
  if [ "$(skind)" = file ]; then cat "$(sfile "$1" "$2")" 2>/dev/null
  else timeout -k 1 "$KEYRING_TIMEOUT" secret-tool lookup service "$1" account "$2" </dev/null 2>/dev/null; fi
}
store_has() { local v; v=$(store_get "$1" "$2"); [ -n "$v" ]; }
store_put() {  # the value on stdin
  if [ "$(skind)" = file ]; then
    local f; f=$(sfile "$1" "$2")
    mkdir -p "$OPSDIR" && chmod 700 "$OPSDIR" && (umask 077 && cat > "$f") && chmod 600 "$f"
  else
    timeout -k 1 "$KEYRING_TIMEOUT" secret-tool store --label="$1 $2" service "$1" account "$2"
  fi
}
keyring_answers() {
  printf probe | timeout -k 1 "$KEYRING_TIMEOUT" secret-tool store --label="ops setup probe" service ops-setup account probe >/dev/null 2>&1 &&
    [ "$(timeout -k 1 "$KEYRING_TIMEOUT" secret-tool lookup service ops-setup account probe </dev/null 2>/dev/null)" = probe ]
}

check_store() { case "$(skind)" in keyring|file) return 0 ;; esac; return 1; }
plan_store() { echo "find out in ${KEYRING_TIMEOUT}s whether this user's keyring answers; if not, offer to install one or keep secrets in 0600 files under ~/.config/ops"; }
do_store() {
  local v
  if have secret-tool && keyring_answers; then
    echo "  the keyring answers: secrets go there"; state_set secret_store keyring; return 0
  fi
  echo "  No keyring answered within ${KEYRING_TIMEOUT}s (secret-tool is missing, or this session has no Secret Service)."
  echo "  To use a keyring, install one, log out and in, then run this again:"
  echo "    sudo apt install gnome-keyring libsecret-tools"
  ask v "  Keep this user's secrets in 0600 files under ~/.config/ops instead? [Y/n] "
  case "$v" in [nN]*) FIX="run: sudo apt install gnome-keyring libsecret-tools, log out and in, then run again"; return 1 ;; esac
  state_set secret_store file
  echo "  secrets go to 0600 files under ~/.config/ops"
}

MARK="# >>> ops setup: Claude Code token >>>"
claude_signed_in() { grep -q '"oauthAccount"' "$HOME/.claude.json" 2>/dev/null; }
# The login snippet names the token file's resolved path (an unexported XDG_CONFIG_HOME is not there at login); a
# snippet from an older run counts when the path is the default one.
profile_loads() {
  grep -qF "$MARK" "$PROFILE" 2>/dev/null && { [ "$OPSDIR" = "$HOME/.config/ops" ] || grep -qF "$OPSDIR/claude-token" "$PROFILE"; }
}
check_claude() { check_store && claude_signed_in && store_has claude-code oauth-token && profile_loads; }
plan_claude() { echo "sign in to Claude Code in the browser, make its long-lived token (claude setup-token), paste it at a hidden prompt and keep it in the secret store; ~/.profile loads it"; }
do_claude() {
  check_store || { FIX="run this script with --only store first"; return 1; }
  if ! claude_signed_in; then
    echo "  A browser window opens: sign in with this user's Claude account."
    claude auth login </dev/null || { FIX="run: claude auth login"; return 1; }
  fi
  if ! store_has claude-code oauth-token; then
    if { : >/dev/tty; } 2>/dev/null; then
      echo "  Claude now makes a long-lived token for the agents (the browser opens once more). Copy the token it prints."
      claude setup-token </dev/tty >/dev/tty 2>&1 || { FIX="run: claude setup-token"; return 1; }
    else
      echo "  Run claude setup-token in a terminal and copy the token it prints."
    fi
    local tok
    ask_secret tok "  Paste the token (it starts with sk-ant-oat01-; not shown): "
    if [[ "$tok" != sk-ant-oat01-* ]] || [ "${#tok}" -lt 80 ]; then
      FIX="that is not a setup-token (it starts with sk-ant-oat01- and is about 100 characters): run again and paste the whole token"
      return 1
    fi
    echo "  got sk-ant-oat01-... (${#tok} characters)"
    printf '%s' "$tok" | store_put claude-code oauth-token || { FIX="the token could not be stored: run again"; return 1; }
    tok=""
  fi
  if ! profile_loads; then   # loads the token at login; no value in this file
    sed "s|@TOKFILE@|$OPSDIR/claude-token|g" >> "$PROFILE" <<'EOF'

# >>> ops setup: Claude Code token >>>
if [ -z "${CLAUDE_CODE_OAUTH_TOKEN:-}" ]; then
  if [ -r "@TOKFILE@" ]; then
    CLAUDE_CODE_OAUTH_TOKEN="$(cat "@TOKFILE@")"
  elif command -v secret-tool >/dev/null 2>&1; then
    CLAUDE_CODE_OAUTH_TOKEN="$(timeout 5 secret-tool lookup service claude-code account oauth-token 2>/dev/null)"
  fi
  if [ -n "$CLAUDE_CODE_OAUTH_TOKEN" ]; then export CLAUDE_CODE_OAUTH_TOKEN; else unset CLAUDE_CODE_OAUTH_TOKEN; fi
fi
# <<< ops setup <<<
EOF
    echo "  ~/.profile now loads CLAUDE_CODE_OAUTH_TOKEN at login (log out and in once)."
    [ -f "$HOME/.bash_profile" ] && echo "  note: you have ~/.bash_profile, so bash skips ~/.profile at login; add the line  . ~/.profile  to it."
  fi
  return 0
}

skip_secrets() { not_owner_pc; }
check_secrets() {
  [ -f "$SECRETS" ] && [ "$(stat -c %a "$SECRETS" 2>/dev/null)" = 600 ] && [ -f "$HELP/envfill.py" ] &&
    helper envfill.py has --file "$SECRETS" "${GEN_SECRETS[@]}" </dev/null
}
plan_secrets() { echo "make the missing ones of ${GEN_SECRETS[*]} with openssl rand -hex 32 in ~/.config/ops/secrets.env (0600, existing values kept)"; }
do_secrets() {
  mkdir -p "$OPSDIR" && chmod 700 "$OPSDIR" || { FIX="run: mkdir -p $OPSDIR"; return 1; }
  helper envfill.py gen --file "$SECRETS" "${GEN_SECRETS[@]}" </dev/null || { FIX="could not write $SECRETS"; return 1; }
  chmod 600 "$SECRETS"
}

gh_args() { local g; for g in "${github[@]}"; do printf ' --github %s' "$g"; done; }
check_coding() { [ "$(state_get coding_install)" = "$lane$uo$(gh_args)" ] && linger_on; }
plan_coding() { echo "run ops-controller's ./install.sh --lane $lane$uo$(gh_args) (agents, units, device key), then turn on linger; this user's device is $(dev_name)"; }
do_coding() {
  local args=(--lane "$lane") g; [ "$user_only" = 1 ] && args+=(--user-only)
  for g in "${github[@]}"; do args+=(--github "$g"); done
  [ -x "$OPSC/install.sh" ] || { FIX="ops-controller is not cloned yet: run this script with --only repos"; return 1; }
  (cd "$OPSC" && ./install.sh "${args[@]}" </dev/null) ||
    { FIX="cd $OPSC && ./install.sh ${args[*]}, read its failed: lines, fix them, then run again"; return 1; }
  state_set coding_install "$lane$uo$(gh_args)"
  if ! linger_on; then
    loginctl enable-linger "$ME" </dev/null || { FIX="run: sudo loginctl enable-linger $ME"; return 1; }
  fi
}

cf() { store_get ops-setup cloudflare-api-token | helper cf.py "$@"; }   # the API token is the helper's first stdin line
cf_args() { echo --cache "$CACHE" --planner-env "$PLANNER/.env" --pca "$PCA" --store "$(skind)"; }
cf_opsctl() { [ -x "$OPSC/bin/opsctl" ] && echo --opsctl "$OPSC/bin/opsctl"; }
pc_token_set() { [ -x "$PCA/bin/ops-pc" ] && pc_run concierge status </dev/null 2>/dev/null | grep -q "access token: set"; }
skip_cloudflare() { not_owner_pc; }
check_cloudflare() {
  check_store && store_has ops-setup cloudflare-api-token && [ "$(state_get cf_applied)" = yes ] &&
    [ -f "$HELP/cf.py" ] && helper cf.py cached --cache "$CACHE" </dev/null &&
    helper envfill.py has --file "$PLANNER/.env" CONCIERGE_ACCESS_CLIENT_ID CONCIERGE_ACCESS_CLIENT_SECRET \
      OPS_HUB_ACCESS_CLIENT_ID OPS_HUB_ACCESS_CLIENT_SECRET ACCESS_SERVICE_CLIENT_IDS </dev/null &&
    pc_token_set
}
plan_cloudflare() { echo "sign in to the cloudflare API once (a token you make in the dashboard, pasted hidden), read the account, zone, Access team and the AUD of golem, ops-hub, ops-pc concierge and ops-pc tts, check the tunnel routes, and create the service token and Service Auth policy planner-concierge, ops-pc-concierge, planner-hub (the website's token for the hub, on the ops-hub app) and opsctl-planner (the listener's token for the website's job-attachment routes, on the golem app: its id goes into ACCESS_SERVICE_CLIENT_IDS in the website env and its secret into this user's keyring with opsctl planner-token set, never printed) if missing"; }
do_cloudflare() {
  local t st n s ans rotate="" rc
  check_store || { FIX="run this script with --only store first"; return 1; }
  if ! store_has ops-setup cloudflare-api-token; then
    echo "  Make a Cloudflare API token once (opening https://dash.cloudflare.com/profile/api-tokens):"
    echo "    Create Token -> Create Custom Token, permissions:"
    echo "      Account | Access: Apps and Policies | Edit"
    echo "      Account | Access: Service Tokens | Edit"
    echo "      Account | Zero Trust | Read"
    echo "      Account | Email Routing Addresses | Edit"
    echo "      Zone | DNS | Read                  (zone $DOMAIN)"
    echo "      Zone | Email Routing Rules | Edit  (zone $DOMAIN)"
    xdg-open https://dash.cloudflare.com/profile/api-tokens </dev/null >/dev/null 2>&1 || true
    ask_secret t "  Paste the API token (not shown): "
    [ -n "$t" ] || { FIX="make the API token above, then run again and paste it"; return 1; }
    printf '%s\n' "$t" | helper cf.py verify || { FIX="Cloudflare refused that token: make it again with the permissions above"; return 1; }
    printf '%s' "$t" | store_put ops-setup cloudflare-api-token || { FIX="the token could not be stored: run again"; return 1; }
    t=""
  fi
  # shellcheck disable=SC2046
  cf read $(cf_args) || { FIX="read the cloudflare: line above, fix the token's permissions or the dashboard, then run again"; return 1; }
  # shellcheck disable=SC2046
  st=$(cf tokens $(cf_args)) || { FIX="read the cloudflare: line above, then run again"; return 1; }
  while read -r n s <&3; do
    [ "$s" = unstored ] || continue
    ask ans "  Service token $n exists but its secret is not on this PC. Rotate it (the old secret stops working)? [y/N] "
    case "$ans" in [yY]*) rotate+="$n," ;; esac
  done 3<<< "$st"
  # shellcheck disable=SC2046
  cf apply $(cf_args) $(cf_opsctl) --rotate "${rotate%,}"; rc=$?
  [ "$rc" = 4 ] && { FIX="run again and answer y to rotate the token named above"; return 1; }
  [ "$rc" = 5 ] && { FIX="add the policy named above to that app in the dashboard, then run again"; return 1; }
  [ "$rc" = 0 ] || { FIX="read the cloudflare: line above, then run again"; return 1; }
  state_set cf_applied yes
}

# ops-qol-agents' dirs, or the ones from before the rename until its first command moves them (and leaves a symlink).
qol_dir() { local d=$HOME/$1/ops-qol-agents; [ ! -e "$d" ] && [ -d "$HOME/$1/ops-pc-agents" ] && d=$HOME/$1/ops-pc-agents; echo "$d"; }
QOL_CONFIG=$(qol_dir .config) QOL_DATA=$(qol_dir .local/share)
CENV=$QOL_CONFIG/concierge.env
pc_run() { if [ "$(skind)" = file ]; then (cd "$PCA" && OPS_PC_SECRET_STORE="file" ./bin/ops-pc "$@"); else (cd "$PCA" && ./bin/ops-pc "$@"); fi; }
pc_secret() {
  local svc
  if [ "$(skind)" != file ]; then
    for svc in ops-qol-agents ops-pc-agents; do
      timeout -k 1 "$KEYRING_TIMEOUT" secret-tool lookup service "$svc" account "$1" </dev/null 2>/dev/null | grep -q . && return 0
    done
  fi
  [ -s "$QOL_CONFIG/secrets/$1" ]
}
pc_installed() { [ "$(state_get pc_install)" = "personal$uo" ]; }
pc_aud() { ! owner_pc || helper envfill.py has --file "$CENV" OPS_PC_CONCIERGE_AUD </dev/null; }
pc_token() { ! owner_pc || pc_token_set; }
pc_canvas() { [ -f "$QOL_DATA/canvas-session.json" ]; }
pc_gclient() { pc_secret google-client; }
pc_mail() { [ -s "$QOL_CONFIG/mailboxes.json" ]; }
pc_kokoro() { [ "$user_only" = 1 ] || docker ps -a --format '{{.Names}}' </dev/null 2>/dev/null | grep -qx kokoro; }
CONCIERGE_URL=http://127.0.0.1:8788/
SYSD=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user
STALE_TOKEN_FILES=("$SYSD/ops-pc-concierge.service.d/token.conf" "$OPSDIR/claude-token.env")   # an earlier hand-made workaround
stale_dropin() { local f; for f in "${STALE_TOKEN_FILES[@]}"; do [ -e "$f" ] && return 0; done; return 1; }
# The concierge answers a request without an Access JWT with 401 when it is up (it reads ~/.config/ops/claude-token itself).
concierge_code() { curl -s -o /dev/null -m 5 -w '%{http_code}' "$CONCIERGE_URL" </dev/null 2>/dev/null; }
pc_concierge() { ! owner_pc || [ "$(concierge_code)" = 401 ]; }
pc_dropin() { ! owner_pc || ! stale_dropin || [ "$(state_get dropin_offer)" = asked ]; }
pc_cloudflared() { ! owner_pc || [ -z "$(sys_off cloudflared.service)" ]; }
PC_PIECES=(installed aud concierge dropin token canvas gclient mail kokoro cloudflared)
skip_qol_agents() {
  if [ "$lane" = work ]; then echo "work lane"
  elif [ ! -d "$PCA/.git" ] && [ "$dry" = 0 ]; then echo "ops-qol-agents is not cloned"
  else return 1; fi
}
check_qol_agents() {
  [ -d "$PCA/.git" ] && [ -f "$HELP/envfill.py" ] && check_store || return 1
  local p; for p in "${PC_PIECES[@]}"; do "pc_$p" || return 1; done
}
plan_qol_agents() { echo "run ops-qol-agents' ./install.sh --lane personal$uo, put the concierge's AUD into its concierge.env, then the Canvas, Google client and mailbox sign-ins and the Kokoro voice, and check that cloudflared.service starts at boot"; }
pc_install() {
  local args=(--lane personal); [ "$user_only" = 1 ] && args+=(--user-only)
  if [ "$(skind)" = file ]; then (cd "$PCA" && OPS_PC_SECRET_STORE="file" ./install.sh "${args[@]}" </dev/null)
  else (cd "$PCA" && ./install.sh "${args[@]}" </dev/null); fi ||
    { FIX="cd $PCA && ./install.sh ${args[*]}, read its error, then run again"; return 1; }
}
do_qol_agents() {
  local v aud restart=0
  check_store || { FIX="run this script with --only store first"; return 1; }
  if ! pc_installed; then pc_install || return 1; state_set pc_install "personal$uo"; restart=1; fi
  if ! pc_aud; then
    aud=$(helper cf.py cached --cache "$CACHE" --aud "ops-pc concierge" </dev/null) || { FIX="run this script with --only cloudflare first (it reads the concierge's AUD)"; return 1; }
    printf 'OPS_PC_CONCIERGE_AUD=%s\n' "$aud" | helper envfill.py set --file "$CENV" || { FIX="could not write $CENV"; return 1; }
    echo "  put the concierge's AUD into $CENV"
    pc_install || return 1   # the service starts once the AUD is set
    restart=1
  fi
  if owner_pc && stale_dropin && [ "$(state_get dropin_offer)" != asked ]; then
    ask v "  An earlier workaround left a Claude token drop-in for the concierge (${STALE_TOKEN_FILES[*]}); it reads its own token file now. Remove them? [y/N] "
    case "$v" in y|Y|yes|Yes|YES)
      rm -f "${STALE_TOKEN_FILES[@]}"; rmdir "$(dirname "${STALE_TOKEN_FILES[0]}")" 2>/dev/null
      systemctl --user daemon-reload </dev/null || { FIX="run: systemctl --user daemon-reload"; return 1; }
      echo "  removed the old drop-in"; restart=1 ;;
    esac
    state_set dropin_offer asked
  fi
  if owner_pc && { [ "$restart" = 1 ] || ! pc_concierge; }; then
    echo "  restarting ops-pc-concierge"
    systemctl --user restart ops-pc-concierge </dev/null || { FIX="run: systemctl --user restart ops-pc-concierge, then journalctl --user -u ops-pc-concierge"; return 1; }
    for _ in 1 2 3 4 5 6 7 8 9 10; do pc_concierge && break; sleep 1; done
    pc_concierge || { FIX="the concierge does not answer 401 on 127.0.0.1:8788 (last answer: $(concierge_code)): read journalctl --user -u ops-pc-concierge"; return 1; }
  fi
  if [ "$user_only" = 1 ]; then echo "  note: this user's concierge needs an Access AUD in $CENV and a service token (ops-qol-agents README)"; fi
  pc_token || { FIX="the concierge's service token is not stored yet: run this script with --only cloudflare"; return 1; }
  if ! pc_canvas; then
    echo "  A Chrome window opens on Canvas: sign in, then close the window."
    pc_run canvas login </dev/null || { FIX="cd $PCA && bin/ops-pc canvas login"; return 1; }
  fi
  if ! pc_gclient; then
    echo "  Paste the planner's Google client id and press Enter, then its client secret and Enter."
    pc_run email setup-client || { FIX="cd $PCA && bin/ops-pc email setup-client"; return 1; }
  fi
  if ! pc_mail; then
    while :; do
      ask v "  Mailbox to sign in, as a short label such as school or personal (empty when done): "
      [ -n "$v" ] || break
      [[ "$v" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "  use letters, digits, - or _"; continue; }
      echo "  Open the link it prints and sign in with that mailbox (Google or Microsoft)."
      pc_run email login "$v" </dev/null || { FIX="cd $PCA && bin/ops-pc email login $v"; return 1; }
    done
    pc_mail || { FIX="sign in at least one mailbox: cd $PCA && bin/ops-pc email login school"; return 1; }
  fi
  if ! pc_kokoro; then
    echo "  Starting the Kokoro voice container (loopback only)."
    docker run -d --name kokoro --restart unless-stopped -p 127.0.0.1:8880:8880 ghcr.io/remsky/kokoro-fastapi-cpu:latest </dev/null >/dev/null ||
      { FIX="run: docker run -d --name kokoro --restart unless-stopped -p 127.0.0.1:8880:8880 ghcr.io/remsky/kokoro-fastapi-cpu:latest (not in the docker group? sudo usermod -aG docker $ME, then log out and in)"; return 1; }
  fi
  ! owner_pc || need_sys cloudflared.service
}

WEB_APPLIED=$OPSDIR/website.applied
web_env() { echo --example "$PLANNER/.env.example" --env "$PLANNER/.env"; }
web_missing() {  # $1: --all for the known names too
  # shellcheck disable=SC2046
  helper envfill.py missing $(web_env) ${1:-} --skip "$(state_get website_skip | tr ' ' ',')" </dev/null
}
web_sha() { helper envfill.py sha --file "$PLANNER/.env" </dev/null; }
skip_website() {
  not_owner_pc && return 0
  if [ ! -d "$PLANNER/.git" ] && [ "$dry" = 0 ]; then echo "personal-planner is not cloned"; else return 1; fi
}
HEALTH_URL=http://127.0.0.1:3000/api/health   # the container's own port (personal-planner's docker-compose.yml)
http_code() { curl -s -o /dev/null -m 10 -w '%{http_code}' "$1" </dev/null 2>/dev/null; }
check_website() {
  [ -f "$PLANNER/.env.example" ] && [ -f "$HELP/envfill.py" ] && [ -z "$(web_missing --all 2>/dev/null)" ] &&
    [ "$(web_sha)" = "$(cat "$WEB_APPLIED" 2>/dev/null)" ] && [ "$(state_get website_verified)" = "$(web_sha)" ] &&
    [ -z "$(sys_off docker.service containerd.service)" ]
}
# After a rebuild: golem through the tunnel must send the Access login redirect and the container must be healthy.
website_verify() {
  local c _
  for _ in 1 2 3 4 5 6; do   # a fresh container needs a few seconds
    c=$(http_code "$WEB_URL/"); [ "$c" = 302 ] && break; sleep 2
  done
  [ "$c" = 302 ] || { FIX="$WEB_URL answered $c, not the Cloudflare Access redirect (302): check the tunnel and the golem Access app (run --only cloudflare), then run again"; return 1; }
  for _ in 1 2 3 4 5 6; do
    c=$(http_code "$HEALTH_URL"); case "$c" in 200|404) break ;; esac; sleep 2
  done
  case "$c" in
    200) echo "  the website is up: golem sends the Access redirect and /api/health is healthy" ;;
    404) echo "  the website is up: golem sends the Access redirect (no /api/health in this build yet: skipped)" ;;
    *) FIX="$HEALTH_URL answered $c: read docker compose logs in $PLANNER, then run again"; return 1 ;;
  esac
}
plan_website() { echo "fill the website's .env from the names in its .env.example plus the ones setup always fills (APP_URL, ACCESS_*, CONCIERGE_*, OPS_HUB_*, REPLAN_SECRET) (existing values kept, Cloudflare values read, the rest asked hidden), back it up first, keep the rollback image and rebuild it, and check that docker starts at boot"; }
do_website() {
  local n kind v vals="" skip need="" img
  [ -f "$PLANNER/.env.example" ] || { FIX="$PLANNER/.env.example is missing: run this script with --only repos"; return 1; }
  helper cf.py cached --cache "$CACHE" </dev/null || { FIX="run this script with --only cloudflare first"; return 1; }
  check_secrets || { FIX="run this script with --only secrets first (REPLAN_SECRET)"; return 1; }
  helper envfill.py has --file "$PLANNER/.env" CONCIERGE_ACCESS_CLIENT_ID CONCIERGE_ACCESS_CLIENT_SECRET \
    OPS_HUB_ACCESS_CLIENT_ID OPS_HUB_ACCESS_CLIENT_SECRET </dev/null ||
    { FIX="the concierge or hub token is not in the website's .env yet: run this script with --only cloudflare"; return 1; }
  skip=$(state_get website_skip)
  while read -r n kind <&3; do
    if [ "$kind" = optional ]; then ask_secret v "  $n for the website (optional, not shown; Enter to leave it out): "
    else ask_secret v "  $n for the website (not shown): "; fi
    if [ -n "$v" ]; then vals+="$n=$v"$'\n'
    elif [ "$kind" = optional ]; then skip+=" $n"
    else need+=" $n"; fi
  done 3< <(web_missing)
  v=""
  # shellcheck disable=SC2046
  printf '%s' "$vals" | helper envfill.py fill $(web_env) --cache "$CACHE" --secrets "$SECRETS" ||
    { FIX="could not write $PLANNER/.env"; return 1; }
  vals=""
  state_set website_skip "${skip# }"
  [ -z "$need" ] || { FIX="the website still needs a value for:${need} (run again and type them, or put them in $PLANNER/.env)"; return 1; }
  if [ "$(web_sha)" != "$(cat "$WEB_APPLIED" 2>/dev/null)" ]; then
    # keep the running image as the rollback, unless the last build failed (then it may be the broken one)
    if [ "$(state_get website_build)" != failed ] &&
      img=$(docker inspect --format '{{.Image}}' personal-planner-planner-1 </dev/null 2>/dev/null) && [ -n "$img" ]; then
      docker tag "$img" planner-rollback </dev/null || { FIX="run: docker tag $img planner-rollback"; return 1; }
      echo "  kept the running image as planner-rollback"
    fi
    echo "  rebuilding the website container (a few minutes)"
    state_set website_build failed
    (cd "$PLANNER" && docker compose up -d --build </dev/null) ||
      { FIX="cd $PLANNER && docker compose up -d --build (not in the docker group? sg docker -c \"docker compose up -d --build\")"; return 1; }
    state_set website_build ok
    mkdir -p "$OPSDIR" && web_sha > "$WEB_APPLIED"
  fi
  if [ "$(state_get website_verified)" != "$(web_sha)" ]; then
    website_verify || return 1
    state_set website_verified "$(web_sha)"
  fi
  need_sys docker.service containerd.service
}

HUB_NAMES=(LINK_SECRET GITHUB_WEBHOOK_SECRET MCP_TOKEN_PERSONAL MCP_TOKEN_WORK REPLAN_SECRET ACCESS_AUD)
SENT=$OPSDIR/hub-sent
hub_pending() { helper envfill.py pending --file "$SECRETS" --cache "$CACHE" --sent "$SENT" "${HUB_NAMES[@]}" </dev/null; }
hub_head() { git -C "$HUBREPO" rev-parse HEAD </dev/null 2>/dev/null; }
BACKUP_INSTALL=$HUBREPO/scripts/install-backup-timer.sh
backup_timer() {  # the nightly backup timer is on, or this ops-hub checkout has no install script yet
  [ ! -f "$BACKUP_INSTALL" ] || systemctl --user is-enabled ops-hub-backup.timer </dev/null >/dev/null 2>&1
}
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
check_hub() {
  [ -f "$HELP/envfill.py" ] && [ -f "$CACHE" ] && [ -z "$(hub_pending 2>/dev/null)" ] &&
    [ -n "$(state_get hub_deployed)" ] && [ "$(state_get hub_deployed)" = "$(hub_head)" ] && backup_timer
}
plan_hub() { echo "sign in to Cloudflare for wrangler, wrangler secret put each hub secret from secrets.env and ACCESS_AUD, back up the database, apply migrations, deploy and check /health, then install the nightly backup timer"; }
do_hub() {
  local n st backup
  helper cf.py cached --cache "$CACHE" </dev/null || { FIX="run this script with --only cloudflare first"; return 1; }
  check_secrets || { FIX="run this script with --only secrets first"; return 1; }
  if [ ! -d "$HUBREPO/node_modules" ]; then
    (cd "$HUBREPO" && npm ci </dev/null) || { FIX="cd $HUBREPO && npm ci"; return 1; }
  fi
  if ! (cd "$HUBREPO" && npx wrangler whoami </dev/null >/dev/null 2>&1); then
    echo "  A browser window opens: sign in to Cloudflare and allow wrangler."
    (cd "$HUBREPO" && npx wrangler login </dev/null) || { FIX="cd $HUBREPO && npx wrangler login"; return 1; }
  fi
  while read -r n st <&3; do   # each value goes file -> wrangler's stdin; never into argv or the screen
    [ "$st" = missing ] && { FIX="$n has no value (secrets.env, or the ops-hub AUD in $CACHE): run --only secrets / --only cloudflare"; return 1; }
    helper envfill.py value --file "$SECRETS" --cache "$CACHE" "$n" </dev/null | (cd "$HUBREPO" && npx wrangler secret put "$n" >/dev/null) ||
      { FIX="cd $HUBREPO && npx wrangler secret put $n (paste the value from $SECRETS at its prompt)"; return 1; }
    helper envfill.py mark --file "$SECRETS" --cache "$CACHE" --sent "$SENT" "$n" </dev/null
    echo "  sent $n"
  done 3< <(hub_pending)
  if [ -z "$(hub_head)" ] || [ "$(state_get hub_deployed)" != "$(hub_head)" ]; then
    mkdir -p "$HOME/.local/state/ops" && chmod 700 "$HOME/.local/state/ops"   # the dump holds the hub's data
    backup="$HOME/.local/state/ops/ops-hub-$(date +%Y%m%d-%H%M%S).sql"
    echo "  backing up the hub database to $backup"
    (umask 077 && cd "$HUBREPO" && npx wrangler d1 export ops-hub --remote --output "$backup" </dev/null) ||
      { FIX="cd $HUBREPO && npx wrangler d1 export ops-hub --remote --output $backup"; return 1; }
    (cd "$HUBREPO" && npx wrangler d1 migrations apply ops-hub --remote </dev/null) ||
      { FIX="cd $HUBREPO && npx wrangler d1 migrations apply ops-hub --remote (undo: npx wrangler d1 time-travel restore ops-hub)"; return 1; }
    (cd "$HUBREPO" && npx wrangler deploy </dev/null) || { FIX="cd $HUBREPO && npx wrangler deploy"; return 1; }
    curl -fsS "$HUB_URL/health" </dev/null 2>/dev/null | grep -q '"ok":true' ||
      { FIX="the deploy finished but $HUB_URL/health did not answer ok: check it with curl -s $HUB_URL/health"; return 1; }
    state_set hub_deployed "$(hub_head)"
  fi
  if [ ! -f "$BACKUP_INSTALL" ]; then
    echo "  note: $BACKUP_INSTALL is missing (an older ops-hub): the nightly backup timer is not installed; pull ops-hub and run again"
  elif ! backup_timer; then
    echo "  installing the nightly backup timer (ops-hub-backup.timer)"
    "$BACKUP_INSTALL" </dev/null || { FIX="run: $BACKUP_INSTALL"; return 1; }
  fi
}

HOOK_URL=$HUB_URL/p/github
hook_repos() { local name dir; while read -r name dir; do [ -d "$dir/.git" ] && full_name "$name"; done < <(repo_list); }
has_hook() {  # 0 there, 1 not there, 2 gh could not list the hooks
  local out; out=$(gh api "repos/$1/hooks" </dev/null 2>/dev/null) || return 2
  grep -qF "\"$HOOK_URL\"" <<< "$out"
}
skip_webhook() { not_owner_pc || hub_owner_no; }
pre_webhook() {  # work repos: the hook needs the hub owner's secret, so this user adds it by hand
  [ "$lane" = work ] || return 0
  local r n=0
  echo "  Work repos get the hub's webhook by hand (the secret is the hub owner's). For each repo:"
  for r in $(state_get work_repos); do echo "    $(full_name "$r"): https://github.com/$(full_name "$r")/settings/hooks/new"; n=$((n + 1)); done
  [ "$n" = 0 ] && echo "    (no work repos chosen: run --only repos)"
  echo "  Payload URL $HOOK_URL, content type application/json, secret: the hub owner's GITHUB_WEBHOOK_SECRET"
  echo "  (in the hub owner's secrets file; ask them, it is never shown here), events: only \"Pull requests\"."
  echo "  Without it the listener still marks a job done once gh shows its PRs merged; the hook only makes that faster."
}
check_webhook() {
  local r n=0
  for r in $(hook_repos); do has_hook "$r" || return 1; n=$((n + 1)); done
  [ "$n" -gt 0 ]
}
plan_webhook() { echo "add the GitHub webhook $HOOK_URL (pull requests, the generated secret) to each cloned repo with gh api"; }
do_webhook() {
  local r
  check_secrets || { FIX="run this script with --only secrets first"; return 1; }
  for r in $(hook_repos); do
    has_hook "$r"; case $? in 0) continue ;; 2) FIX="gh could not list the webhooks of $r (this account needs admin on it): gh api repos/$r/hooks shows the error"; return 1 ;; esac
    helper envfill.py webhook-json --file "$SECRETS" --url "$HOOK_URL" </dev/null |
      gh api "repos/$r/hooks" --method POST --input - >/dev/null ||
      { FIX="this GitHub account could not add a webhook to $r (it needs admin on the repo); docs/setup-user.md says how to add it by hand"; return 1; }
    echo "  added the webhook to $r"
  done
}

GOOGLE_URIS=("$WEB_URL/api/auth/google/callback" "$WEB_URL/api/integrations/google/callback"
             "$WEB_URL/api/documents/google/callback" "http://localhost:8740/oauth2callback")
skip_google() { not_owner_pc; }
check_google() { [ "$(state_get google_uris)" = yes ]; }
plan_google() { echo "show the four Google OAuth redirect URIs to add to the planner's OAuth client, open the console and wait for done"; }
do_google() {
  local u
  echo "  In the Google Cloud console (opening it now): APIs & Services -> Credentials -> the planner's OAuth client ->"
  echo "  Authorized redirect URIs. Make sure all four are there, then Save:"
  for u in "${GOOGLE_URIS[@]}"; do echo "    $u"; done
  xdg-open https://console.cloud.google.com/apis/credentials </dev/null >/dev/null 2>&1 || true
  wait_done "Add the URIs." || { FIX="add the four redirect URIs above, then run again and type done"; return 1; }
  state_set google_uris yes
}

skip_email() { not_owner_pc || hub_owner_no; }
check_email() {
  [ "$(state_get email_dest)" = yes ] || return 1
  case "$(state_get hub_email)" in no) return 0 ;; yes) [ "$(state_get email_to_set)" = yes ] ;; *) return 1 ;; esac
}
plan_email() { echo "add your address as an Email Routing destination for $DOMAIN and wait until you click the verification link; then ask once (y/N) about the hub's morning summary email: on yes, uncomment [[send_email]] in $HUBREPO/wrangler.toml (a local edit, no commit), deploy and set the hub's email_to"; }
# Uncomment the commented [[send_email]] block (a '#' run that starts at its header); a no-op when it is already live.
uncomment_send_email() {
  local tmp; tmp=$(mktemp "$OPSDIR/.toml.XXXXXX") || return 1
  awk 'b && /^#/ { sub(/^# ?/, ""); print; next } { b = 0 } /^#[ \t]*\[\[send_email\]\]/ { b = 1; sub(/^# ?/, "") } { print }' "$1" > "$tmp" &&
    cat "$tmp" > "$1"
  local rc=$?; rm -f "$tmp"; return $rc
}
# The hub keeps email_to in D1 (table kv, row 'settings', a JSON object); the only HTTP writer needs the owner's browser
# login, so this reads and writes the row with wrangler from the ops-hub checkout (the same login the deploy used).
hub_d1() { (cd "$HUBREPO" && npx wrangler d1 execute ops-hub --remote --json --command "$1" </dev/null); }
hub_email_to() {   # prints the current email_to ('' when unset); fails when the row can't be read
  local out; out=$(hub_d1 "SELECT value FROM kv WHERE key='settings'") || return 1
  printf '%s' "$out" | python3 -c '
import json, sys
rows = json.load(sys.stdin)[0].get("results") or []
print((json.loads(rows[0]["value"]) if rows else {}).get("email_to") or "")'
}
hub_set_email_to() {
  local addr=$1 cur re="^[^@[:space:]'\"\\\\;]+@[^@[:space:]'\"\\\\;]+\.[^@[:space:]'\"\\\\;]+\$"
  { [ "${#addr}" -le 320 ] && [[ "$addr" =~ $re ]]; } || { FIX="$addr is not a plain email address: run again and pick another"; return 1; }
  cur=$(hub_email_to) || { FIX="cd $HUBREPO && npx wrangler d1 execute ops-hub --remote --command \"SELECT value FROM kv WHERE key='settings'\" (is wrangler signed in?)"; return 1; }
  if [ "$cur" = "$addr" ]; then echo "  email_to is already $addr"; return 0; fi
  hub_d1 "INSERT INTO kv(key, value) VALUES('settings', json_object('email_to', '$addr')) ON CONFLICT(key) DO UPDATE SET value = json_set(value, '\$.email_to', '$addr')" >/dev/null ||
    { FIX="cd $HUBREPO && npx wrangler d1 execute ops-hub --remote (set email_to to $addr in the kv settings row), then run again"; return 1; }
  cur=$(hub_email_to) && [ "$cur" = "$addr" ] ||
    { FIX="email_to did not read back as $addr: set it on the website's Settings page, then run again"; return 1; }
}
do_email() {
  local v
  helper cf.py cached --cache "$CACHE" </dev/null || { FIX="run this script with --only cloudflare first"; return 1; }
  local rc out
  out=$(cf email --cache "$CACHE"); rc=$?
  [ "$rc" -le 1 ] || { printf '%s\n' "$out"; FIX="read the cloudflare: line above (the API token needs Email Routing Addresses: Edit), then run again"; return 1; }
  if [ "$rc" = 1 ]; then
    ask v "  Your email address for the hub's morning summary (an Email Routing destination): "
    [[ "$v" =~ ^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$ ]] || { FIX="run again and type your email address"; return 1; }
    cf email --cache "$CACHE" --add "$v" >/dev/null; rc=$?
    [ "$rc" -le 1 ] || { FIX="Cloudflare did not take $v as a destination address: run again"; return 1; }
    wait_done "Click the verification link Cloudflare just sent to $v." || { FIX="click the link in Cloudflare's email, then run again"; return 1; }
    cf email --cache "$CACHE" >/dev/null || { FIX="Cloudflare does not show $v as verified yet: click the link in its email, then run again"; return 1; }
  fi
  state_set email_dest yes
  if [ -z "$(state_get hub_email)" ]; then
    ask v "  Turn on the hub's morning summary email? [y/N] "
    case "$v" in [yY]*) state_set hub_email yes ;; *) state_set hub_email no ;; esac
  fi
  [ "$(state_get hub_email)" = yes ] && [ "$(state_get email_to_set)" != yes ] || return 0
  local addr toml=$HUBREPO/wrangler.toml
  local all; all=$(cf email --cache "$CACHE" | sed -n 's/^  verified //p')
  addr=$(printf '%s\n' "$all" | head -n 1)
  if [ "$(printf '%s\n' "$all" | grep -c .)" -gt 1 ]; then   # several verified destinations: the owner picks one
    echo "  verified destinations:"; printf '    %s\n' $all
    ask v "  Which address gets the summary? [$addr] "
    [ -z "$v" ] || printf '%s\n' "$all" | grep -qxF "$v" || { FIX="$v is not one of the verified destinations: run again"; return 1; }
    [ -z "$v" ] || addr=$v
  fi
  [ -n "$addr" ] || { FIX="no verified Email Routing destination: click the link in Cloudflare's email, then run again"; return 1; }
  [ -f "$toml" ] || { FIX="$toml is missing: clone ops-hub (run --only repos)"; return 1; }
  uncomment_send_email "$toml" || { FIX="uncomment the [[send_email]] block in $toml by hand"; return 1; }
  (cd "$HUBREPO" && npx wrangler deploy </dev/null) || { FIX="cd $HUBREPO && npx wrangler deploy"; return 1; }
  hub_set_email_to "$addr" || return 1
  state_set email_to_set yes
  echo "  the summary email is on: send_email is live in the hub and email_to is $addr"
}

opsctl_status() { [ -x "$OPSC/bin/opsctl" ] && "$OPSC/bin/opsctl" status </dev/null 2>/dev/null; }
check_device() { opsctl_status | grep -q "registered as"; }
hub_cli() {
  if [ -n "${OPS_HUB_CLI:-}" ]; then echo "$OPS_HUB_CLI"
  elif have ops-hub; then echo ops-hub
  else echo "$OPSC/node_modules/.bin/ops-hub"; fi
}
plan_device() { echo "show this user's device id $(dev_name), lane $lane and public key, open the website's Devices page, and link the device once you register it"; }
do_device() {
  local pub v
  pub=$(sed -n 's/.*"public_key": *"\([^"]*\)".*/\1/p' "${XDG_CONFIG_HOME:-$HOME/.config}/opsctl/device.json" 2>/dev/null | head -n 1)
  [ -n "$pub" ] || { FIX="no device key yet: run this script with --only coding (ops-controller's install.sh makes it)"; return 1; }
  echo "  device id:  $(dev_name)"
  echo "  lane:       $lane"
  echo "  public key: $pub"
  echo "  On the website's Devices page (opening it now: $WEB_OPS), add a device with this id, lane and public key."
  xdg-open "$WEB_OPS" </dev/null >/dev/null 2>&1 || true
  ask v "  When it is added, paste the device id the website shows: "
  [ -n "$v" ] || { FIX="register the device on $WEB_OPS, then run again"; return 1; }
  [[ "$v" =~ ^[A-Za-z0-9][A-Za-z0-9._@-]*$ ]] || { FIX="that does not look like a device id; copy it from $WEB_OPS and run again"; return 1; }
  "$(hub_cli)" set-device "$v" --url "$HUB_URL" </dev/null || { FIX="run: ops-hub set-device $v --url $HUB_URL"; return 1; }
}

plan_finish() { echo "print a summary of every step: done, skipped or needs you"; }
finish_report() {
  line finish "summary"
  local s st
  for s in "${STEPS[@]}"; do
    [ "$s" = finish ] && continue
    if declare -F "skip_${s//-/_}" >/dev/null && "skip_${s//-/_}" >/dev/null; then st=skipped
    elif "check_${s//-/_}"; then st="done"; else st="needs you"; fi
    printf '  %-10s %s\n' "$s" "$st"
  done
  if owner_pc && [ "$(state_get hub_owner)" != no ] && [ "$(state_get hub_email)" = yes ]; then   # the live value, not the saved answer
    local to; to=$(hub_email_to 2>/dev/null) || to=unknown
    printf '  %-10s %s\n' email_to "${to:-not set}"
  fi
  if opsctl_status >/dev/null; then echo "opsctl status:"; opsctl_status | sed 's/^/    /'; fi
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
