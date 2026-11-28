# Design: the event-driven coding setup (PC side)

Hub contract: ops-hub `docs/contract.md`, "Contract v3: coding jobs".

## Flow
draft → qualifying → (needs_answers ↔ qualifying) → awaiting_approval → approved → building → review → done.
The listener claims `{stage: qualifying}` and `{stage: approved}` and starts the Qualifier or the Builder in the
job's place: the Qualifier in `<state>/qualify/<job>`, the Builder in its own worktree
`<work_root>/<owner>/.wt/<repo>/<job>` on `job.branch` or `ops/<job>`. It picks each session id itself
(`--session-id`) and posts it as `session_ref`, so any later run can `--resume` it.

## Leases and liveness
- The listener holds the lease of every job it claimed and renews it every 60 s while the job has a slot, with no
  model running: the agent runs, waits (it asked and exited), or is dead (exited unfinished or killed).
- A dead Builder is never relaunched by the listener alone. The watchdog marks the job stalled (dead slot 5 min, or
  agent log idle 30 min, or a question with no Steven 30 min, or an unheld job idle 30 min); the listener starts
  Devops; Devops runs `opsctl job restart`; the listener resumes the session (or starts a fresh one from the
  progress log and branch). A dead slot held 6 h is completed failed: the hub retries the job.
- A restarted listener adopts its agents from `state.json` (pid + session id); stopping it leaves agents running.

## Questions
- Builder `opsctl job ask` → steven question + question flag → the listener first checks `opsctl/rules.py`
  (money, publishing or messaging, secrets or accounts, deleting data, changing the goal). A match goes to the
  owner as HELPMEE with no model; otherwise BigBossSteven runs (at most twice per question, then HELPMEE).
- When every open question of the job is answered, the listener resumes the waiting agent with the answers.

## Prompt hygiene
Only the hub job's task, the approved handoff and answers from the owner or Steven are instructions. Questions,
flag reasons, progress entries, notes and Devops notes reach a prompt only inside `<<<data:...>>>` blocks with a
nonce end marker; one-line fields are flattened. Agents get an allowlisted env (no API keys, no ambient tokens),
deny rules for `~/.config/ops/**` (all but Devops), and `opsctl job` refuses other jobs and other roles' calls.

## Usage limit
A local usage reading (stream-json rate-limit events, statusline, `opsctl usage near`) or the hub's lane flag near
the limit stops Builder claims and resumes; the listener PUTs `near_limit` to the hub, which pauses every stage's
claims in the lane until it resets.

## Lanes
Each device has one lane in its settings and is registered to that lane on the hub. The listener refuses to start
without a lane, never launches for another lane's job, and stops claiming on a mismatch.

A device is one OS user on one PC, named `<user>@<host>`: two users on one PC are two devices, each with its own
lane, device key (that user's keychain), Claude and GitHub logins, settings, secrets file, state, worktrees, Claude
session store and systemd --user units. Nothing is shared between users and nothing is system-wide except linger.
`opsctl setup` (install.sh) sets up one user; the hub needs no change.

## Cleaner
Daily, only when no job builds and the device holds none: ops/ and job branches merged, done or stale (14 days)
go, each side judged by its own tip; a tip that is not merged is tagged `deleted/<branch>/<date>` on origin first.
Dirty worktrees, failed tags and anything else it cannot remove go to the board as a draft job with the devops flag.

## Updates
Weekly (and by hand, or on a hub "update" command), only when no job builds and the device holds none: every repo
is pulled with `--ff-only` (dirty or off-branch repos are skipped), installers re-run for the repos that moved, the
services restart and are health-checked, and a failed check rolls that repo back. No model runs; failures go to the
board as a devops-flagged draft job. The pass and the hub's command routes: [update.md](update.md).
