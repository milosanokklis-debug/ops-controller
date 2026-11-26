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
    gh repo view "$(full_name "$name")" --json name </dev/null >/dev/null 2>&1 && return 1   # visible now: clone it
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
    local list; read -ra list <<< "$v"
    for full in "${list[@]}"; do
      [[ "$full" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ && ! "${full##*/}" =~ ^\.+$ ]] || { FIX="type each work repo as owner/name, then run again"; return 1; }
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
do_claude() {
  if ! grep -q '"oauthAccount"' "$HOME/.claude.json" 2>/dev/null; then
    echo "  A browser window opens: sign in with this user's Claude account."
    claude auth login || { FIX="run: claude auth login"; return 1; }
  fi
  timeout 10 secret-tool lookup service claude-code account oauth-token >/dev/null 2>&1
  case $? in
    0) ;;
    1) ;;   # not stored yet
    *) FIX="the keychain did not answer (locked, or no desktop session): unlock it or log in to the desktop once, then run again"
       return 1 ;;   # never mint a new token over one we could not read
  esac
  if ! in_keychain claude-code oauth-token; then
    echo "  Next, Claude makes a long-lived token for the agents and opens the browser once more."
    echo "  Copy the token it prints (it starts with sk-ant-)."
    claude setup-token || { FIX="run: claude setup-token"; return 1; }
    echo "  Now paste that token at the Password prompt and press Enter. It is not shown, and this script never sees it:"
    secret-tool store --label=claude service claude-code account oauth-token ||
      { FIX="run: secret-tool store --label=claude service claude-code account oauth-token, and paste the token"; return 1; }
  fi
  if ! grep -qF "$MARK" "$PROFILE" 2>/dev/null; then   # the export reads the keychain at login; no value here
    cat >> "$PROFILE" <<EOF

$MARK
if command -v secret-tool >/dev/null 2>&1; then
  _ops_t="\$(timeout 5 secret-tool lookup service claude-code account oauth-token 2>/dev/null)"
  [ -n "\$_ops_t" ] && export CLAUDE_CODE_OAUTH_TOKEN="\$_ops_t"
  unset _ops_t
fi
# <<< ops bootstrap <<<
EOF
    echo "  ~/.profile now exports CLAUDE_CODE_OAUTH_TOKEN from the keychain at login (log out and in once)."
    if [ -f "$HOME/.bash_profile" ]; then
      echo "  note: you have ~/.bash_profile, so bash skips ~/.profile at login; add the line  . ~/.profile  to it."
    fi
  fi
}

