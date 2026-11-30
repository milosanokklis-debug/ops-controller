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
- A Builder that exits rc 0 with the job still building and all its job-branch PRs merged is completed `done` by the
  listener (no dead slot). Any other exit leaves a dead slot.
- A dead Builder is never relaunched by the listener alone. The watchdog marks the job stalled (dead slot 5 min, or
  agent log idle 30 min, or a question with no Steven 30 min, or an unheld job idle 30 min); the listener starts
  Devops; Devops runs `opsctl job restart`; the listener resumes the session (or starts a fresh one from the
  progress log and branch). A dead slot held 6 h is completed failed: the hub retries the job.
- A restarted listener adopts its agents from `state.json` (pid + session id); stopping it leaves agents running.

## Build slots and multi-repo jobs
- At most `max_builds` Builders run per device (settings, default 2), one per repo. A job locks its `repo` and its
  `related_repos` (normalised owner/name) while its slot runs or waits; a dead slot locks nothing. The hub picks
  the approved job a claim returns, so a job on a busy repo becomes a `queued` slot: lease renewed, nothing
  launched, started oldest first once its repos are free, a slot is open and usage is ok. Qualifiers have their own
  limit (2).
- Work lane: before anything is fetched or cloned, the job's primary repo is checked with `gh api repos/<owner/name>`
  (the job's account). An owner that is not `github.default` and has no `github.accounts` entry (`owner/name` or
  `owner/*`) counts as the personal one; it, and a repo that is not found, fall back to `<github.default>/<name>`
  when that exists (`OPSCTL_REPO` names it). Otherwise the job fails at once with a note that says so, and nothing
  is cloned. Only a 404 counts as not found; other gh errors fail as they are. Related repos are not rewritten.
- A job with `related_repos` gets a worktree per repo on its branch; cwd is the primary's, `OPSCTL_WORKTREES` maps
  repo to path and each other worktree is an `--add-dir`. All its repos must map to one GitHub account. The Builder
  reports one PR per changed repo (`opsctl job review --pr A --pr B`); `done` with several PRs checks each is merged.
- Devops changes a repo only through `opsctl job fix-pr`: a `devops/<topic>` branch, `scripts/verify.sh` green, a
  plain push, a PR with auto-merge (squash); never main, force, env/key/secret/permission files or foreign repos.

## CI of a job's PR
A hub job's PR with red CI never waits on the owner.
- Once a review job's Builder has stopped on this device, the listener reads each of the job's PRs on its normal
  poll, at most once a minute per PR: `gh pr view --json statusCheckRollup,...`, with the job's GitHub account.
  It acts only when no agent of the job runs here, no stalled, devops, helpmee or question flag is up, and no
  restart is pending. The PR must be open, not from a fork, on one of the job's repos and on the job's branch.
- Green or pending: nothing; the merge goes as before. Red and behind its base (the compare API's `behind_by`):
  the listener updates the branch on GitHub (`PUT .../pulls/<n>/update-branch` with `expected_head_sha`, a merge,
  never a force) and re-checks. Still red, or conflicting: it sets the devops flag with the repo, PR, branch and
  failing checks. Devops then fixes the PR branch with `opsctl job ci-push`, or hands the failure to the Builder
  with `opsctl job handback`, and the listener resumes the Builder on the same branch with the check output.
- Each update and each Devops start is one attempt. The same red result counts again only after 15 min.
  `ci_fix_attempts` (settings, default 3, 1-10) attempts per PR, then a HELPMEE flag and note for the owner;
  `stalled` would only start Devops again. Every step posts a `CI: ...` hub note.
- A dead Builder slot of a review job is never completed failed after `hold_dead`, since its PR is open. The watchdog
  leaves it alone while a CI fix is in flight (under an hour old and not green yet).

## A merged PR makes the job done
Work repos have no webhook, so the listener does not wait for one. In any lane, it reads every review job's PRs with
gh (the same read as the CI watch, at most once a minute per PR, whatever state the Builder slot is in). When every
job PR is merged (on the job's repos and branch, never a fork), it completes the job `done` with the note
`merged: <urls> (seen by the listener)`, posts a progress note and drops the slot (a Builder still running ends on
its own) and its CI records. Only the device that holds the job can complete it: a refusal (another device's job, or
the webhook was first) is quiet and asked again at most hourly; a queued complete is never sent twice. A PR closed
without a merge leaves the job in review with one note. `opsctl job done` on a job the listener already completed
says so and exits 0. Then one update pass runs for the job's repos (next section).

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

## Lane console
One long-lived Claude Code session per lane, the lane console (hub contract v3.16, `agents/lane-console.md`). The
owner talks to it from the hub's work screen; the hub also wakes it with event batches when a job of the lane changes
state, gets a question or a flag. It has the full job board of its lane and every tool as the lane's OS user (no
sudo, no deny list).
- Runner: `opsctl/console.py`, a thread of the listener (`opsctl listen`) with its own hub client, so the 30 s job
  poll never delays it. While idle it reads `GET /console/pending` every 2 s; when work is due it claims the turn and
  runs `claude -p --agent lane-console --permission-mode bypassPermissions --output-format stream-json --verbose`,
  `--resume <session>` when the hub has a session whose transcript exists, else `--session-id <new>` (posted to
  `/console/state` at once). cwd is the lane user's home, never the kit root; the prompt goes on stdin, with hub
  event bodies in a data block.
- Output: claude's stream-json goes to `$STATE/logs/<n>.json`, which the runner tails (`opsctl/console_stream.py`)
  and appends at most once a second as `text`, `tool` (`{name, input, result}`, short summaries) and `status`
  entries, with ids `<turn id>:<n>` so a retried batch is stored once. The running tool is the status line.
- One turn at a time: nothing is claimed while a turn runs; owner messages sent meanwhile wait in the hub for the
  next turn. Stop (from pending or any turn reply) kills the process group, TERM then KILL after 10 s, and finishes
  `stopped`. The token is renewed every 10 min; a turn longer than 5.5 h is killed and finishes `error`. A 401
  `bad_turn_token` mid-turn means the hub ended the turn: the process is killed and nothing more is sent.
- Token: the hub issues one per turn. It reaches only the console process, as `OPS_CONSOLE_TOKEN` in its env: not
  argv, stdin, the state file, Builders or other agents. Its text is replaced in the entries sent to the hub.
  `opsctl console ...` (`opsctl/console_cli.py`) sends it as `X-Console-Token`: the ops-hub CLI cannot add a header,
  so `opsctl/console_hub.py` lets `ops-hub call --print` sign the request and sends it itself (no redirects, no
  proxy). Honest limit (contract): another process of the same OS user could read a live token or the device key.
- Restart: a listener restart (KillMode=process) leaves a running console. `$STATE/console.json` (pid and session
  id, no token) lets the new runner kill it (KILL after 10 s) before it claims once at once: the hub ends the old
  turn with a system note and hands back the session to resume, so the conversation continues. The messages of the
  cut turn are not handed out again.
- Event-only turns wait while usage is near the limit; owner turns still run.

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
board as a devops-flagged draft job, each skipped repo with its fix (for the owner: Devops never discards, stashes or
switches local changes). After a merge, once nothing builds, the listener starts one pass scoped to the merged job's
repos (`trigger: "merge"`) and the result goes to the job as progress. On the owner's personal device, the opt-in
setting `hub_deploy` also deploys the ops-hub worker when its checkout moved (D1 backup first, then migrations,
deploy and `/health`). The pass and the hub's command routes: [update.md](update.md).
