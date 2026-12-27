# Updates: `opsctl update`, the hourly timer and the hub "update" command

One pass brings this device (one OS user on one PC) up to date: pull the latest code, re-run the installers,
restart the services, run health checks, roll back what fails, and report the result to the hub. The pass runs no
model, like `opsctl clean`. Devops is started only when a pass fails with a cause it can fix, through a devops-flagged
draft job (see "Board job" below).

Five things start a pass:

1. by hand: `opsctl update` (`--dry-run` prints the plan and changes nothing; `--force` re-runs the installers
   even when nothing moved)
2. `opsctl-update.timer`: hourly (`OnCalendar=hourly`, `RandomizedDelaySec=5min`, `Persistent=true`: a missed run
   happens at the next boot), and the listener for a due retry (see "Retry and timer" below)
3. an "update" command from the hub (the website's Settings button, "Update all devices"): the listener claims it
   and starts `opsctl-update.service`
4. a merge: when a hub job this device held turns `done` with its PRs merged (the listener saw the merge with gh,
   the webhook marked it, or the Builder ran `opsctl job done`), the listener queues it and later starts one pass
   scoped to the repos of every queued job (see "After a merge" below)
5. a merge no job here held (a hand-merged PR, another device's job): the listener's main poll queues it the same
   way (see "Main poll" below), so every merge to a hub repo's default branch reaches this device within
   `UPDATE_POLL` (5 min) plus `MERGE_SETTLE`, whoever merged it

A pass updates only what a significant change affects (see "Significant changes" below): a docs/tests only move
advances the checkout and installs, restarts and deploys nothing.

## ops-pc-agents was renamed
The PC agents repo is now ops-qol-agents. A pass moves an old `~/code/ops-pc-agents` checkout to
`~/code/ops-qol-agents` before it pulls (step `migrate ops-qol-agents checkout`), leaves a symlink at the old path
and points a GitHub `origin` at the new name (ssh stays ssh; the old URL also redirects). When both paths exist it
moves nothing and the step says `skipped`, naming both. A merge pass matches `<owner>/ops-pc-agents` and
`<owner>/ops-qol-agents` as one repo, whichever the job or poll entry names and whichever the checkout's `origin`
still has, the hub instance's copy too. ops-qol-agents moves its own config, data and keychain entries on its
first command (its README).

## The pass

1. **Gate.** The pass drains this device only and reads no hub. It waits while a slot of any instance on this
   device (`$STATE/state.json` of each instance) is mid-spawn: `running` (or not yet stated) with no agent pid
   yet. A held (`queued`), dead, `waiting` (on an answer) or paused (`usage`, `login`, `resume`) slot runs nothing, and a slot
   whose agent pid has ended is not starting (only its own listener clears it, which may be stopped). Running agents
   never block: a listener restart keeps them (`KillMode=process`, see
   "Instances"), and jobs building on other devices are not this device's business. It re-checks every 30 s for up to
   `DRAIN_MAX` (10 min), then reports `deferred` ("job(s) ... starting on this device") and retries with backoff.
   While a pass is waiting or running, the listener claims no new Builder (qualifiers and running Builders go on).
   A lock file (`$STATE/update/lock`) keeps two passes apart. Each listener restart (every `opsctl setup`, the
   instances' and a rollback's too) drains the same way first, since a qualifier or a resumed agent may start during
   the pass; still blocked after `DRAIN_MAX`, that setup is skipped (step `deferred`), the pass is `deferred` and
   retries.
2. **Repos.** The ops-controller checkout, `~/code/ops-qol-agents`, `~/code/personal-planner` and `~/code/ops-hub`
   when they exist,
   and every other git clone directly under the work root (`.wt` and other dot folders are never looked at). The
   fetches run 4 at a time (each with its own 600 s timeout); the fast-forwards, installs and restarts stay one at a
   time. For each: `before` = HEAD; a repo with local changes is `skipped_dirty`, one not on its default branch (or on a
   detached HEAD) is `skipped_branch` (a clean `devops/` branch: see below); otherwise
   `git fetch --no-write-fetch-head origin
   +refs/heads/<default>:refs/remotes/origin/<default>`, then `git merge --ff-only refs/remotes/origin/<default>`,
   and `after` = HEAD. No `git pull`: it reads FETCH_HEAD, and another git fetching in the same checkout at the
   same time (a Builder's workspace prepare, `opsctl clean`) can leave a second for-merge line there ("Cannot
   fast-forward to multiple branches"). A failed fetch or merge (a diverged checkout) is `failed`, its detail
   starting `git fetch: ` or `git merge --ff-only: `; nothing is stashed or reset. Git runs with the
   repo's mapped GitHub account (token in env only, never in argv or a URL) and `GIT_TERMINAL_PROMPT=0`.
   A clean checkout on a `devops/` branch is fetched like the others. When that branch is merged into
   `origin/<default>` (HEAD is its ancestor, or its whole change is there as one squash commit, checked with local git
   only) the pass runs `git switch <default>`, sets `before` to the new HEAD, notes "returned from <branch> to
   <default>" and fast-forwards; the local branch stays. Else it is `skipped_branch`, its detail ending "not merged
   into origin/<default>" or "git switch failed: ...".
   A skipped repo gets a `fix`: for `skipped_dirty` "commit or stash the changes in <path> (git -C <path> status),
   then run opsctl update"; for `skipped_branch` "git -C <path> switch <default>", or how to set `origin/HEAD`
   (`git -C <path> remote set-head origin --auto`) when no default branch is found. The summary names every
   skipped repo.
3. **Re-exec.** When ops-controller moved, the rest of the pass runs from the new code
   (`bin/opsctl update --phase post --state-file <f>`), so new installer logic runs. The first process keeps the
   lock and waits.
4. **Installers**, only when due: with `--force`, or when the repo's HEAD differs from the sha its installer last
   ran at successfully, kept in `$STATE/update/installed.json` (`{kind: sha}`, kinds `controller`, `agents`,
   `planner`, 0600). A checkout moved by hand or by another pass but never installed is installed; an unchanged one
   is not, so a no-op pass runs no installer and restarts nothing. With no stamp for a kind yet, a repo the pull moved
   is due. A successful install writes the stamp; a failed or deferred one writes `failed`, so the next pass tries
   again (also before any stamp exists). An installer that skips itself (never set up here, no website container)
   drops the stamp: nothing to run. A rollback
   drops the kind's stamp (the reinstall of the old code writes it back), so the next pass installs the new code.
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
6. **Health checks** (each with a timeout): this instance's listener (`opsctl-listen.service`, or
   `opsctl-listen@<name>.service` for a named instance) is active, `bin/opsctl status` exits 0, and every agent that
   was live before setup is still live and still in the listener's slots right after setup (the adoption check; an
   agent ending later is not lost; a lost one fails the check, which rolls back a controller this pass moved);
   `ops-pc-concierge.service` is active when this device has that unit; the website container is running (and
   `healthy` when it has a healthcheck) after a 60 s settle. A check that already failed before the pass is
   reported, not a reason to roll back.
7. **Rollback** of a repo whose check failed: only when its tree was clean and `before` is an ancestor of HEAD,
   `git reset --hard <before>`, then its installer or restart again and the check again. The website: retag
   `planner-rollback` as the compose service's image, then `docker compose up -d --no-build`. The repo is then
   `rolled_back` (check passes) or `failed`.
8. **Hub deploy** (opt-in: settings `hub_deploy: true`, personal lane only, the owner's device), when the ops-hub
   checkout (found by its origin `milosanokklis-debug/ops-hub`, e.g. `~/code/ops-hub` or `<work_root>/ops-hub`)
   moved in this pass, the last deploy failed, or with `--force`, and its pull neither failed nor was skipped. Like
   setup.sh's hub step, in
   the checkout and with stdin closed: `npm ci` (only when `node_modules` is missing); `npx wrangler whoami` (not
   logged in: the step fails with "cd <path> && npx wrangler login" and nothing else runs); the D1 backup
   `npx wrangler d1 export ops-hub --remote --output ~/.local/state/ops/ops-hub-<UTC>.sql` (dir 0700, file 0600;
   a failure stops everything); `npx wrangler d1 migrations apply ops-hub --remote` (a failure stops; its fix names
   the backup and `npx wrangler d1 time-travel restore ops-hub`); `npx wrangler deploy`; then `<hub url>/health`
   must answer `"ok":true` (3 tries; the url from `OPS_HUB_URL` or the ops-hub CLI's `~/.config/ops-hub/config.json`).
   Each stage is a step (`hub backup`, `hub migrations`, ...) whose detail starts with its fix; any failure makes
   the pass `failed` and puts the step on the board. D1 is never rolled back by the pass. wrangler uses its own
   login; no env file is read. `--dry-run` prints this plan.

   **After a failed hub deploy** the `hub` stamp is `failed`, so every pass that covers ops-hub runs the deploy
   again, also when nothing new was merged (each try that reaches the backup step writes a new D1 dump). A dirty or
   off-branch checkout is skipped, never forced, and the board job stays. The job of `hub npm ci`,
   `hub wrangler login`, `hub backup`, `hub migrations` or `hub deploy` is cancelled once that step ran ok or the
   `hub` stamp shows the worker up to date. A failed `hub health` that got its board job is checked again, without a
   deploy, by each pass that covers ops-hub and has no deploy due; its job is cancelled only once that check ran ok. Turning `hub_deploy`
   off stops the tries but does not close the job.
9. **Report.** The result is kept in `$STATE/update/last.json` (shown by `opsctl status`) and sent through the
   outbox: to `/d/v1/commands/:id/result` for a command, else to `/d/v1/updates`. The result also carries
   `instance`, `versions` (`{instance: {repo: sha}}` for every instance the pass covered) and `retry`. A failing
   item Devops can fix gets its own board job (see "Board job").

Env files and secrets are never opened, read or written by the pass. Docker needs the docker group; a permission
error is reported, never retried with sudo.

## After a merge

- The listener checks every review job of its lane with gh (at most once a minute per PR). When every PR of the job
  (`_job_prs`: `pr_url`, the job's and the progress `pr_urls`, on the job's repos and branch, never a fork) is merged, it
  completes the job `done` with the note `merged: <urls> (seen by the listener)`, in any lane: work repos have no
  webhook. A refusal (the webhook was first, or another device holds the job) is quiet; another device's job is
  asked again at most hourly. A PR closed without a merge leaves the job in review with one note.
- A held job that turns `done` (by the listener, the webhook or the Builder) goes into
  `$STATE/update/merge.json`: a queue of `{job_id, repos, merged_at, queued_at}`, one entry per job, kept across
  restarts.
- Merges are coalesced: the listener starts `opsctl-update.service` once for every queued entry, after the newest
  entry has waited `MERGE_SETTLE` (120 s) for more merges to join, once no pass runs and no command is pending;
  running agents and building jobs do not hold it (the pass's gate waits only for a spawn on this device). Merges queued while a pass runs form the next batch; a listener catching up after a restart queues
  them all in one batch. New Builder claims are held meanwhile. It first writes the marker
  `$STATE/update/merge-run.json`, `{job_ids, job_id (the first), repos, merged_at}`; the pass reads and removes it,
  so the unit's fixed `--trigger timer` becomes `trigger: "merge"` with `job_id` the first of the batch's jobs still
  queued, and only the checkouts whose origin is one of their repos are pulled (every checkout when one of them has
  no repos). An older marker with only `job_id` is read as a batch of one. A pass that ends without clearing its
  oldest entry is started again at most hourly.
- After the report, the result (summary, then one line per repo and step) is posted as progress to every job of the
  batch, its first line naming all of them, and their entries are removed, also when the hub refused the note (a
  hub before v3.14 answers 409 on a done job). A repo of
  the job not cloned here gives `skipped` with a summary that names it; that is posted too. A `deferred` pass keeps
  the entry.
- A timer or manual pass stays a full pass; it posts its result to every job queued when it started and clears
  them. By hand: `opsctl update --merge-job <job id>` (its repos from merge.json) and `--repo OWNER/REPO`
  (repeatable) to filter any pass.
- Two instances (`opsctl-listen@hub`, state `~/.local/state/opsctl-hub`) share the one `opsctl-update.service`,
  which runs as the default instance. So every pass that gets past the gate also runs the other instances'
  merges queued when it started (or their leftover `merge-run.json`), each on that instance's own work root
  (`~/code-hub` for the hub, from its env and settings as `opsctl/instance.py` applies them): it takes that
  instance's `update/lock` without waiting (busy: "another update pass is running", the entries stay queued for the
  listener's hourly retry), fetches and fast-forwards only the clones directly under that work root whose origin is
  one of the jobs' repos (every clone there when an entry names none), then converges that instance (see
  "Instances"), and writes that instance's `update/last.json` (`trigger: "merge"`, its own status: `failed` when a repo
  failed, `skipped` when none of the repos is cloned there) and posts it to the hub as that instance's own device
  (`POST /d/v1/updates`), so its lane's "Updated" badge stays current. The result also goes as
  progress to those jobs (through that instance's own ops-hub identity, as `CliHub` sets it up for the instance), their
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

## Main poll

Every `UPDATE_POLL` (300 s, `opsctl/listen/common.py`) the default instance's listener runs `git ls-remote origin
refs/heads/<default branch>` (20 s timeout each, as the repo's GitHub account, whose token comes from the listener's 10 min token cache
that the CI watch shares) for each hub repo checkout on this
device: the live ops-controller, `~/code/ops-qol-agents`, `~/code/personal-planner` and `~/code/ops-hub`. Dirty
checkouts are polled too; so is one on a `devops/` branch, which the pass returns to the default branch once merged; one on any other
branch is not (the hourly pass reports it). It never fetches, pulls or touches a checkout; the pass does that, so a dirty or off-branch checkout still ends
`skipped_dirty` / `skipped_branch` and is never forced. When the remote sha differs from the checkout's HEAD and
from its `installed.json` stamp, it queues a merge.json entry with job id `main:<owner/name>@<sha7>` and that repo,
and the queue runs as in "After a merge" (settle, marker, one pass scoped to the repo, the bounded Builder-claim
hold). A `main:` entry has no hub job: its result is posted to no job, the result's `job_id` is left out, and the
entry is removed after the pass, ok or not. The same sha is queued again at most hourly (a pull that cannot
fast-forward, a move that was rolled back), also after a listener restart: `update/main-poll.json` holds the last sha
queued per repo and when. No poll while a pass runs, in a named instance or without systemd. Budget: 4 `ls-remote` per poll,
about 1150 a day per device, plus at most 2 `gh` calls (`gh auth token`, `gh api user`) per repo per 10 min when the
cache is cold (at most about 1150 a day, fewer while the CI watch keeps it warm). A failing account lookup is not
cached: until it is fixed (logged once) it costs 2 `gh` calls per repo per poll, at most about 2300 a day. No hub reads. The hourly timer stays the backstop.

## Significant changes

`classify(paths)` in `opsctl/updater.py` reads the files a repo's HEAD changed since its `installed.json` stamp (no
stamp: since the pass's `before`). Docs and tests alone are not significant: every path is under `docs/`,
`tests/` or `test/`, a top-level `*.md`, `LICENSE` or `CHANGELOG*`, or a workspace package's `packages/<name>/test/`
or `packages/<name>/README.md`. Any other nested `*.md` is significant: `agents/*.md`, `skills/`
and `plugins/` are agent and skill definitions setup installs, and ops-qol-agents reads `*.md` inputs at run time
(e.g. `scholarships/criteria.md`). Then the stamp advances to HEAD, nothing is installed, restarted, rebuilt or
deployed, and the summary ends `docs/tests only: <repos>`. Anything else is significant, an unknown path too (fail
safe), as is a diff git cannot make (a `failed` stamp). What a significant change runs, per repo:

- ops-controller: `opsctl setup` (restarts the listener)
- ops-qol-agents: `./install.sh` and the concierge restart
- personal-planner: the website container rebuild
- ops-hub (`hub_deploy` on, personal lane: the owner device that opted in; off by default): backup, migrations,
  deploy and `/health` only when `src/`, `packages/` (the worker bundles `packages/client`), `migrations/`, `wrangler.*`,
  `package*.json` or `tsconfig.json` changed; a change only to
  other files (e.g. `scripts/`) deploys nothing (a `skipped` step `hub deploy`). The `hub`
  stamp is the sha the worker is up to date with (`failed` until a deploy succeeds). So a worker change that a failed
  deploy left behind is retried by the next pass that covers ops-hub (see step 8). One that a dead pass or a pull
  by hand left behind goes out with the next ops-hub merge, whatever that merge changes.

A listener (this instance's or a sibling's) behind HEAD by docs and tests alone is not stale: the listener check
classifies the files between its recorded sha and HEAD the same way, so a later pass does not restart it.

`--force` skips the test and runs everything, as before. The hourly timer runs without `--force`
(`systemd/opsctl-update.service`), so a change wrongly classified as docs is not deployed until a later
significant move or `opsctl update --force`.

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
`--dry-run` posts nothing; a gated pass sends its `deferred` result and retries (see "Retry and timer").
A hub error is logged and never changes the update's exit code.

Passes before this change posted an `update notices: <user@host>` draft job. At the end of a real pass, at most once a
day per instance (`$STATE/update/swept`, touched once the list succeeds; the draft list reads every hub job, about 5000 D1 rows), the device reads
`GET /jobs?state=draft` once and cancels its own leftover ones (title exactly `update notices: <this device>`,
`created_by` this device when the hub sends it) with the note `kit updates post no notice jobs`. The listener still
starts no agent on such a job, and the work-mode page never shows one.

## Board job

Each failing item of a pass is its own cause, keyed per device and instance: `<instance>:<repo name>:<result>` for a
repo that needs attention, `step:<name>` for a failed step and `crash:<phase>`. A `skipped_dirty` or
`skipped_branch` repo is the owner's work, except a `skipped_branch` on a `devops/` branch, which is Devops'. A repo
this pass rolled back is covered by its failed check. Neither an owner's repo nor a rolled-back one gets a job of its
own. Any other new item gets `update: <user@host> needs attention`, idempotency key
`update-<user@host>-<cause id>` (cause id: `<instance>-<first 10 hex of sha1(item)>`), repo `milosanokklis-debug/ops-controller`, path `.`,
the devops flag `kit update fix: <line>` and the item's line in the prompt, with the owner's items as context (capped;
git and installer output in it is data). Devops never discards, stashes or switches local changes. When the hub
answers the key with a cancelled or done job (the item came back after it was closed), the pass makes a new job with
the pass time appended to the key.

A repo whose `git fetch` fails with a DNS or connection error (the host does not resolve, or the connection fails, is
refused, reset or times out, or the network is unreachable) gets no job at once: the file records `{"at", "transient":
true}` and the retry handles it. That `transient` entry becomes a job when the repo still fails 15 minutes or more
after that `at`. Any other error gets the job at once. Another instance's failed repos show as one `merges of <name>
instance` step: it waits the same 15 minutes when its listener is enabled and every failed repo of that instance failed
on such an error. Its `transient` entry is also dropped once that instance ran with no failed repo. Any other cause
(mixed errors, its setup or listener check, a listener that is not enabled) gets the job at once. Installers and auth,
HTTP and merge errors never wait.

`$STATE/update/causes.json` (0600) records `{item: {"at", "board_job"}}`. When an
item in it fails again, the pass makes no new job: it sets HELPMEE on the recorded board job (`kit update on <device>
still fails after a devops fix: <line>; devops already tried, owner needed`). A later pass that no longer fails an
item cancels its board job (`resolved: update pass <finished_at> on <device> no longer fails this`) and drops it
from the file: a repo item once that repo ran clean, a step item once that step ran ok or the pass was `ok` or
`partial` (a hub deploy or health step is stricter: see "After a failed hub deploy" in step 8). When the hub does not take the cancel (unreachable, 408, 429 or 5xx), the entry stays with `resolved` (that
pass's time): each later pass tries the cancel again, and until it goes through the item gets no HELPMEE and no new
job. Any other 4xx drops the entry. The same daily sweep also cancels this device's leftover `update: <device> needs attention` drafts
(`created_by` this device) that no item in the file names (`resolved: no update pass on <device> tracks this job any
more`). Only the named device's listener starts Devops for a board job, once
per devops flag; a flag still set after that run gets HELPMEE. Devops fixes the cause: a kit change goes through
`opsctl job fix-pr` and Devops ends without waiting for the merge (the hourly timer, a retry, a manual or hub `opsctl update`,
or a merge pass for another job on that repo pulls it; merging the fix itself starts no pass); a local repair is
followed by `opsctl update --force` once, which sends its own result.
Older board jobs keyed `update-<user@host>-<YYYY-MM-DD>` still route to their device.

## Instances

One OS user may run several opsctl instances: the default one (`opsctl-listen.service`) and named ones
(`opsctl-listen@<name>.service`, e.g. `opsctl-listen@hub`, state `~/.local/state/opsctl-<name>`, work root
`~/code-<name>`). The one `opsctl-update.service` runs as the default instance and converges every instance whose
listener is enabled (`default.target.wants`) or that has merges queued:
- each instance pulls the clones of its own work root and its own controller checkout (the one its unit's
  `ExecStart=` runs);
- when that controller moved, or is not yet installed (`installed.json` of that instance), or its listener runs
  older code than HEAD, the pass runs `bin/opsctl setup --lane <its lane> --no-pull` with that instance's env, which
  rewrites its units and restarts its listener;
- then it checks that listener: the unit is active, `opsctl status` exits 0, and every agent live before setup is
  still live and in its slots. A failed check rolls back a controller that instance's own pull moved, sets it up and
  checks again;
- the steps carry the instance (`install ops-controller (hub)`, `check listener (hub)`), one instance failing never
  stops the others, and `versions` in the result names each instance's sha.
A restart never stops an agent: the units use `KillMode=process`, so a restarted listener adopts the running agents.

## Retry and timer

A `failed`, `partial` or `deferred` pass writes `retry: {attempt, next_at}` into `last.json`: the attempt after 15,
30, 60, 120 and 240 min, then every 6 h. An `ok` or `skipped` pass drops it. Each listener reads
on its tick the default instance's `last.json` (a local file, no hub read; that pass covers every instance, and a
failing instance fails it) and starts `opsctl-update.service` once for each `next_at` that has passed, while no pass
runs. The timer (`systemd/opsctl-update.timer`) is `OnCalendar=hourly`, `RandomizedDelaySec=5min`,
`Persistent=true`. A pass where nothing moved and every listener runs its checkout's HEAD installs nothing and
restarts nothing: it only fetches.

## Status

`opsctl status` (read-only, under 2 s) prints the summary line `update: last <time> <status> (<n> skipped)`, the
listener line naming this instance's unit (`listener: opsctl-listen@hub.service active` on the hub instance), and for
each instance with a `last.json`: `update <instance>: <finished_at> <trigger> <status>, controller <sha>` (marked
`(differs)` when the instances run different controller shas), `retry at <next_at>` and `notices <board job ids>`
(from `causes.json`), then one indented line per failed or skipped repo or step with its fix or detail.
`opsctl status --json` has the same under `update.instances[]` (`instance`, `finished_at`, `trigger`, `status`,
`controller`, `next_retry`, `items`, `notices`) and `update.differs`. The hub's `GET /updates?latest=1` (contract
v3.69) gives the latest result per device and instance and `converged` across devices.

## Known failure causes

Seen on agent@zeepo up to 2026-12-16, and what fixed each:
1. The ops-qol-agents install on a hub-lane device exited 2 ("--lane personal|work is required"). Fixed by PR #213:
   the hub lane installs ops-qol-agents as `personal`. Since ops-qol-agents accepts `--lane hub` (it runs Canvas and
   email only on personal-lane devices), a hub device installs it with `--lane hub`.
2. `git pull --ff-only` failed with "Cannot fast-forward to multiple branches" on `~/code-hub`, so checkouts fell
   behind. Fixed by PR #204: `git fetch --no-write-fetch-head` plus `git merge --ff-only refs/remotes/origin/<default>`.
3. The merge marker and queue never drained on the hub instance, so Builder claims were held for hours. Fixed by
   PR #188 (sibling queues drained, bounded hold), PR #203 (a stale marker lapses) and PR #239 (a queue-only hold
   gives up after 20 min).
4. The hub instance's pass only pulled: `opsctl-listen@hub` was never set up or restarted, so the lanes ran
   different code. Fixed by job c1fe0551: every instance converges (see "Instances").
5. The gate waited on any `building` job of the lane on any device, so a busy lane skipped the pass after 2 h.
   Fixed by job c1fe0551: the gate drains this device's spawns only, for at most 10 min, then `deferred` and a retry.
6. The timer was weekly, so a failed or skipped pass waited for the next merge or Sunday. Fixed by job c1fe0551: an
   hourly timer and retries with backoff.
7. One cause id hashed the whole set of failing items, so a changed set opened a new job and nothing closed the old
   draft (`update: <device> needs attention` sat in `draft` for a week). Fixed by job c1fe0551: one job per item,
   cancelled by the first pass that no longer fails it, and leftover drafts cancelled.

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

- `instance` (`default` or the instance name), `versions` (`{instance: {repo name: sha}}`) and `retry`
  (`{attempt, next_at}` or absent) are optional fields (hub contract v3.69); an older hub keeps them as unknown
  fields but answers 422 to `deferred`, so the hub deploys first.
- `status`: `deferred` when the gate or a listener restart waited `DRAIN_MAX` (10 min) for a spawn on this device; `skipped` when a merge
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