do_secrets() {
  mkdir -p "$OPSDIR" && chmod 700 "$OPSDIR" || { FIX="run: mkdir -p $OPSDIR"; return 1; }
  if [ ! -s "$SECRETS" ]; then
    (umask 077 && {
      echo "# Secrets for this OS user: one NAME=value per line. Only names come from bootstrap.sh; fill in the"
      echo "# values you have (no quotes) and leave the rest empty. Mode 0600; never commit or share this file. The Devops agent"
      echo "# and bootstrap.sh's hub step send these to each service's own secret store; nothing prints them."
      echo "# ops-hub (Cloudflare Worker): sent with wrangler secret put <NAME>"
      printf '%s=\n' "${HUB_SECRETS[@]}"
    } > "$SECRETS") || { FIX="could not write $SECRETS"; return 1; }
    chmod 600 "$SECRETS"
    echo "  Your editor opens $SECRETS: fill in the values you have, save, and close it to go on."
    ${EDITOR:-nano} "$SECRETS" || { FIX="open $SECRETS in an editor, save it, then run again"; return 1; }
  fi
  chmod 600 "$SECRETS"
}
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
do_pc_agents() {
  local v
  if ! pc_installed; then
    if [ -x "$PCA/install.sh" ]; then   # the per-user install from part pc-agents-user
      local args=(--lane personal); [ "$user_only" = 1 ] && args+=(--user-only)
      (cd "$PCA" && ./install.sh "${args[@]}") || { FIX="cd $PCA && ./install.sh ${args[*]}, read its error"; return 1; }
      state_set pc_install yes
    else
      [ -d "$PCA/node_modules" ] || (cd "$PCA" && npm install) || { FIX="cd $PCA && npm install"; return 1; }
      if ! ops_pc device show >/dev/null 2>&1; then
        ops_pc device init || { FIX="cd $PCA && bin/ops-pc device init"; return 1; }
        echo "  Register that public key on the website (Devices, lane personal), opening it now: $WEB_URL"
        xdg-open "$WEB_URL" >/dev/null 2>&1 || true
        ask v "  Paste the device id the website gives the PC agents: "
        [[ "$v" =~ ^[A-Za-z0-9][A-Za-z0-9._@:-]*$ ]] || { FIX="register the PC agents' key on $WEB_URL, then run again with the id it shows"; return 1; }
        ops_pc device set "$v" --url "$HUB_URL" || { FIX="cd $PCA && bin/ops-pc device set <id> --url $HUB_URL"; return 1; }
      fi
    fi
  fi
  if ! pc_canvas; then
    echo "  A Chrome window opens on Canvas: sign in, then close the window."
    ops_pc canvas login || { FIX="cd $PCA && bin/ops-pc canvas login"; return 1; }
  fi
  if ! pc_gclient; then
    echo "  Paste the planner's Google client id and press Enter, then its client secret and Enter (not shown)."
    ops_pc email setup-client || { FIX="cd $PCA && bin/ops-pc email setup-client"; return 1; }
  fi
  if ! pc_mail; then
    while :; do
      ask v "  Mailbox to sign in, as a short label such as school or personal (empty when done): "
      [ -n "$v" ] || break
      [[ "$v" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "  use letters, digits, - or _"; continue; }
      echo "  Open the link it prints and sign in with that mailbox."
      ops_pc email login "$v" || { FIX="cd $PCA && bin/ops-pc email login $v"; return 1; }
    done
    pc_mail || { FIX="sign in at least one mailbox: cd $PCA && bin/ops-pc email login school"; return 1; }
  fi
  if ! pc_kokoro; then
    echo "  Starting the Kokoro voice container (loopback only)."
    docker run -d --name kokoro --restart unless-stopped -p 127.0.0.1:8880:8880 ghcr.io/remsky/kokoro-fastapi-cpu:latest >/dev/null ||
      { FIX="run: docker run -d --name kokoro --restart unless-stopped -p 127.0.0.1:8880:8880 ghcr.io/remsky/kokoro-fastapi-cpu:latest (not in the docker group? sudo usermod -aG docker $ME, then log out and in)"; return 1; }
  fi
  if ! pc_concierge; then
    echo "  Paste the concierge's Access service token: client id, Enter, then client secret, Enter (not shown)."
    ops_pc concierge setup-token || { FIX="cd $PCA && bin/ops-pc concierge setup-token"; return 1; }
  fi
  if ! pc_timers; then
    ops_pc timers install || { FIX="cd $PCA && bin/ops-pc timers install"; return 1; }
  fi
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
do_hub() {
  local n missing=()
  [ -d "$HUBREPO/node_modules" ] || (cd "$HUBREPO" && npm install) || { FIX="cd $HUBREPO && npm install"; return 1; }
  if ! (cd "$HUBREPO" && npx wrangler whoami >/dev/null 2>&1); then
    echo "  A browser window opens: sign in to Cloudflare and allow wrangler."
    (cd "$HUBREPO" && npx wrangler login) || { FIX="cd $HUBREPO && npx wrangler login"; return 1; }
  fi
  for n in "${HUB_SECRETS[@]}"; do   # the value goes file -> wrangler's stdin; never into a variable or argv
    if env_has "$SECRETS" "$n"; then
      grep -m 1 "^$n=." "$SECRETS" | cut -d= -f2- | tr -d '\r\n' | (cd "$HUBREPO" && npx wrangler secret put "$n" >/dev/null) ||
        { FIX="cd $HUBREPO && npx wrangler secret put $n (paste the value at its prompt)"; return 1; }
      echo "  sent $n"
    else
      missing+=("$n")
    fi
  done
  state_set hub_needs "${missing[*]}"
  [ "${#missing[@]}" = 0 ] || echo "  ${Y}needs you${N}: no value yet for ${missing[*]} (add it to your secrets file, then: npx wrangler secret put <NAME>)"
  mkdir -p "$HOME/.local/state/ops" && chmod 700 "$HOME/.local/state/ops"   # the dump holds the hub's data
  local backup; backup="$HOME/.local/state/ops/ops-hub-$(date +%Y%m%d-%H%M%S).sql"
  echo "  backing up the hub database to $backup"
  (umask 077 && cd "$HUBREPO" && npx wrangler d1 export ops-hub --remote --output "$backup") ||
    { FIX="cd $HUBREPO && npx wrangler d1 export ops-hub --remote --output $backup"; return 1; }
  (cd "$HUBREPO" && npx wrangler d1 migrations apply ops-hub --remote) ||
    { FIX="cd $HUBREPO && npx wrangler d1 migrations apply ops-hub --remote (undo: npx wrangler d1 time-travel restore ops-hub)"; return 1; }
  (cd "$HUBREPO" && npx wrangler deploy) || { FIX="cd $HUBREPO && npx wrangler deploy"; return 1; }
  curl -fsS "$HUB_URL/health" 2>/dev/null | grep -q '"ok":true' ||
    { FIX="the deploy finished but $HUB_URL/health did not answer ok: check it with curl -s $HUB_URL/health"; return 1; }
  state_set hub_deployed yes
}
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
do_website() {
  local miss; miss=$(web_missing | paste -sd' ')
  if [ -n "$miss" ]; then
    FIX="add these names with their values to $PLANNER/.env: $miss"$'\n'"(APP_URL=https://golem.milovonklis.cc, ACCESS_TEAM_DOMAIN=little-heart-1c6e.cloudflareaccess.com; the rest from Cloudflare Access)"
    return 1
  fi
  echo "  rebuilding the website container (a few minutes)"
  (cd "$PLANNER" && docker compose up -d --build) ||
    { FIX="cd $PLANNER && docker compose up -d --build (not in the docker group? sg docker -c \"docker compose up -d --build\")"; return 1; }
  state_set website_built yes
}
plan_website() { echo "check the website's .env has ${WEB_NAMES[*]} (names only) and rebuild its container"; }

check_device() { [ -x "$OPSC/bin/opsctl" ] && "$OPSC/bin/opsctl" status 2>/dev/null | grep -q "registered as"; }
hub_cli() {
  if [ -n "${OPS_HUB_CLI:-}" ]; then echo "$OPS_HUB_CLI"
  elif have ops-hub; then echo ops-hub
  else echo "$OPSC/node_modules/.bin/ops-hub"; fi
}
do_device() {
  local pub v
  pub=$(sed -n 's/.*"public_key": *"\([^"]*\)".*/\1/p' "$(dirname "${OPSCTL_SETTINGS:-${XDG_CONFIG_HOME:-$HOME/.config}/opsctl/settings.json}")/device.json" 2>/dev/null | head -n 1)
  [ -n "$pub" ] || { FIX="no device key yet: run this script with --only coding (ops-controller's install.sh makes it)"; return 1; }
  echo "  device id:  $(dev_name)"
  echo "  lane:       $lane"
  echo "  public key: $pub"
  echo "  On the website's Devices page (opening it now: $WEB_URL), add a device with this id, lane and public key."
  xdg-open "$WEB_URL" >/dev/null 2>&1 || true
  ask v "  When it is added, paste the device id the website shows: "
  [ -n "$v" ] || { FIX="register the device on $WEB_URL, then run again"; return 1; }
  [[ "$v" =~ ^[A-Za-z0-9][A-Za-z0-9._@-]*$ ]] || { FIX="that does not look like a device id; copy it from $WEB_URL and run again"; return 1; }
  "$(hub_cli)" set-device "$v" --url "$HUB_URL" || { FIX="run: ops-hub set-device $v --url $HUB_URL"; return 1; }
}
plan_device() { echo "show this user's device id $(dev_name), lane $lane and public key, open the website's Devices page, and link the device once you register it"; }

plan_finish() { echo "print a summary of every step and opsctl status"; }
finish_report() {
  line finish "summary"
  local s st
  for s in "${STEPS[@]}"; do
    [ "$s" = finish ] && continue
    if declare -F "skip_${s//-/_}" >/dev/null && "skip_${s//-/_}" >/dev/null; then st=skipped   # live, not the old state
    elif "check_${s//-/_}"; then st="done"; else st="needs you"; fi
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
