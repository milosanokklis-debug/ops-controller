# Owner steps

Everything here needs you: a login, a secret, a physical PC or a live check. The rest runs on its own.

## Set up a user

The easiest way is the guided `setup.sh`, one command per user that runs everything below and the other
repos' sign-ins in order (`bash <(gh api repos/milosanokklis-debug/ops-controller/contents/setup.sh -H 'Accept: application/vnd.github.raw')`): [setup-user.md](setup-user.md). This section is what its `coding` step runs.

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
bin/opsctl status                        # this user: lane, device, accounts, units, linger, outside, personal
```

What a full setup does, in order:
1. checks the PC's tools: python3, git, gh, claude, npm, secret-tool, systemctl, loginctl (and docker, cloudflared
   for the other PC pieces). A missing one is a `next:` line: install it once per PC, then run setup again.
2. pulls this checkout (fast-forward only); nothing else is cloned: opsctl clones each job's repo itself into
   `~/code/<repo>` (settings `work_root`) when the job starts
3. the ops-hub client, the agents (`agents/*.md` to `~/.claude/agents`) and this repo's skills (`skills/<name>/` to
   `~/.claude/skills/<name>/`; other skills there are left alone)
4. Claude Code: checks you are signed in (`~/.claude.json`) and that a token is in your keychain (or, with no keyring, in `~/.config/ops/claude-token`, 0600; opsctl and the listener read it, and `opsctl status` says which store it used)
5. GitHub: checks `gh` is signed in; with no map yet, your gh login becomes the default account
   - prune: drops plugin registry entries that point into /tmp scratch dirs (docs/kit.md)
   - plugins: enables the agent kit's Claude plugins the Builders use (kit-code, with kit-core and agent-skills, and
     the design plugins: kit-design, hallmark, design-and-refine, taste-skill, vercel-react-skills) at
     user scope: `claude plugin marketplace add <this checkout>` for `agent-kit` (the kit lives in `plugins/`,
     docs/kit.md) when it is missing or points elsewhere, then `claude plugin marketplace update agent-kit`;
     `claude plugin marketplace add` for any of addyosmani/agent-skills, Nutlope/hallmark and 0xdesign/design-plugin
     this user does not know yet; then
     `claude plugin install kit-code@agent-kit --scope user`, `kit-design@agent-kit` and
     `vercel-react-skills@agent-kit` (each pulls in its dependencies). A kit plugin whose installed version differs from `plugins/<name>/` gets
     `claude plugin update <id> --scope user`. Any other marketplace this user already has is left as it is.
   - guard: fails setup and names the path when `agent-kit`'s source, a user-scope kit plugin's install path, or a
     symlink in `~/.claude/agents` or `~/.claude/skills` still points into the kit's former repo (docs/kit.md).
   - tools: semgrep (uv; without it a `next:` line) and CodeGraph (npm) at their pinned versions.
   - imagegen: checks (`claude mcp list`) that the claude.ai Figma connector is connected; while it is not,
     it prints the sign-in link (below) as optional: only a job that needs Figma image generation uses it
6. settings `~/.config/opsctl/settings.json` (lane, the repo-to-account map), and `~/.config/ops/secrets.env`
   (created empty, 0600, never read)
7. the systemd --user units (listener, watchdog, cleaner), enabled and started; linger so they run after logout
8. the device key (`ops-hub keygen`; the private key goes to your keychain) and the registration you do on the website

Before the units step, a `migrate` step cleans up what an earlier version left: it stops the listener, drops the old
setup stamps, parks a run of the removed `opsctl run` loop, and the units step starts the listener again.

Flags: `--lane personal|work` (required), `--user-only`, `--github OWNER/*=LOGIN` (repeatable), `--dry-run`.

### This PC (personal, the first user)

This PC already runs an older setup. Upgrade it in place, from the ops-controller checkout you have now:

```bash
cd <your ops-controller checkout>
git pull
./install.sh --lane personal --dry-run
./install.sh --lane personal
```

Migration note: the kit's former folder is no longer needed (docs/kit.md lists what is left there); setup leaves it as it is.
Setup stops the listener, migrates its state and starts it again, so a running job is not broken: an agent that is
running keeps running and the listener adopts it again. A run of the removed `opsctl run` loop is parked: its hub
lease runs out; to finish that work, create it again as a coding job on the website. Jobs already in progress keep
their worktrees; new jobs clone into `~/code/<repo>`. The units still run this checkout, which sits inside the old
folder. To free it, move to a checkout of its own (the units switch to it and the listener restarts):

```bash
gh repo clone milosanokklis-debug/ops-controller ~/code/ops-controller
cd ~/code/ops-controller
./install.sh --lane personal
```

Then you can delete the old folder yourself; nothing here does.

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

Optional, for a job that needs Figma image generation: open
https://claude.ai/settings/connectors with the Claude account this user's Claude Code uses, connect Figma and sign in
with a free Figma account. Every lane user on that Claude account then reaches it. Until then such a job waits:
it raises a "HELPMEE (image generator sign-in)" with this link (or "HELPMEE (image generator failing)" with the
error when Figma fails or runs out of credits); answer it `done` once Figma works. Generation spends the free plan's
Figma AI credits; there is no paid plan or API key.

When a job needs a new look (a new site or page, a redesign, a new palette), it asks you to pick the art direction
before anything is built: a question `ART DIRECTION (round <n>)` on the website. The images are in the question: 2 to
5 options, each with its letter, a short note and a picture you can tap to enlarge. Pick one (notes welcome), or write
what to change; the job then comes back with new images as the next round. Only you can answer it.

`HELPMEE (art direction images)` means the images could not be made or uploaded, so the question was not asked. The
text says what failed. If it is about the website address or the upload, do the steps in "Job attachments" below, then
answer `done` and the job tries again.

An already registered device keeps its lane: setup refuses another `--lane`. A new lane is a new device
(`ops-hub keygen --force`, register it, run setup with the new lane).

The device that is registered today as `opsctl-my-pc` keeps working: its key and id do not change. Its name on the
website is only a label; rename it to `<user>@my-pc` if you like. Jobs started under the old name start fresh once
instead of resuming.

### The work lane: a work PC, or another user on a PC

The user name is chosen at setup, not fixed: the work lane can be a separate PC or another OS user on the PC that
already runs the personal lane (the examples below use a generic user).

On a new work PC, install the machine tools first (git, gh, python3, node/npm, Claude Code, secret-tool; the
setup's first step lists what is missing). Then the first user signs in to gh, clones ops-controller and runs the
full setup:

```bash
gh auth login --hostname github.com --git-protocol https --web
gh repo clone milosanokklis-debug/ops-controller ~/code/ops-controller
cd ~/code/ops-controller
./install.sh --lane work --dry-run
./install.sh --lane work
```

To add another OS user to a PC that is already set up (for example a work account on this PC), log in as that user
and run the user-only setup. It does the same per-user steps (this user's key, Claude and GitHub checks, config,
units, device) and only checks the machine-wide prerequisites (packages, docker, cloudflared) without installing
anything:

```bash
gh auth login --hostname github.com --git-protocol https --web
gh repo clone milosanokklis-debug/ops-controller ~/code/ops-controller
cd ~/code/ops-controller
./install.sh --user-only --lane work --dry-run
./install.sh --user-only --lane work
```

Then the same `next:` lines as above, signed in with that user's own Claude and GitHub (work) accounts, and that
user's own device registration with lane **work**.

### Secrets
Put this user's secrets in `~/.config/ops/secrets.env` (setup made it empty, `chmod 600`). Only the Devops agent may
use it (every other agent is started with the tools that read it denied); it copies values into each project's own secret store. Each user
has their own file.

## The other PC pieces (ops-qol-agents) per user
ops-qol-agents (the Canvas, email and scout feeds, and the concierge) is set up per PC today. For one device per user
it needs, in its own repo (a separate part changes it; not this one):
- its device name with the user, `ops-qol-agents:<user>@<host>`, and its lane
  chosen at setup instead of fixed
- its config, keychain entries (device key, Gmail refresh tokens, ElevenLabs key) and `ops-pc timers install` units
  under that user's home and `systemctl --user` (they already are), plus linger for that user
- the concierge port per user (it is fixed at 127.0.0.1:8788, so a second user's concierge cannot start), and one
  tunnel hostname per user, or only one user on a PC runs the concierge and Kokoro
- Kokoro (docker) and cloudflared stay machine-wide: the PC's first user installs them once

## After a reboot
Everything local comes back by itself; nothing needs a manual start. What starts each part:

| Part | Started by |
|---|---|
| opsctl-listen, opsctl-watchdog/clean/update timers | `systemctl --user` units, enabled by `opsctl setup`; linger keeps them running without a login |
| ops-pc-concierge, ops-pc-canvas/email/scholarships timers | `systemctl --user` units, enabled by ops-qol-agents' `install.sh` |
| ops-hub-backup.timer (nightly local backup) | `systemctl --user` unit, installed by ops-hub's `scripts/install-backup-timer.sh` (setup.sh's `hub` step) |
| website container `personal-planner-planner-1`, `kokoro` | docker, with restart `unless-stopped` |
| docker.service, containerd.service, cloudflared.service (the tunnel) | system units, enabled once with sudo |
| network-online.target | NetworkManager-wait-online.service (system) |

The listener's unit has `Restart=always` and `StartLimitIntervalSec=0`: network-online.target is a no-op in the user
manager, so when the network is slow at boot it simply retries every 30 s until it is up. The hub itself runs on
Cloudflare and needs nothing here.

Check it any time with `opsctl doctor` (read-only): one line per part, `ok`, `gap`, `unknown` or `info` (a unit that
failed its last run but still starts at boot), with a `fix:` line for each gap; it exits 1 when there is a gap.
`opsctl status` shows the same as one `autostart:` line. On a fresh PC, the root steps (setup.sh prints each one when
it is missing and never runs sudo itself):
```bash
sudo loginctl enable-linger <user>
sudo systemctl enable --now docker.service containerd.service cloudflared.service
sudo systemctl enable NetworkManager-wait-online.service
```

## A signed-in browser for Devops (optional, per lane)
Without it nothing changes. With it, Devops can do a web step that has no CLI or API (a GitHub settings page, a new
token) in one Chrome profile you name for that lane. Run these in your own shell, in the desktop session you sign in
from; agents are refused.

Each lane has its own browser. Without `OPSCTL_INSTANCE` they act on the default lane. For the hub lane put the
variable in front of every command:
- `OPSCTL_INSTANCE=hub opsctl browser check`
- `OPSCTL_INSTANCE=hub opsctl browser setup --user-data-dir <dir> --profile-name Default`
- `OPSCTL_INSTANCE=hub opsctl browser allow <host>`
- `OPSCTL_INSTANCE=hub opsctl browser off`

1. Set up: `opsctl browser check` prints the command that makes a Chrome data dir of the lane's own. Run it, sign in to
   GitHub there with that lane's account, close that Chrome, then
   `opsctl browser setup --user-data-dir <dir> --profile-name Default`. Chrome's default data dir does not work (Chrome
   refuses to automate it), and one data dir serves one lane only.
2. Check: `opsctl browser check` (or `opsctl browser check --json`) names each problem with its fix, then says `signed
   in` or `signed out` for GitHub (a site you added: `cannot tell`). `keyring`: the login keyring that protects the cookies is locked; unlock it (log in to
   the desktop). The listener needs it unlocked too.
3. Allow another site: `opsctl browser allow <host>`. The start list is `github.com` only.
4. Turn it off: `opsctl browser off` forgets the profile and the added sites. To end the sign-in too, sign out in it.

While Devops uses the profile, keep that Chrome closed; when yours has it open, Devops leaves it alone and asks you.
Devops asks you on the job, and goes on after your answer:
- `HELPMEE (browser sign-in)`: a password, code, passkey or CAPTCHA screen. Clear it yourself in that profile, close
  Chrome, answer `done`. Never write a password or code in the answer.
- `HELPMEE (browser confirm)`: one exact change (page, button, form). `yes` allows it once within 24 hours; anything else
  means no.
  Answer it on the website or in the lane console: a `yes` through the Concierge does not count. A step that sends a
  password or key, or more than fits in the question, stays yours to do.

Left out, because their terms do not allow it (read 2026-12-21): `claude.ai` and `claude.com` (Anthropic's Consumer Terms,
section 3: no access "through automated or non-human means") and `cloudflare.com` (Self-Serve Agreement 2.2.1(e): no
scripts that generate automated requests; its API and `wrangler` cover it). GitHub's Acceptable Use Policies bar scraping
and bulk automation, not single account actions.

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
4. Lanes: a work-lane job is claimed only by the device of the user set up with `--lane work` (`opsctl status` as each user).
5. Two users on one PC: `opsctl status` as each shows their own lane, device, Claude and GitHub accounts; a job of
   one lane never starts under the other user (`ps -o user,cmd -C claude`).
6. Idle: with an empty queue, `ps -eo pid,cmd | grep [c]laude` on either PC shows no agent; only
   `opsctl listen` runs.
7. Cleaner: `systemctl --user start opsctl-clean.service`, then `journalctl --user -u opsctl-clean`.

## Updates (hourly)
`opsctl-update.timer` runs `opsctl update` on each user every hour, and a failed pass retries itself with backoff
(docs/update.md): it pulls every repo
(ops-controller, ops-qol-agents, personal-planner and the other clones in `~/code`) with `--ff-only`, re-runs the
installers of the repos that moved, restarts the listener, the concierge and the website container (where it runs),
checks them and rolls back a repo whose check fails. Repos with local changes or on another branch are skipped and
reported; env files, secrets and setup.sh are never touched. It waits (at most 10 min) only while an agent is
starting on this device; running agents keep running across the listener restart. Run it by hand with
`opsctl update --dry-run` (the plan) or `opsctl update`; `opsctl status` shows the last result and
`journalctl --user -u opsctl-update` the log. Failures go to the board as `update: <user@host> needs attention`.
The first time, on each device and user: `git -C ~/code/ops-controller pull --ff-only`, then `./install.sh --lane
<lane>` (that installs the timer); from then on it updates itself.

## Builds at once, multi-repo jobs, Devops fixes
- Builds at once: each device runs at most `max_builds` Builders (settings.json, 1-10, default 2) and at most
  `max_builds_per_repo` on one repo (1-10, default 3), each in its own worktree. Two jobs on the same branch never
  run at once. A job without room (its repo, or one of its related repos, is full here, or its branch is in use) is
  held: the listener keeps its lease and starts it when there is room. Qualifiers (at most 2) never count toward
  `max_builds`, and the usage pause still stops new Builders. Instances on one PC share the limit: each counts the
  others' running Builders against its own `max_builds`, but may always run at least one Builder, so the PC can run
  one more than the larger `max_builds`. Change them with `"max_builds": 3` or
  `"max_builds_per_repo": 1` (the old one-per-repo rule) in `~/.config/opsctl/settings.json`, then
  `systemctl --user restart opsctl-listen`.
- Multi-repo jobs: a job keeps its main `repo` and may list up to 5 `related_repos` (owner/name). The Qualifier
  adds them when the task spans the website, the hub, the PC agents or opsctl; the hub stores them. The Builder gets
  a worktree per repo on the same branch `ops/<job id>`, opens one PR per repo it changed (each linking the others),
  reports every PR url, and the job is done only when every PR is merged, or dropped with a reason. All of a job's
  repos must use the same GitHub account in the settings. A hub that does not return `related_repos` yet gives
  single-repo jobs, as before.
- Devops fixes: when Devops finds a fault in one of your repos (code, repo config, CI), it fixes it on a branch
  `devops/<topic>`, and `opsctl job fix-pr` runs the default branch's `scripts/verify.sh` on the fix, checks every
  pushed commit, pushes the branch, opens the PR and
  turns on auto-merge (squash), so it merges once CI and the required checks pass; the PR shows in the job's
  progress. It never pushes to main, never force-pushes, never skips hooks or CI, never changes `.env*`, keys,
  secrets, `.claude/settings*` or branch protection, and never touches a repo outside your GitHub accounts. Local
  fixes (a service restart, re-running an installer) it does directly and logs. A fix that changes CI or the
  checks themselves (`.github/`, `scripts/verify.sh`) is opened without auto-merge: you review and merge it.
- Kit faults: when the cause was a kit fault, in the kit itself (opsctl, the listener, an agent, a skill or plugin, the
  hub, the setup or the update tooling), Devops in any lane, after unblocking the job, files it with `opsctl job
  kit-fault` as one hub-lane job on the right hub repo, with the error, where it was seen and the workaround. When that
  kit fault already has an open job, the new report is added to it as a sighting instead. The job waits on the hub board
  for the Qualifier and your approval like any other; once its fix merges, `opsctl update` (and the hourly timer) brings
  it to every lane. It needs hub contract v3.53 (migration 0033): an older hub makes the command say `hub too old for
  kit-fault`, and Devops goes on.

## The Taskmaster: tests of finished jobs
Nothing to set up. After a job is done, an agent tests it on the version that runs and records the result (docs/design.md,
Taskmaster). `opsctl taskmaster list` shows the results of this lane.
- Turn it off, or change how many runs a lane may start per day: the hub setting `taskmaster_daily` (0 is off, default 24).
  Signed in to the hub as yourself (not a device key): `PUT /v1/settings` with `{"taskmaster_daily": 0}`.
- Steps only you can do are stored as to-dos on the hub. The list on the website is part 2
  (docs/plans/taskmaster-website.md).

## Steps you finish on the website (hub v3.110)
When a job waits for one of these, its message links to the place. The job goes on by itself.
- **A missing credential.** Connections page, the row of the device, "Add credential". The value is encrypted in your
  browser for that device, tried there and stored only when it works. For `planner-access`, the website's own token:
  Cloudflare Zero Trust, Access, Service Auth, rotate `opsctl-planner`. The client id stays; the old secret stops
  working, so tick every device that has the row.
- **A branch that must go back.** The job page shows the commits that would leave the branch, with one button. They stay
  readable on GitHub by their sha: replace a secret that was in one of them.
- **A branch or backup tag that must go** (hub v3.111). The job page shows the repo, the ref, its commit, the other refs
  that still hold it and the PR that would close, with one button. The PC makes a private backup first, in
  `ref-backups/` of its opsctl state folder (`~/.local/state/opsctl/`, or `opsctl-<name>` for a named instance); the page
  shows the path afterwards. The backup is on that PC only and stays until you delete it. To get the ref back into a
  clone: `git fetch <path> <ref>:<ref>`. GitHub may still show the commit to anyone with its link: replace a secret that
  was in it.

## Job attachments (screenshots from and to the website chat)
After merging, in this order:
1. Re-run setup's cloudflare step (`./setup.sh --only cloudflare`): it creates the `opsctl-planner` service token on
   the website's Access app and adds its client id to `ACCESS_SERVICE_CLIENT_IDS` in the website's `.env`.
2. Give each listener user the token: the website's Connections page, `planner-access` (above), or on the PC `opsctl
   planner-token set` (client id, then secret, two lines on stdin or hidden prompts). It is stored in that user's keyring. Setup does it for the user it runs as; otherwise it prints a
   `next:` line. The secret is never printed, and an agent of that user can read the token from the keyring (it only
   opens the two attachment routes: reading the owner's files, and storing an agent's images).
3. Restart the concierge (`systemctl --user restart ops-pc-concierge`) BEFORE rebuilding the website: an old concierge
   refuses image bodies over 64 KB and the website's outbox would stall.
4. Rebuild the website.
5. Update the listener (`opsctl update`, or the timer) and set `planner_url` in `~/.config/opsctl/settings.json` (or
   `OPS_PLANNER_URL` in the listener's environment) to the website's URL, e.g. `https://golem.<your domain>`. Each
   listener instance has its own file: the hub listener (`opsctl-listen@hub`) reads
   `~/.config/opsctl-hub/opsctl/settings.json`. The keyring token is one per user, so step 2 is done once.
Files land in `~/.local/state/opsctl/attachments/<job id>/` (never in a repo) and go when the job is done. A failed
fetch never stops a job: the agent gets a progress note and runs `opsctl job attachments` to retry.

The same setup lets agents show you images: `opsctl console attach` (consoles) and `opsctl job attach` (jobs). Without
it they exit 1 and name what is missing; the text reply is not affected. To check it, ask a console to attach a
screenshot. "the website needs an update" means step 4 has not run since the website got agent images.

## UI reference library (once per PC)
The library's screenshots need one folder that every user on the PC can read. Run this once, as a user with sudo:
```bash
sudo install -d -o agent -g agent -m 0755 /srv/ui-library
```
Then, as `agent`: `opsctl ui-lib root --share` copies the captures made so far. Without this step only `agent` sees
images; the other users still get the notes and links.

To look through the library, run `opsctl ui-lib sheet` as `agent` and open the file it prints
(`/srv/ui-library/contact-sheet.html`) in a browser. Run it again after entries were added.

To add a site we made for you, tell the lane console "I like the new stock page, add it to the library". It adds only
what you name. A site of the work lane stays visible to the work lane only.

## Upgrade to this version (per device and user)
1. Stop the listener: `systemctl --user stop opsctl-listen` (running agents keep running).
2. `git -C ~/code/ops-controller pull --ff-only`, then `./install.sh --lane <lane>`.
3. State: no migration needed. Slots saved by the old version are adopted as they are; their repos count as busy
   once the hub shows their job. Optional: set `max_builds` (above).
4. Start it: `systemctl --user start opsctl-listen`, then check `opsctl status` and
   `journalctl --user -u opsctl-listen -f`.

## Useful
- `opsctl status`, `opsctl listen --dry-run`, `journalctl --user -u opsctl-listen -f`.
- Pause Builders by hand: `opsctl usage near --minutes 120`; lift it: `opsctl usage ok`.
- A repo you already had at `~/code/<repo>` is used for its jobs but never cleaned: remove its `ops/` branches and
  `~/code/.wt/<repo>/` worktrees yourself when you like.
