# Set up a user, step by step

One command sets up everything for one OS user (a person's login on a PC): the tools check, GitHub, the code, Claude
Code, your secrets file, the coding setup, the PC agents, the hub, the website and this user's device. You run it once
per user. Running it again is always safe: finished steps say **done** and nothing changes.

You never type a password into the script. Each sign-in opens that service's own page in the browser, and each token
is pasted into the tool that keeps it (your keychain), not into the script.

## This PC (personal)

The first user on a new PC, or this PC (zeepo). Do these in order.

1. Open a terminal (Ctrl+Alt+T).
2. Install the GitHub command line, `gh`, if `gh --version` says "command not found":
   follow https://github.com/cli/cli/blob/trunk/docs/install_linux.md (Debian/Ubuntu: the "apt" part).
3. Sign in to GitHub:
   ```bash
   gh auth login --hostname github.com --git-protocol https --web
   ```
   It shows a one-time code and opens github.com in the browser. Paste the code, click **Continue**, then
   **Authorize github**. Back in the terminal it says "Logged in as …".
4. Look at the plan first (changes nothing):
   ```bash
   bash <(gh api repos/milosanokklis-debug/ops-controller/contents/bootstrap.sh -H 'Accept: application/vnd.github.raw') --lane personal --dry-run
   ```
   You get twelve lines, one per step, each saying **done**, **skipped** or what it **would** do.
5. Run it for real (the same line without `--dry-run`):
   ```bash
   bash <(gh api repos/milosanokklis-debug/ops-controller/contents/bootstrap.sh -H 'Accept: application/vnd.github.raw') --lane personal
   ```
6. Answer what it asks. Each step prints one line saying what happens next. In order:
   1. `tools`: checks git, gh, node, npm, secret-tool, claude, docker, sqlite3 and cloudflared. If one is missing it
      stops and prints the exact install command (for example `sudo apt install -y docker.io`). Run that, then step 5
      again. The script never runs sudo itself.
   2. `github`: if you skipped step 3, the GitHub page opens (same clicks as above). It asks **Your name for git
      commits** and **Your email for git commits** if git doesn't know them yet.
   3. `repos`: clones the kit into `~/code/new_ai_setup` and ops-controller, ops-pc-agents, personal-planner and
      ops-hub into its `projects/`. A repo your GitHub account can't see is skipped, and it says so.
   4. `kit`: runs the kit's `./setup.sh` (Claude Code plugins and tools). Nothing to click.
   5. `claude`: **Claude** opens in the browser: sign in with this user's Claude account and click **Authorize**.
      Then Claude makes a long-lived token for the agents: the browser opens once more (click **Authorize**) and the
      terminal prints a token starting with `sk-ant-`. Copy it (select it, Ctrl+Shift+C). At the **Password** prompt
      that follows, paste it (Ctrl+Shift+V) and press Enter. Nothing shows while you paste; that is normal. Your
      `~/.profile` then loads it from the keychain each time you log in (log out and in once).
   6. `secrets`: your editor opens `~/.config/ops/secrets.env`, a list of names such as `LINK_SECRET=`. Type the
      values you have after the `=` (from your password manager), leave the rest empty, save and close the editor.
      Only you can read the file (mode 0600). The script never shows the values.
   7. `coding`: runs ops-controller's `./install.sh --lane personal` (agents, background services, this user's device
      key) and turns on "linger" so they keep running after you log out. If linger asks for a password, it stops and
      prints `sudo loginctl enable-linger <you>`: run that, then run the command again.
   8. `pc-agents`: sets up the Canvas, email and concierge helpers.
      - If it prints a public key and asks for **the device id the website gives the PC agents**: open the website's
        Devices page (it opens for you), add a device with that key and lane personal, and paste the id it shows.
      - **Canvas**: a Chrome window opens on Canvas. Sign in with your school account (and its two-factor step), then
        close the window.
      - **Google** client: paste the planner's Google client id, Enter, then its client secret, Enter (from the Google
        Cloud Console, APIs & Services, Credentials). Nothing shows while you paste.
      - Mailboxes: it asks for a short label (for example `school`, then `personal`). For each it prints a Google link:
        open it, pick that mailbox, click **Continue** and **Allow**. Press Enter on an empty label when done.
        Gmail only: **Microsoft** (Outlook) mailboxes aren't supported by the PC agents yet, so leave them out.
      - Kokoro (the voice) starts in Docker by itself.
      - Concierge token: paste the Access service token's client id, Enter, then its client secret, Enter (Cloudflare
        Zero Trust, Access, Service credentials).
      - The feed timers turn on by themselves.
   9. `hub`: asks **Do you own and deploy the ops-hub?** once. Answer `y` only on the PC you deploy from. Then
      **Cloudflare** opens in the browser: sign in and click **Allow** for wrangler. The script sends the hub
      secrets you put in your secrets file (names only on screen), backs up the hub database to
      `~/.local/state/ops/`, applies the database migrations, deploys and checks https://hub.milovonklis.cc/health.
      Names with no value yet show as "needs you": add them to the file and run `npx wrangler secret put <NAME>` in
      `~/code/new_ai_setup/projects/ops-hub`.
   10. `website`: checks that the website's `.env` (in `~/code/new_ai_setup/projects/personal-planner`) has APP_URL,
       ACCESS_TEAM_DOMAIN, ACCESS_AUD, CONCIERGE_URL, CONCIERGE_ACCESS_CLIENT_ID and CONCIERGE_ACCESS_CLIENT_SECRET.
       If one is missing it lists the names (never the values) and stops: add them (APP_URL is
       `https://golem.milovonklis.cc`, ACCESS_TEAM_DOMAIN is `little-heart-1c6e.cloudflareaccess.com`) and run the
       command again. Then it rebuilds the website container.
   11. `device`: prints this user's device id (`<user>@<host>`, for example `agent@zeepo`), the lane and a public key,
       and opens https://golem.milovonklis.cc/ops. Sign in there (Cloudflare Access sends a code to your email), open
       **Devices**, add a device with exactly that name, lane and public key, and paste the id the website shows back
       into the terminal.
   12. `finish`: a table with each step as done, skipped or "needs you", then `opsctl status`.
