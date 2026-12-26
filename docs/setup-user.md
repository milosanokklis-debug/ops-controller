# Set up a user, step by step

One command sets up everything for one OS user (a person's login on a PC): the tools check, GitHub, the code, the
secret store, Claude Code, the generated secrets, the coding setup, Cloudflare, the PC agents, the website, the hub,
the GitHub webhook, Google sign-in, the summary email and this user's device. Nothing needs to be cloned first, and it
reads what it can from Cloudflare instead of asking you.

Run it once per user. Running it again is always safe: finished steps say **done** and nothing changes. A step that
fails prints the exact fix (`fix: ...`) and stops; run the same command again and it continues there. Progress (step
names and yes/no answers, never a value) is kept in `~/.config/ops/setup.state`.

Secrets are pasted only at hidden prompts (nothing shows while you type) and go only to your keyring, or to 0600
files under `~/.config/ops/` when there is no keyring, to the website's `.env` and to wrangler. The script never
prints them and never runs `sudo`.

## Before you start

1. Open a terminal (Ctrl+Alt+T).
2. Install the GitHub command line, `gh`, if `gh --version` says "command not found":
   https://github.com/cli/cli/blob/trunk/docs/install_linux.md (Debian/Ubuntu: the "apt" part).
3. Sign in to GitHub:
   ```bash
   gh auth login --hostname github.com --git-protocol https --web
   ```
   It shows a one-time code and opens github.com. Paste the code, click **Continue**, then **Authorize github**.

## This PC (personal)

The first user on this PC (my-pc), or on a new personal PC.

The hostnames below use `example.com`. Set your own Cloudflare zone first: `export OPS_DOMAIN=<your-domain>` (setup.sh and its helpers read it; it defaults to `example.com`).

1. Look at the plan first (changes nothing):
   ```bash
   bash <(gh api repos/milosanokklis-debug/ops-controller/contents/setup.sh -H 'Accept: application/vnd.github.raw') --lane personal --dry-run
   ```
   You get one line per step, each saying **done**, **skipped** or what it **would** do.
2. Run it (the same line without `--dry-run`):
   ```bash
   bash <(gh api repos/milosanokklis-debug/ops-controller/contents/setup.sh -H 'Accept: application/vnd.github.raw') --lane personal
   ```
3. Answer what it asks. In order:
   1. `tools`: checks git, gh, python3, curl, openssl, node, npm, npx, claude and docker. A missing one stops the run
      with the install command to run (for example `sudo apt install -y docker.io`).
   2. `github`: lets git use your GitHub login; asks **Your name for git commits** and **Your email** if git doesn't
      know them.
   3. `repos`: clones or updates ops-controller, ops-hub, ops-qol-agents and personal-planner under `~/code/`.
   4. `store`: checks for 5 seconds whether your keyring answers. If it does, secrets go there. If not (my-pc today:
      "Failed to activate service 'org.freedesktop.secrets'"), it prints `sudo apt install gnome-keyring
      libsecret-tools` and asks **Keep this user's secrets in 0600 files under ~/.config/ops instead?** Enter means yes.
   5. `claude`: signs you in to Claude Code in the browser if needed. Then run `claude setup-token` (it opens the
      browser; it runs by itself when the script has a terminal) and paste the token it prints at **Paste the
      token**. It must start with `sk-ant-oat01-`; the script shows only that prefix and the length. It goes to the
      keyring or `~/.config/ops/claude-token` (0600), and `~/.profile` loads it at login (log out and in once).
   6. `secrets`: makes `LINK_SECRET`, `GITHUB_WEBHOOK_SECRET`, `MCP_TOKEN_PERSONAL`, `MCP_TOKEN_WORK` and
      `REPLAN_SECRET` in `~/.config/ops/secrets.env` (0600). Values already there are kept.
   7. `coding`: runs ops-controller's `./install.sh --lane personal` and turns on linger.
   8. `cloudflare`: the first time it asks for a Cloudflare **API token** and opens
      https://dash.cloudflare.com/profile/api-tokens. Click **Create Token → Create Custom Token** and tick:
      Account: Access: Apps and Policies (Edit), Access: Service Tokens (Edit), Zero Trust (Read), Email Routing
      Addresses (Edit); Zone example.com: DNS (Read), Email Routing Rules (Edit). Paste it at the hidden prompt.
      Then, with no more questions, it reads the account, the zone, the Access team domain and the AUD of `golem`,
      `ops-hub`, `ops-pc concierge` and `ops-pc tts`, checks that golem/concierge/tts point at this PC's tunnel
      (a `mismatch:` line means fix that route in the dashboard; the script never changes routes or DNS), and creates
      the service tokens `planner-concierge`, `ops-pc-concierge` and `planner-hub` with Service Auth policies of the same
      names (`planner-concierge` on `ops-pc concierge` + `ops-pc tts`; `ops-pc-concierge` and `planner-hub` on
      `ops-hub`; existing policies stay). `planner-hub` is the website's key to the hub: its id and secret go into the
      website's `.env` as `OPS_HUB_ACCESS_CLIENT_ID` and `OPS_HUB_ACCESS_CLIENT_SECRET`. Other new secrets go straight
      into the website's `.env` and the PC agents' store. If a token already exists but its secret is not on this PC, it asks **Rotate it?** (y
      makes a new secret and the old one stops working). An app with an old app-only policy gets a `needs you:` line
      saying which policy to add in the dashboard.
   9. `qol-agents` (`pc-agents` still works as its old name): runs ops-qol-agents' `./install.sh --lane personal`, puts the concierge's AUD into
      `~/.config/ops-qol-agents/concierge.env`, then: a Chrome window for Canvas (sign in, close it); **the planner's
      Google client id** and its secret; **Mailbox to sign in** (type `school`, sign in at the link, then `personal`
      or Enter when done; Google or Microsoft); and starts the Kokoro voice container. After the install it restarts
      `ops-pc-concierge` and checks that `127.0.0.1:8788` answers 401 to a request without an Access token (401 = up; the
      concierge reads `~/.config/ops/claude-token` itself); otherwise it points at
      `journalctl --user -u ops-pc-concierge`. If an earlier hand-made workaround is still there
      (`~/.config/systemd/user/ops-pc-concierge.service.d/token.conf` and `~/.config/ops/claude-token.env`), it asks once
      **Remove them? [y/N]**: on `y` it deletes those two files and reloads systemd; on anything else it keeps them
      and does not ask again. Last, it checks that `cloudflared.service` (the tunnel) starts at boot; when it does
      not, the step fails with `sudo systemctl enable --now cloudflared.service` for you to run.
   10. `website`: fills personal-planner's `.env` from the names in its `.env.example`. Values already there are
       kept; APP_URL, ACCESS_TEAM_DOMAIN, ACCESS_AUD, CONCIERGE_URL, OPS_HUB_URL (`https://hub.example.com`), the concierge and hub tokens and REPLAN_SECRET are filled even when `.env.example` does not list them, and come from
       Cloudflare and your secrets; TOKEN_ENCRYPTION_KEY is made. Any other empty name is asked at a hidden prompt
       (Enter skips an optional one). It backs up `.env` as `.env.bak-<date>` (0600), keeps the running image as
       `planner-rollback`, and rebuilds with `docker compose up -d --build` only when `.env` changed. After a rebuild it
       checks that https://golem.example.com answers the Cloudflare Access redirect (302) and that the container's
       `http://127.0.0.1:3000/api/health` answers 200 (a 404 means that build has no health route yet: noted, not an
       error). A failed check is retried on the next run without another rebuild. Last, it checks that
       `docker.service` and `containerd.service` start at boot (the container comes back with `restart:
       unless-stopped`); when one does not, the step fails with the `sudo systemctl enable --now ...` command to run.
   11. `hub`: asks **Do you own and deploy the ops-hub?** once, signs wrangler in to Cloudflare (browser), sends each
       hub secret and ACCESS_AUD with `wrangler secret put`, backs up the database to `~/.local/state/ops/`, applies
       the migrations, deploys and checks https://hub.example.com/health. Then, when `ops-hub-backup.timer` is not
       enabled, it runs ops-hub's `scripts/install-backup-timer.sh` (the nightly local backup); an older ops-hub
       without that script gets a note, not a failure.
   12. `webhook`: adds the GitHub webhook `https://hub.example.com/p/github` (pull requests, the generated secret)
       to each cloned repo. By hand, if your account lacks admin on a repo: repo → Settings → Webhooks → Add webhook,
       content type `application/json`, the `GITHUB_WEBHOOK_SECRET` from your secrets file, only **Pull requests**.
   13. `google`: prints the redirect URIs to add to the planner's Google OAuth client (Google Cloud console → APIs &
       Services → Credentials → the client → Authorized redirect URIs), opens the console and waits for `done`:
       `https://golem.example.com/api/auth/google/callback`, `https://golem.example.com/api/integrations/google/callback`,
       `https://golem.example.com/api/documents/google/callback`, `http://localhost:8740/oauth2callback`.
   14. `device`: shows this user's device id (`<user>@<host>`), lane and public key, opens
       https://golem.example.com/ops (Devices), and asks for the id the website gives it.
   15. `email`: asks your address for the morning summary, adds it as an Email Routing destination, and waits until
       you click the link in Cloudflare's verification email (type `done`). Then it asks once **Turn on the hub's morning
       summary email? [y/N]**. On yes it uncomments `[[send_email]]` in `~/code/ops-hub/wrangler.toml` (a local edit,
       never committed), deploys, and sets the hub's `email_to` to the verified address in the hub's D1 database (the `settings` row; other settings are kept, and nothing is written when it already matches).
   16. `finish`: a table of every step: **done**, **skipped** or **needs you**. When the summary email is on, it adds
       an `email_to` row with the address read from the hub's D1 database now (`unknown` when it cannot be read), not the
       saved answer.

