# ops-controller

`opsctl` takes jobs from the ops-hub queue and runs the new_ai_setup controller on them, headless. It renews the
job's lease and sends heartbeats every 60 s, relays questions the controller cannot answer, and completes the job
with the PR link. Python 3 standard library only; hub calls go through the `ops-hub` CLI (client-v0.1.0).

How the kit runs, and how opsctl drives it: [docs/how-new-ai-setup-runs.md](docs/how-new-ai-setup-runs.md).

## Install
```bash
gh release download client-v0.1.0 -R milosanokklis-debug/ops-hub -p 'ops-hub-client-*.tgz' --clobber
npm install --no-save ./ops-hub-client-0.1.0.tgz   # puts ops-hub in node_modules/.bin, which opsctl finds
```
Settings: `OPSCTL_KIT` (the kit main checkout; default: the kit this repo sits in), `OPSCTL_STATE_DIR`
(default `~/.local/state/opsctl`), `OPS_HUB_CLI`, `OPSCTL_KEYCHAIN=off` (skip the token lookup), `OPS_HUB_KEY_STORE=file` (where the keyring hangs), and the CLI's own `OPS_HUB_URL` / `ops-hub set-device`.
For unattended runs the owner stores a `claude setup-token` token with
`secret-tool store --label=claude service claude-code account oauth-token`; opsctl passes it to claude only.

## Commands
- `bin/opsctl init`: make the device key with `ops-hub keygen` (first run only) and print the public key and device name to register on the website.
- `bin/opsctl run`: poll the queue (claim every 30 s while idle) and run each job.
- `bin/opsctl run --job-file job.json`: run one job from a local file, with no hub.
- `bin/opsctl run --dry-run`: show the job claim would take, then exit.
- `bin/opsctl status`: current job, run phase and last heartbeat, from the local state file only.

## Checks
`bash scripts/verify.sh` (stdlib unittest; CI runs the same).
