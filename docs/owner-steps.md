# Owner steps

Everything here needs you: a login, a secret, a physical PC or a live check. The rest runs on its own.

## Set up a user

The easiest way is the guided `bootstrap.sh`, one command per user that runs everything below and the other
repos' sign-ins in order: [setup-user.md](setup-user.md). This section is what its `coding` step runs.

The unit is an OS user, not a PC. Each user on a PC has its own Claude Code login, GitHub account, lane and device
key, and is its own device on the hub (`<user>@<host>`). A new PC is just its first user. Two users never share a
session store, worktree root, settings or secrets file: all of it lives under that user's home.

`./install.sh` (the same as `bin/opsctl setup`) sets up the user who runs it. Each step checks first and is skipped
when it is already done, so you can run it again at any time; a second run changes nothing. It writes only under
your home; the one system-wide change is `loginctl enable-linger <you>`. It never asks for or handles a password or a
token: every sign-in is printed as a `next:` line with the exact command for you to run, then you run setup again.

```bash
./install.sh --lane personal --dry-run   # the plan, changes nothing
./install.sh --lane personal             # do it; read the next: lines at the end
bin/opsctl status                        # this user: lane, device, Claude and GitHub accounts, units, linger
```

What a full setup does, in order:
1. checks the PC's tools: python3, git, gh, claude, npm, secret-tool, systemctl, loginctl (and docker, cloudflared
   for the other PC pieces). A missing one is a `next:` line: install it once per PC, then run setup again.
2. clones the kit to `~/code/new_ai_setup` (or pulls it, fast-forward only), pulls this checkout, and runs the kit's
   `./setup.sh` once per kit version
3. the ops-hub client, the four agents (`~/.claude/agents`), the kit's plugins at user scope
4. Claude Code: checks you are signed in (`~/.claude.json`) and that a token is in your keychain
5. GitHub: checks `gh` is signed in; with no map yet, your gh login becomes the default account
6. settings `~/.config/opsctl/settings.json` (lane, the repo-to-account map), and `~/.config/ops/secrets.env`
   (created empty, 0600, never read)
7. the systemd --user units (listener, watchdog, cleaner), enabled and started; linger so they run after logout
8. the device key (`ops-hub keygen`; the private key goes to your keychain) and the registration you do on the website

Flags: `--lane personal|work` (required), `--user-only`, `--kit <dir>`, `--github OWNER/*=LOGIN` (repeatable),
`--dry-run`.

### This PC (personal, the first user)

```bash
cd ~/code/new_ai_setup/projects/ops-controller
./install.sh --lane personal --dry-run
./install.sh --lane personal
```

Then run each `next:` line it printed, and run `./install.sh --lane personal` again until it prints no `next:`:
1. Claude Code: `claude`, then type `/login` and sign in with this user's Claude account.
2. Unattended token: `claude setup-token`, then
   `secret-tool store --label=claude service claude-code account oauth-token` and paste the token at its prompt.
3. GitHub: `gh auth login --hostname github.com --git-protocol https --web` with this user's account. More than one
   account: map them with `--github '<org>/*=<login>'` (or edit `github.accounts` in settings.json). A mapped
   account that is not logged in stops that job with a note; it never falls back to another account.
4. Linger: if `loginctl enable-linger <you>` asks for a password, run `sudo loginctl enable-linger <you>`.
5. Device: register it on the website (Devices) with the name, lane and public key setup printed, then
   `ops-hub set-device <device id> --url <hub url>`. Until then the listener's hub calls fail and it starts nothing.
   (`bin/opsctl init` still prints the key and the name on its own.)

An already registered device keeps its lane: setup refuses another `--lane`. A new lane is a new device
(`ops-hub keygen --force`, register it, run setup with the new lane).

The device that is registered today as `opsctl-zeepo` keeps working: its key and id do not change. Its name on the
website is only a label; rename it to `<user>@zeepo` if you like. Jobs started under the old name start fresh once
instead of resuming.

### The work PC, or another user on a PC

