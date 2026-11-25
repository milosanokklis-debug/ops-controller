# ops-controller

`opsctl` takes jobs from the ops-hub queue and runs the new_ai_setup controller on them, headless. It renews the
job's lease and sends heartbeats every 60 s, relays questions the controller cannot answer, and completes the job
with the PR link. Python 3 standard library only; hub calls go through the `ops-hub` CLI (client-v0.1.0).

How the kit runs, and how opsctl drives it: [docs/how-new-ai-setup-runs.md](docs/how-new-ai-setup-runs.md).

## Commands
- `bin/opsctl init`: make the device key with `ops-hub keygen` (first run only) and print the public key and device name to register on the website.
- `bin/opsctl run`: poll the queue (claim every 30 s while idle) and run each job.
- `bin/opsctl run --job-file job.json`: run one job from a local file, with no hub.
- `bin/opsctl run --dry-run`: show the job claim would take, then exit.
- `bin/opsctl status`: current job, run phase and last heartbeat, from the local state file only.

## Checks
`bash scripts/verify.sh` (stdlib unittest; CI runs the same).