## Work lane

The work lane is a role, not a machine or a user name: the OS user is whatever you choose at setup (it can be a
second user on the same PC as the personal lane, or the only user on a separate PC). Run this as the OS user that does
work coding, signed in to `gh` with the **work** GitHub account:
```bash
bash <(gh api repos/milosanokklis-debug/ops-controller/contents/setup.sh -H 'Accept: application/vnd.github.raw') --lane work
```
It asks **Work repos to clone too** (owner/name, separated by spaces), then does `store`, `claude`, `coding`
(`./install.sh --lane work`) and `device`. Cloudflare, the PC agents, the website, the hub, the webhook, Google and the
email are the personal PC's; they say **skipped**.

When the work repos use another GitHub account than the one `gh` is signed in with, name it per owner or repo with
`--github OWNER/*=LOGIN` or `--github OWNER/REPO=LOGIN` (repeatable, also `--github=...`, in either lane): setup passes
each one to `./install.sh`, which saves it in the opsctl settings. A bad value stops at once (exit 2).

The Builders need the agent kit's Claude plugins. The kit lives in this checkout (`plugins/`, docs/kit.md), so no extra
repo access is needed: `./install.sh` (its plugins step, also run by `opsctl update`) registers the kit's marketplace
from the checkout and enables the plugins for this user. Its tools step installs the kit's CLI
tools at pinned versions: semgrep (a uv tool, for the reviewer's MCP server) and CodeGraph (npm, for the codebase map).
Without `uv`, or when CodeGraph cannot be downloaded, it prints a `next:` line; run setup again after fixing it.

The `webhook` step skips the work lane, but first prints the manual step for each work repo: open
`https://github.com/<owner>/<repo>/settings/hooks/new`, payload URL `https://hub.example.com/p/github`, content type
`application/json`, the secret is the hub owner's `GITHUB_WEBHOOK_SECRET` (ask them; setup never shows it), and only
the **Pull requests** event. The hook is optional: without it the listener still marks a job done once `gh` shows its
PRs merged.

## Another user (--user-only)

On a PC that is already set up, log in as the new user, sign in to `gh`, and run the command with `--user-only`
(and that user's lane), for example `--lane personal --user-only`. The PC owner's pieces say **skipped**; the user
gets their own keyring or files, Claude token, coding setup, PC agents (personal lane) and device.

## Options
- `--dry-run`: print the plan, change nothing.
- `--only <step>`: run one step, for example `--only cloudflare`.
- `--from <step>`: start at that step.
- `--lane personal|work`: asked when missing. `--user-only`: see above.

## Job repos given as a bare name
A hub job whose repo is just `personal-planner` (no owner) runs as `<owner>/personal-planner`, where the owner is the
lane's GitHub login (`github.default` in `~/.config/opsctl/settings.json`; `opsctl status` shows it). The hub note
for the job says `repo <owner>/<name>`. With no default login set the job fails with a note that says so; anything
that is not `name`, `owner/name` or a GitHub URL is still refused.

## Where things live
| What | Where |
|---|---|
| Progress | `~/.config/ops/setup.state` (`$XDG_CONFIG_HOME/ops/` when that is set; the same base opsctl reads) |
| Generated secrets | `~/.config/ops/secrets.env` (0600) |
| Cloudflare ids and AUDs (no secrets) | `~/.config/ops/cloudflare.json` (0600) |
| Claude and Cloudflare API tokens | keyring (`claude-code`, `ops-setup`), or `~/.config/ops/claude-token` and `~/.config/ops/cloudflare-api-token` (0600) |
| Website settings and its backups | `~/code/personal-planner/.env`, `.env.bak-<date>` |
| Hub database backups | `~/.local/state/ops/ops-hub-<date>.sql` |