On a new work PC, install the machine tools first (git, gh, python3, node/npm, Claude Code, secret-tool; the
setup's first step lists what is missing). Then the first user signs in to gh, clones the kit and then
ops-controller into its `projects/` (the same layout as this PC), and runs the full setup:

```bash
gh auth login --hostname github.com --git-protocol https --web
gh repo clone milosanokklis-debug/new_ai_setup ~/code/new_ai_setup
gh repo clone milosanokklis-debug/ops-controller ~/code/new_ai_setup/projects/ops-controller
cd ~/code/new_ai_setup/projects/ops-controller
./install.sh --lane work --dry-run
./install.sh --lane work
```

To add another OS user to a PC that is already set up (for example a work account on this PC), log in as that user
and run the user-only setup. It does the same per-user steps (this user's key, Claude and GitHub checks, config,
units, device) and only checks the machine-wide prerequisites (packages, docker, cloudflared) without installing
anything:

```bash
gh auth login --hostname github.com --git-protocol https --web
gh repo clone milosanokklis-debug/new_ai_setup ~/code/new_ai_setup
gh repo clone milosanokklis-debug/ops-controller ~/code/new_ai_setup/projects/ops-controller
cd ~/code/new_ai_setup/projects/ops-controller
./install.sh --user-only --lane work --dry-run
./install.sh --user-only --lane work
```

Then the same `next:` lines as above, signed in with that user's own Claude and GitHub (work) accounts, and that
user's own device registration with lane **work**.

### Secrets
Put this user's secrets in `~/.config/ops/secrets.env` (setup made it empty, `chmod 600`). Only the Devops agent may
use it (the kit guard blocks every other agent); it copies values into each project's own secret store. Each user
has their own file.

## The other PC pieces (ops-pc-agents) per user
ops-pc-agents (the Canvas, email and scout feeds, and the concierge) is set up per PC today. For one device per user
it needs, in its own repo (a separate part changes it; not this one):
- its device name with the user: `ops-pc-agents:<user>@<host>` instead of `ops-pc-agents@<host>`, and its lane
  chosen at setup instead of fixed
- its config, keychain entries (device key, Gmail refresh tokens, ElevenLabs key) and `ops-pc timers install` units
  under that user's home and `systemctl --user` (they already are), plus linger for that user
- the concierge port per user (it is fixed at 127.0.0.1:8788, so a second user's concierge cannot start), and one
  tunnel hostname per user, or only one user on a PC runs the concierge and Kokoro
- Kokoro (docker) and cloudflared stay machine-wide: the PC's first user installs them once

## Hub (once)
- Apply the v3 migrations and deploy ops-hub (ops-hub docs/owner-steps.md v3.1). Until then the listener's stage
  claims get 404 and it starts nothing.

## Live checks (after the setups)
1. Personal job: create a personal-lane coding task on the website, answer the Qualifier's question, approve the
   brief. Watch it go to done with a PR and no further step from you.
2. Steven: a Builder question appears on the job page answered by Steven; a question about spending money shows up
   as HELPMEE instead.
3. Kill a Builder (`pkill -f 'agent ops-builder'`): within 30 minutes the job shows Stalled, Devops restarts it, and
   it finishes.
4. Lanes: a work-lane job is claimed only by the work user's device (`opsctl status` as each user).
5. Two users on one PC: `opsctl status` as each shows their own lane, device, Claude and GitHub accounts; a job of
   one lane never starts under the other user (`ps -o user,cmd -C claude`).
6. Idle: with an empty queue, `ps -eo pid,cmd | grep [c]laude` on either PC shows no agent; only
   `opsctl listen` runs.
7. Cleaner: `systemctl --user start opsctl-clean.service`, then `journalctl --user -u opsctl-clean`.

## Useful
- `opsctl status`, `opsctl listen --dry-run`, `journalctl --user -u opsctl-listen -f`.
- Pause Builders by hand: `opsctl usage near --minutes 120`; lift it: `opsctl usage ok`.
