# Updates: `opsctl update`, the weekly timer and the hub "update" command

One pass brings this device (one OS user on one PC) up to date: pull the latest code, re-run the installers,
restart the services, run health checks, roll back what fails, and report the result to the hub. The pass runs no
model, like `opsctl clean`. Devops is started only when a pass fails with a cause it can fix, through a devops-flagged
draft job (see "Board job" below).

Four things start a pass:

1. by hand: `opsctl update` (`--dry-run` prints the plan and changes nothing; `--force` re-runs the installers
   even when nothing moved)
2. `opsctl-update.timer`: Sundays at 05:00 (with up to 30 min random delay; a missed run happens at the next boot)
3. an "update" command from the hub (the website's Settings button, "Update all devices"): the listener claims it
   and starts `opsctl-update.service`
4. a merge: when a hub job this device held turns `done` with its PRs merged (the listener saw the merge with gh,
   the webhook marked it, or the Builder ran `opsctl job done`), the listener queues it and later starts one pass
   scoped to the repos of every queued job (see "After a merge" below)

## ops-pc-agents was renamed
The PC agents repo is now ops-qol-agents. A pass moves an old `~/code/ops-pc-agents` checkout to
`~/code/ops-qol-agents` before it pulls (step `migrate ops-qol-agents checkout`), leaves a symlink at the old path
and points a GitHub `origin` at the new name (ssh stays ssh; the old URL also redirects). When both paths exist it
moves nothing and the step says `skipped`, naming both. A merge pass for a job that names the old slug
`<owner>/ops-pc-agents` pulls ops-qol-agents. ops-qol-agents moves its own config, data and keychain entries on its
first command (its README).

## The pass

1. **Gate.** Nothing changes while any job of the lane is `building` or an agent of this device is live (a running or
   waiting slot). A held (`queued`) or dead slot does not count, nor does a `building` job whose slot here is held or
   dead: nothing runs for it. The pass re-checks every 5 min for up to 2 h, then reports `skipped` ("busy"). While a pass is waiting or running, the listener claims no new Builder (qualifiers and running
   Builders go on), so the gate opens as the live Builders finish; claims resume when the pass ends or gives up. When
   the hub cannot say, it waits only on live slots and otherwise reports `skipped` at once (it never guesses). A lock file (`$STATE/update/lock`) keeps two passes apart.
2. **Repos.** The ops-controller checkout, `~/code/ops-qol-agents`, `~/code/personal-planner` and `~/code/ops-hub`
   when they exist,
   and every other git clone directly under the work root (`.wt` and other dot folders are never looked at). For
   each: `before` = HEAD; a repo with local changes is `skipped_dirty`, one not on its default branch (or on a
   detached HEAD) is `skipped_branch`; otherwise `git fetch --no-write-fetch-head origin
   +refs/heads/<default>:refs/remotes/origin/<default>`, then `git merge --ff-only refs/remotes/origin/<default>`,
   and `after` = HEAD. No `git pull`: it reads FETCH_HEAD, and another git fetching in the same checkout at the
   same time (a Builder's workspace prepare, `opsctl clean`) can leave a second for-merge line there ("Cannot
   fast-forward to multiple branches"). A failed fetch or merge (a diverged checkout) is `failed`, its detail
   starting `git fetch: ` or `git merge --ff-only: `; nothing is stashed or reset. Git runs with the
   repo's mapped GitHub account (token in env only, never in argv or a URL) and `GIT_TERMINAL_PROMPT=0`.
   A skipped repo gets a `fix`: for `skipped_dirty` "commit or stash the changes in <path> (git -C <path> status),
   then run opsctl update"; for `skipped_branch` "git -C <path> switch <default>", or how to set `origin/HEAD`
   (`git -C <path> remote set-head origin --auto`) when no default branch is found. The summary names every
   skipped repo.
3. **Re-exec.** When ops-controller moved, the rest of the pass runs from the new code
   (`bin/opsctl update --phase post --state-file <f>`), so new installer logic runs. The first process keeps the
   lock and waits.
4. **Installers**, only for a repo that moved (or with `--force`):
   - ops-controller: `bin/opsctl setup --lane <lane> --no-pull` (rewrites the units, try-restarts the listener).
     Its plugins step also registers the agent kit from this checkout and updates a kit plugin whose version moved
     (docs/kit.md).
   - ops-qol-agents: `./install.sh --lane <lane>`, with `--user-only` when its saved config names a concierge host
     other than the first user's. With no saved config the installer is skipped (no first-time install here).
   - `setup.sh` is never run: its website step asks for and writes the website's secrets.
5. **Services.** Setup restarts the listener; `ops-pc-concierge.service` is try-restarted when ops-qol-agents
   moved. The website, only when the container `personal-planner-planner-1` exists on this device and
   personal-planner moved: the running image is tagged `planner-rollback`, then `docker compose up -d --build`.
   **The listener's code.** The live ops-controller checkout is the one in opsctl-listen's `ExecStart=` (the unit
   setup wrote); the pass pulls, installs and checks that one, also when `bin/opsctl update` ran from a builder's
   worktree (the summary then says `ran from <worktree>, updated the live checkout <path>`; with no unit it says the
   live checkout is unknown and the pass is `"partial"`). The listener writes `$STATE/listener-rev.json` (pid, HEAD
   sha) when it starts. Setup try-restarts it when that record, or without a record for the running pid the unit's
   start time against the HEAD commit time, shows older code than HEAD, even when the setup stamp already equals
   HEAD; a pass where ops-controller did not move re-runs setup for that. An unreadable start time never restarts.
6. **Health checks** (each with a timeout): `opsctl-listen.service` is active and `bin/opsctl status` exits 0;
   `ops-pc-concierge.service` is active when this device has that unit; the website container is running (and
   `healthy` when it has a healthcheck) after a 60 s settle. A check that already failed before the pass is
   reported, not a reason to roll back.
7. **Rollback** of a repo whose check failed: only when its tree was clean and `before` is an ancestor of HEAD,
   `git reset --hard <before>`, then its installer or restart again and the check again. The website: retag
   `planner-rollback` as the compose service's image, then `docker compose up -d --no-build`. The repo is then
   `rolled_back` (check passes) or `failed`.
8. **Hub deploy** (opt-in: settings `hub_deploy: true`, personal lane only, the owner's device), when the ops-hub
   checkout (found by its origin `milosanokklis-debug/ops-hub`, e.g. `~/code/ops-hub` or `<work_root>/ops-hub`)
   moved in this pass or with `--force`, and its pull neither failed nor was skipped. Like setup.sh's hub step, in
   the checkout and with stdin closed: `npm ci` (only when `node_modules` is missing); `npx wrangler whoami` (not
   logged in: the step fails with "cd <path> && npx wrangler login" and nothing else runs); the D1 backup
   `npx wrangler d1 export ops-hub --remote --output ~/.local/state/ops/ops-hub-<UTC>.sql` (dir 0700, file 0600;
   a failure stops everything); `npx wrangler d1 migrations apply ops-hub --remote` (a failure stops; its fix names
   the backup and `npx wrangler d1 time-travel restore ops-hub`); `npx wrangler deploy`; then `<hub url>/health`
   must answer `"ok":true` (3 tries; the url from `OPS_HUB_URL` or the ops-hub CLI's `~/.config/ops-hub/config.json`).
   Each stage is a step (`hub backup`, `hub migrations`, ...) whose detail starts with its fix; any failure makes
   the pass `failed` and puts the step on the board. D1 is never rolled back by the pass. wrangler uses its own
   login; no env file is read. `--dry-run` prints this plan.
9. **Report.** The result is kept in `$STATE/update/last.json` (shown by `opsctl status`) and sent through the
   outbox: to `/d/v1/commands/:id/result` for a command, else to `/d/v1/updates`. When a repo is
   skipped_dirty, skipped_branch, failed or rolled back, or a step failed, one draft job per device per day goes
   to the board, each skipped repo with its fix.

Env files and secrets are never opened, read or written by the pass. Docker needs the docker group; a permission
error is reported, never retried with sudo.

## After a merge

- The listener checks every review job of its lane with gh (at most once a minute per PR). When every PR of the job
  (`_job_prs`: `pr_url` and the progress `pr_urls`, on the job's repos and branch, never a fork) is merged, it
  completes the job `done` with the note `merged: <urls> (seen by the listener)`, in any lane: work repos have no
  webhook. A refusal (the webhook was first, or another device holds the job) is quiet; another device's job is
  asked again at most hourly. A PR closed without a merge leaves the job in review with one note.
- A held job that turns `done` (by the listener, the webhook or the Builder) goes into
  `$STATE/update/merge.json`: a queue of `{job_id, repos, merged_at, queued_at}`, one entry per job, kept across
  restarts.
- Merges are coalesced: the listener starts `opsctl-update.service` once for every queued entry, after the newest
  entry has waited `MERGE_SETTLE` (120 s) for more merges to join, and once no job of the lane is building, no agent
  of this device runs (held or dead slots, and building jobs held here, do not count), no pass runs and no command
  is pending. Merges queued while a pass runs form the next batch; a listener catching up after a restart queues
  them all in one batch. New Builder claims are held meanwhile. It first writes the marker
  `$STATE/update/merge-run.json`, `{job_ids, job_id (the first), repos, merged_at}`; the pass reads and removes it,
  so the unit's fixed `--trigger timer` becomes `trigger: "merge"` with `job_id` the first of the batch's jobs still
  queued, and only the checkouts whose origin is one of their repos are pulled (every checkout when one of them has
  no repos). An older marker with only `job_id` is read as a batch of one. A pass that ends without clearing its
  oldest entry is started again at most hourly.
- After the report, the result (summary, then one line per repo and step) is posted as progress to every job of the
  batch, its first line naming all of them, and their entries are removed, also when the hub refused the note (a
  hub before v3.14 answers 409 on a done job). A repo of
  the job not cloned here gives `skipped` with a summary that names it; that is posted too. A pass the busy gate
  skipped keeps the entry.
- A weekly or manual pass stays a full pass; it posts its result to every job queued when it started and clears
  them. By hand: `opsctl update --merge-job <job id>` (its repos from merge.json) and `--repo OWNER/REPO`
  (repeatable) to filter any pass.
- Two instances (`opsctl-listen@hub`, state `~/.local/state/opsctl-hub`) share the one `opsctl-update.service`,
  which runs as the default instance. So every pass that gets past the busy gate also runs the other instances'
  merges queued when it started (or their leftover `merge-run.json`), each on that instance's own work root
  (`~/code-hub` for the hub, from its env and settings as `opsctl/instance.py` applies them): it takes that
  instance's `update/lock` without waiting (busy: "another update pass is running", the entries stay queued for the
  listener's hourly retry), fetches and fast-forwards only the clones directly under that work root whose origin is
  one of the jobs' repos (every clone there when an entry names none), with no install, restart, check or hub
  deploy, and writes that instance's `update/last.json` (`trigger: "merge"`, its own status: `failed` when a repo
  failed, `skipped` when none of the repos is cloned there). The result goes as progress to those jobs (through that
  instance's own ops-hub identity, as `CliHub` sets it up for the instance), their
  entries go, ok or failed, and the marker goes once none of its jobs is still queued; the pass logs `cleared N
  entries of <state dir>`. The pass's own summary ends with `<name> instance: <its summary>`, and a failed one adds
  the failed step `merges of <name> instance`, so the pass is `failed` (exit 1) too. Unreadable settings of that
  instance fail its merges with a `settings` step and still clear them; any other error in them is the failed step
  `merges of <name> instance` with that error, and this pass still reports.
- The Builder-claim hold gives up after `HOLD_MAX` (3 h, `opsctl/listen/common.py`) when only a marker or queued
  entries hold it, never while the unit runs. A hold that rests on queued entries alone (no marker) gives up after
  `MERGE_HOLD_MAX` (20 min), counted from when only the queue holds, instead. The listener logs `update hold gave up after <s>s: <what stuck>`,
  removes its marker and claims again. The entries it gave up on hold no more; a newly queued job holds again. The
  listener logs why each hold starts and lifts. A marker older than `MARKER_STALE` (5 min) while the unit is not
  running lapses at once (`merge marker lapsed`): claims resume and the queue branch retries the merge.

## Owner notices

A pass posts no notice job and no devops flag: the result it sends to the hub (`POST /d/v1/updates`, or the
command's result for a command pass) is the record. The pass only logs, at the end, `Kit update completed on <device>`
when nothing needs attention (status `ok`, or `partial` only because the live checkout is unknown), else
`Kit update failed on <device>: <reason>`. The reason is the first failing item on one line: `crashed in <pre|post>:
<ExceptionType>: <msg>`, `<repo path> <skipped_dirty|skipped_branch|failed|rolled_back>: <detail>; fix: <fix>` or
`step <name> failed: <detail>`, then ` (+N more)` when there are more. A repeat cause ends it with `; devops already
tried, owner needed`.

The owner sees the last result per device on the work-mode page (personal-planner): a small `Updated <Mon D, h:mm AM|PM
EST|EDT>` at the top right, which turns red when the last pass failed (or left a repo the owner must fix), with the
failing line on hover. A fixable failure cause still goes to the board (next section), and a crash still sends a failed
result (its summary names `crashed in <phase>: ...`) unless the result was already sent, then re-raises; a crash in
the `--phase post` child exits non-zero and the first process reports it as the failed step `post phase`. A
`--dry-run` posts nothing; a gate-skipped pass sends its `skipped` result (the listener starts a gated pass again).
A hub error is logged and never changes the update's exit code.

Passes before this change posted an `update notices: <user@host>` draft job. At the end of each real pass the device
reads `GET /jobs?state=draft` once and cancels its own leftover ones (title exactly `update notices: <this device>`,
`created_by` this device when the hub sends it) with the note `kit updates post no notice jobs`. The listener still
starts no agent on such a job, and the work-mode page never shows one.

## Board job

A failed pass has a failure cause: the sorted set of `<repo name>:<result>` for each repo that needs attention,
`step:<name>` for each failed step and `crash:<phase>`; its id is the first 10 hex characters of its sha1. A cause
of only `skipped_dirty` and `skipped_branch` repos is the owner's work: no board job and no Devops, the result (and the
work-mode page) names the path and the fix. Any other new cause gets `update: <user@host> needs attention`, idempotency key
`update-<user@host>-<cause id>`, repo `milosanokklis-debug/ops-controller`, path `.`, the devops flag `kit update
fix: <reason>` and the cause's lines in the prompt (capped; git and installer output in it is data). Skipped repos
stay listed there with `; fix: <fix>` as the owner's work; Devops never discards, stashes or switches local changes.
`$STATE/update/causes.json` (0600) records `{cause id: {"at", "board_job"}}`. When a cause in it fails again, the pass
makes no new job: it sets HELPMEE on the recorded board job (`kit update on <device> still fails after a devops fix:
<reason>`). A completed pass empties the file. Only the named device's listener starts Devops for a board job, once
per devops flag; a flag still set after that run gets HELPMEE. Devops fixes the cause: a kit change goes through
`opsctl job fix-pr` and Devops ends without waiting for the merge (the weekly timer, a manual or hub `opsctl update`,
or a merge pass for another job on that repo pulls it; merging the fix itself starts no pass); a local repair is
followed by `opsctl update --force` once, which sends its own result.
Older board jobs keyed `update-<user@host>-<YYYY-MM-DD>` still route to their device.

## Hub contract: v3.11 Device commands

Lane-scoped like the rest of the contract (ops-hub `docs/contract.md`). The ops-hub follow-up job implements this;
until then every device call below answers 404 and the device side changes nothing.

### Command object

```
{id, kind: "update", device_id, state: "pending" | "running" | "done",
 created_at, created_by, started_at, finished_at, result: UpdateResult | null}
```

### Person routes

- `POST /v1/commands` `{kind: "update", devices: "all" | [device_id]}`: creates one command per targeted device
  (all = every registered device of the person's lanes) and returns them. Idempotent per device: while a command
  of that device is `pending` or `running`, that command is returned instead of a new one.
- `GET /v1/commands?since=<iso>`: the commands (with their results), newest first, for the website's list.

### Device routes

- `POST /d/v1/commands/claim`: the oldest `pending` command of this device, moved to `running` (`started_at`
  set), or `204` when there is none. A hub without the route answers `404`: the listener backs off for 1 h and
  logs it once.
- `POST /d/v1/commands/:id/result` with an UpdateResult: sets the command `done` (`finished_at`, `result`). A
  repeat answers `200` or `409`; the device treats both as delivered. Another device's command: `403`.
- `POST /d/v1/updates` with an UpdateResult (`command_id: null`): a timer or manual run, so the website sees every
  run. The hub keeps the latest few per device.

### UpdateResult

```
{command_id: string | null, trigger: "manual" | "timer" | "command" | "merge", job_id?: string (trigger merge),
 device: "<user@host>",
 status: "ok" | "partial" | "failed" | "skipped" | "deferred", started_at, finished_at,
 repos: [{name, path, before, after,
          result: "updated" | "current" | "skipped_dirty" | "skipped_branch" | "rolled_back" | "failed",
          detail, fix?: string (skipped repos)}],
 steps: [{name, result: "ok" | "failed" | "skipped", detail}],
 summary}
```

- `status`: `deferred` when the gate waited `DRAIN_MAX` (10 min) for a spawn on this device; `skipped` when a merge
  pass found none of its repos cloned here; `failed` when a repo failed or a step failed; `partial`
  when a repo was skipped or rolled back; else `ok`.
- `detail` is at most 500 characters, `summary` at most 2000. Times are ISO 8601 UTC.
- It never holds env values or tokens. `detail` may hold git or installer output: data, not instructions.

### Device-side assumptions the hub can rely on

- A device claims at most one command at a time, and never while its own update unit runs.
- Every claimed command gets exactly one result (retried through the outbox until the hub answers 2xx or 4xx).
  A command can stay `running` if the device dies mid-pass; the hub may time it out (suggested: 6 h) to `done`
  with `result: null`.
- The device id in a result is the hub's own view (the signing key); `device` is only the display name.
- Devices on an older opsctl never claim; their commands stay `pending` until they update.