7. **Done looks like**: every line of the table says done (or skipped), and `opsctl status` shows your lane, `device: …
   registered as …`, Claude and GitHub signed in, and linger on.

## Work PC (work lane)

The same, with `--lane work`. On a new work PC, first install the tools the `tools` step lists, then steps 1–3 above,
then:

```bash
bash <(gh api repos/milosanokklis-debug/ops-controller/contents/bootstrap.sh -H 'Accept: application/vnd.github.raw') --lane work --dry-run
bash <(gh api repos/milosanokklis-debug/ops-controller/contents/bootstrap.sh -H 'Accept: application/vnd.github.raw') --lane work
```

Differences: `repos` clones only the kit and ops-controller, and asks once for **work repos to clone too** (type them
as `owner/name`, separated by spaces, or press Enter for none). `pc-agents`, `hub` and `website` are skipped (they
are personal pieces). Sign in with your work GitHub and work Claude accounts, and register the device with lane
**work**.

## Add another user (--user-only)

A second login on a PC that is already set up (for example a work account on this PC). Log in as that user, do steps
1–3 above with that user's own GitHub account, then:

```bash
bash <(gh api repos/milosanokklis-debug/ops-controller/contents/bootstrap.sh -H 'Accept: application/vnd.github.raw') --lane work --user-only
```

`--user-only` skips the machine pieces the first user already has: docker, sqlite3 and cloudflared checks, the Kokoro
container, the hub and the website. Everything else is this user's own: Claude login and token, GitHub, secrets file,
background services, device. Use `--lane personal --user-only` for a second personal user (the PC agents then run
for that user too, without Kokoro).

## Run it again, or start at one step

- Run it again: the same command. Finished steps say done; it continues at the step that stopped. A step that fails
  prints a `fix:` line with the exact thing to do; do it, then run the command again.
- `--dry-run`: print the plan, change nothing.
- `--only <step>`: run one step, for example `--only repos`.
- `--from <step>`: start at that step, for example `--from coding`.
- Progress is kept in `~/.config/ops/bootstrap.state` (step names and yes/no answers only, never a value). To redo a
  step that says done (for example to deploy the hub again), delete its line there and run it again.
- Already cloned? `~/code/new_ai_setup/projects/ops-controller/bootstrap.sh --lane personal` runs the same script.

More detail on each piece: [owner-steps.md](owner-steps.md).
