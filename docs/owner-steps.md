# Owner steps

Everything here needs you: a login, a secret, a physical PC or a live check. The rest runs on its own.

## Once per PC (personal PC and work PC alike)

1. Check out this repo (on the personal PC it already sits in `new_ai_setup/projects/ops-controller`).
   On the work PC, clone both repos first:
   ```bash
   git clone https://github.com/milosanokklis-debug/new_ai_setup ~/code/new_ai_setup
   git clone https://github.com/milosanokklis-debug/ops-controller ~/code/new_ai_setup/projects/ops-controller
   cd ~/code/new_ai_setup && ./setup.sh
   ```
2. Log in to Claude Code with your subscription (`claude`, then `/login`). For unattended runs, store a token:
   `claude setup-token`, then `secret-tool store --label=claude service claude-code account oauth-token`.
3. GitHub: `gh auth login` with the account for this PC (personal account here; the **work** account on the work
   PC). With more than one account, map repos to accounts in `~/.config/opsctl/settings.json`:
   ```json
   {"lane": "work", "github": {"default": "<work login>", "accounts": {"<org>/*": "<work login>"}}}
   ```
   A mapped account that is not logged in stops that job with a note; it never falls back to another account.
4. Install: `./install.sh --lane personal` here, `./install.sh --lane work` on the work PC
   (`./install.sh --lane work --dry-run` first shows every step). Then `loginctl enable-linger $USER` so the
   listener keeps running after logout. Run it from a shell whose PATH finds `claude`, `gh` and `npm`: the units
   keep that PATH.
5. Device key (needs the ops-hub client from step 4): `bin/opsctl init` prints a public key and a device name.
   Register it on the website (Devices) with lane **personal** on this PC and lane **work** on the work PC, then
   `ops-hub set-device <id> --url <hub url>`. Until then the listener's hub calls fail and it starts nothing.
6. Secrets: put every secret in `~/.config/ops/secrets.env` (`chmod 600`). Only the Devops agent may use it (the kit
   guard from part kit-devops blocks every other agent); it copies values into each project's own secret store.

## Hub (once)
- Apply the v3 migrations and deploy ops-hub (ops-hub docs/owner-steps.md v3.1). Until then the listener's stage
  claims get 404 and it starts nothing.

## Live checks (after the installs)
1. Personal job: create a personal-lane coding task on the website, answer the Qualifier's question, approve the
   brief. Watch it go to done with a PR and no further step from you.
2. Steven: a Builder question appears on the job page answered by Steven; a question about spending money shows up
   as HELPMEE instead.
3. Kill a Builder (`pkill -f 'agent ops-builder'`): within 30 minutes the job shows Stalled, Devops restarts it, and
   it finishes.
4. Lanes: a work-lane job is claimed only by the work PC (`opsctl status` on each PC).
5. Idle: with an empty queue, `ps -eo pid,cmd | grep [c]laude` on either PC shows no agent; only
   `opsctl listen` runs.
6. Cleaner: `systemctl --user start opsctl-clean.service`, then `journalctl --user -u opsctl-clean`.

## Useful
- `opsctl status`, `opsctl listen --dry-run`, `journalctl --user -u opsctl-listen -f`.
- Pause Builders by hand: `opsctl usage near --minutes 120`; lift it: `opsctl usage ok`.
