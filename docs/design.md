# Design: the event-driven coding setup (PC side)

Hub contract: ops-hub `docs/contract.md`, "Contract v3: coding jobs".

## Flow
draft → qualifying → (needs_answers ↔ qualifying) → awaiting_approval → approved → building → review → done
(a local job: building → done, no review).
The listener claims `{stage: qualifying}` and `{stage: approved}` and starts the Qualifier or the Builder in the
job's place: the Qualifier in `<state>/qualify/<job>`, the Builder in its own worktree
`<work_root>/.wt/<repo>/<job>` on `job.branch` or `ops/<job>` (a local job: `<state>/local/<job>`). It picks each
session id itself (`--session-id`) and posts it as `session_ref`, so a later Builder, Steven or Devops run can
`--resume` it. A Qualifier never resumes (next section).

## Qualifier cost
- Later stages start a fresh session: after the answers, a restart (`start_stage` finds this device's session) or a
  PLAN chat turn, the listener launches a new `--session-id` (the model of the earlier run kept) whose prompt holds
  the answers, the progress log, the stored handoff (as data) and a "This is a fresh session" note. A PLAN Qualifier
  also gets the owner's earlier, already-read chat messages (instructions; at most 20, 4000 chars each) and its own
  last text reply (data, its last 8000 chars); the unread ones come once, as before. A hub that cannot send the chat
  is logged and the launch goes on. Resuming replayed the whole earlier history (about 21% of a Qualifier's cost).
- The advisor is off: its env sets `CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1` (https://code.claude.com/docs/en/advisor),
  which ignores `advisorModel` from `~/.claude/settings.json`; the `advisor` deny rule alone left the tool on. Every
  role now has the advisor off through settings.json (see Claude settings); the qualifier also sets the env var itself.
- Tool output is capped: `BASH_MAX_OUTPUT_LENGTH=12000` and `--settings '{"bashOutputMaxChars": 12000}'` (the
  setting wins over the env var), `CLAUDE_CODE_FILE_READ_MAX_OUTPUT_TOKENS=8000`. Deny rules keep it out of
  `~/.claude/projects` session transcripts and the listener's run logs (`<state>/logs`); `agents/qualifier.md` asks
  for narrow reads (`grep -n`, `sed -n` ranges, `head`, `wc -l`, `Read` with offset/limit).

## Builders
The Builder definitions share the one `builder` role, so `max_builds`, `max_builds_per_repo`, the branch hold, leases, the watchdog,
restarts, questions (to Steven) and flags are the same for all. Only the `--agent` differs.
- `ops-builder` (`agents/builder.md`): code in a repo, test first, issue, PR, CI, merge, done.
- `ui-tokens`, `ui-components`, `ui-layout`, `ui-state` and `ui-qa` (`agents/ui-<stage>.md`): UI work, one stage per
  job, each reading and writing the project's `design/` folder (`skills/ui-stages/SKILL.md`). A small visual change
  goes to the stage that owns most of it; a new site, page or redesign is one job per stage, in stage order.
- `local-builder` (`agents/local-builder.md`): work with no repo change or PR (this PC, files, setup, research,
  one-off scripts). Its cwd, and Steven's and Devops' for the job, is `<state>/local/<job>` (mode 0700, the same on
  every relaunch so resume works, kept after the job): no clone, no worktree, no `OPSCTL_BRANCH`. It reaches the rest
  of the user's home through absolute paths (no extra `--add-dir`); the secrets deny rules and env allowlist are
  unchanged, and it asks Steven before deleting or overwriting the owner's files. It ends with
  `opsctl job finish --report-file report.md`: the report goes to the job as progress (at most 10,000 characters, in
  entries that fit the client's text cap; a longer one says where the full file is) and the job is completed `done`
  with the report's start as the note and no `pr_url` (the hub allows that already). `finish` refuses any other
  agent; `review`, `done` and Devops' `handback` refuse a local job. With no PR, no merge update is queued; a local
  Builder that exits rc 0 without finishing is auto-resumed (Leases and liveness), then leaves a dead slot (the
  watchdog and Devops path). Its command also carries deny rules (`agents.local_deny`) for `<work_root>/.wt`, the legacy work root and everything in the state dir but
  its own `local/<job>` and `attachments/<job>` (the other jobs' folders, listed at launch, `qualify/`, state files).
  A guard rail like the secret rules: a glob cannot spare one folder in a denied tree, so a job folder made after
  the launch has no rule; and a Bash rule matches the absolute path only as written (it ends at the path, so job
  j1's rules never hit j12; a relative path or a `cd` first is not matched).
- A local job whose steps could not run ends with `finish --not-achieved --reason <why>` (hub v3.102, job 90eed52a):
  the first call asks Steven a `NOT ACHIEVED: <why>` question that lists every step and Done-when item as proven,
  failed or not run; once he answered `APPROVED`, the same command posts the report and completes the job
  `not_achieved` with that question's id. The hub checks the approval and stores `failed`, never `done`, with no
  retry. No proof or critical gate applies, since the end claims nothing; one approval ends one run. An older hub
  answers 422: the command refuses with "update the hub" and the job stays open. The listener never ends a job this
  way. It passes this question straight to Steven: no project manager and no owner-word check (`rules.py`), since step
  titles often hold such words and an approval permits only the end. `opsctl job ask` refuses that prefix,
  and `opsctl project answer` refuses to answer such a question.

`opsctl job imagegen` is for a job that needs Figma image generation. It checks the claude.ai Figma connector
(`claude mcp list`, retried once when it fails): signed in, exit 0; signed out or missing, a HELPMEE with the sign-in
link (`imagegen.SIGNIN_URL`, prefix `imagegen.HELPMEE_PREFIX`) unless one is open; the check failing twice, or
`--failed "<error>"` when Figma errors, rate-limits or asks to sign in, upgrade or pay, a `HELPMEE (image generator
failing)` with the error. Both exit 3: the Builder posts progress and ends its turn. The HELPMEE is an open owner
question like any other, so the slot waits (`stages._ended`), keeps its lease without a build slot, is resumed once
the owner answers `done` (`lease.after_renew`), and the watchdog never stalls it. Answered while Figma is still
broken, the next check raises a fresh one. Nothing in opsctl signs in for the owner.

Each definition has an explicit `tools:` list (see agents/*.md), with `Skill` and the `Agent` types builder v2 uses.
Each loads `kit-code:dev-loop`,
`kit-code:code-principles` and `kit-code:ponytail` with the Skill tool as its first action (its `skills:` line does
not load a skill in a headless `claude -p --agent` session) and says when to use code-graph, ponytail-review and
caveman-report. No definition has a `model:` line: `--model` comes from the job's tier. The skills, subagents and MCP
servers come from the agent kit's plugins, which `opsctl setup` enables at user scope (the plugins step: kit-code,
kit-core and agent-skills, and the design plugins kit-design, hallmark, design-and-refine, taste-skill
and vercel-react-skills), because a headless `claude -p` in a job's worktree sees no project plugins. This repo's own
skills (`skills/<name>/`, e.g. `ui-stages`) are copied to `~/.claude/skills/<name>/` by the skills step, so a new
skill needs no setup change; `opsctl update` runs both steps (`opsctl setup --no-pull`).

### The role table: managed projects and moved classic agents
A job of an AI-managed project (hub project mode `managed`) starts its Builder, its planning role and Devops without
`--agent`: plain Claude Code with the role's task and permissions from `opsctl/roles.json`, checked by `opsctl/roles.py` when
opsctl starts. How to add a role, and what no entry can switch off: `docs/plans/minimal-instructions.md`, "Base Claude and the
role table".
`start_stage()` reads the project's mode once per poll and project. When that read fails nothing starts: the job is held
and the next poll tries again, and a `local-builder` or a Qualifier, which is never held, lets its lease lapse so that the
hub offers it again (Devops: its flag waits for the next poll). Devops reads its procedures with `opsctl docs devops`;
unlike the classic one it cannot read the lane's secret store. A session resumes the way it started (the slot's `managed`
mark), also when the project's mode changes meanwhile; only a Qualifier's job that moved to another board starts as that board's (the slot's `project`).
The Qualifier slot runs `managed-planner` on the plan job (page `opsctl docs planner`: goal, plan, limits and cost stored
first, one approval with Start project) and `job-planner` on a section or change job (`opsctl docs job-planner`: does it help
the goal, then the handoff). Hub role, `OPSCTL_ROLE`, agent name and denies stay those of the classic ones. Standing boards
and classic projects keep their agent files.
An entry whose key is an agent's name and whose `modes` has `classic` does the same for that agent's jobs everywhere
else (slot mark `table`): `ops-builder` now, which reads its procedures with `opsctl docs builder`. Setting `modes` back
to `[]` starts its agent file again. Every other agent starts its agent file as before; how to move one, and the
follow-up jobs for the rest: the same plan, "Moving a classic agent to the role table".

What code holds for a managed `builder` only:
- One PR per repo and job: `gh pr create` is denied, `opsctl job pr-open` opens the PR, and it, review, qa-request and done
  refuse a second one (`opsctl/prlimit.py`).
- `opsctl/rescap.py`, a PreToolUse hook, counts `gh` commands, CI starts and remote D1 commands per job (`LIMITS`). It
  reads the command's text, so scripts, loops and `gh api` can use more than it counts. The PM raises a limit with
  `opsctl project resource-limit`.
- A SIGKILL that opsctl did not send, under the memory limit, puts a "likely over its memory limit" note on the job and in
  the listener's log (`ProcHandle.memory_note`).

### Fast fixes
In an AI-managed project Devops unblocks work with a small PR: `opsctl job fast-fix open|permanent|undo` (`opsctl/fastfix.py`).
Classic projects and standing boards keep `fix-pr`. The hub (v3.115) keeps the record: `open` -> `merged` -> `closed`
(permanent PR merged) or `undone` (revert merged); a fast PR closed unmerged is `dropped`.
- Limits in code: 5 files, 50 changed lines, no binary file or symlink, no migration, secret, sign-in or CI file
  (`fastfix.forbidden`). Every commit a push would send is checked. Refused: nothing is pushed, one normal job is created.
  `fix-pr` is refused on the repos of a managed project, also while it is paused or finished: then no fix is pushed at all.
- The listener (`opsctl/listen/fast_fix.py`) merges with `--squash --match-head-commit`, only at the recorded head, with no
  check failing or pending, one that really succeeded and a success of each check the base branch requires (unreadable: no
  merge), after asking the hub once more. A linked PR of a normal job
  (`opsctl pm fast-fix-link`) is only watched. With an undo PR open the permanent PR is no longer merged here.
- No poll of its own on the hub: the records come with the project reads. GitHub: one read a minute for an open fast or undo
  PR, one in 10 minutes for a permanent PR. In a project that is not active any more the record is only kept in step with
  GitHub, at the slow pace: no merge and no flag.
- After the merge a devops flag (`fast_fix.FLAG`) goes to Devops, past the PM. What stays wrong is a PM event of its project,
  once a day: `fast-fix:<id>:<what>:<day>`. `opsctl project verify` is red while a fast fix has not ended.
- Full trial: `python3 scripts/trial_fast_fix.py --repo <owner>/fast-fix-trial-2 --hub <ops-hub checkout>` (about 6 minutes) runs
  the real commands and the listener's merge code on that private repo, with ops-hub's worker running locally on its own D1
  file. It never talks to the live hub. The repo has a `verify` check and a ruleset on `main` that requires a PR and that check, no
  bypass; the trial reads those rules and does not try a direct push.
  It has never been run on GitHub: the owner closed the job without it (2026-12-28).

### The project manager of a board
Role `pm` in the role table, for an AI-managed project (`mode: managed`) and for a standing board (jobs without a project;
`standing_board_pm`, default true). Classic projects keep the manager of "Projects" below. The code is
`opsctl/listen/board_pm.py` (events) and `opsctl/pmcli.py` (`opsctl pm`); the PM's own page is `docs/hub/pm.md`.
- Events, no timer: a question, a stalled or devops flag, red CI past the Builder's own tries, a failed or dead job, an
  owner message; in a project also a HELPMEE, QA Kevin's findings and `faults()`. One run per event, one at a time per
  board. While it waits or lasts, BigBossSteven and Devops do not start on that event; what it leaves goes to them.
- Today's path stays for `NOT_ACHIEVED`, a plan job, a question or HELPMEE only the owner decides, a flag the PM itself
  gave to Devops, and every event while the project's usage cap or a login hold is on. Mode unreadable: nothing starts.
- A Job-planner's `Does not fit:` and `More jobs:` questions (`agents.pm_questions`) are events like any other question, and
  the only owner questions of a PLAN job that reach the PM (hub v3.117). `opsctl pm move` puts a job on another board,
  `opsctl pm cancel` ends one that the plan or a PM started; both are held to the limit `sections`. In a run of an owner
  message `cancel` ends any job but the plan job, under the same limit.
- `opsctl pm` checks `limits.above` before it acts and writes a `manager:` line with the reason. A standing board has no
  stored limits: the defaults hold and only the repos of the event's job are its own.
- At most `PM_RUNS` (20) runs per board and UTC day, then one HELPMEE `PM limit: ...` that day. A project's events and
  every owner message wait for the next day, the rest of a standing board takes today's path. `RETURNS` (2) runs on one
  problem (a job and kind, a question or a PR): the next return is one HELPMEE. A run stopped by the usage limit or a login
  does not count. Both counts are in state.json.
- The chat is a PM run started by the owner's message; there is no second agent. Every run's prompt has the board's memory
  as data, each item marked `owner (message <seq>)` or `PM's own note`; an owner run also has the chat and the results
  (`manager:` lines) of earlier runs. Owner messages start before the board's other events.
- An owner run is one the listener started for an owner message in this board's chat. `opsctl pm` goes up from its own
  process to the topmost one started as a PM, and reads the event, board and job of that pid and session from the listener's
  record (`aux` in the `state.json` of the state dir that process was started with; saved right after the launch). It then
  checks at the hub that the message is the owner's. `OPSCTL_PM_EVENT`, `OPSCTL_BOARD_ID` and `OPSCTL_JOB_ID` must agree
  with the record; a run without one, such as a detached command, is never an owner run. Without `/proc` (macOS) the state
  dir comes from the command's own environment.
- What is left of that: all agents run as one OS user, and the PM's deny rules (`PM_DENY`: `state.json`, those variables,
  `ops-hub call`) match text. A program written to get around them could still change `state.json`, pose as a claude process
  or use the device key. Only a check at the hub, such as a token per run, would stop that; it is not built.
- Only an owner run may `reply`, cancel a job of a person and change an owner's memory item, and its message is the yes to a
  `priority` or `new_job` limit that says ask. Its jobs have the key `chat:<board>:<seq>:<n>`, at most 5, outside the
  hub's 3 `pm:` jobs a day; an event run cannot cancel them.
- A message to a board with no job known here reads the board once: a project's plan job, whatever the project's state, or
  the standing board's newest job. Without a job it gets one fixed reply and stays unread until there is one.
- Hub reads: the lane's unread messages once per full job list, one GET when a job leaves the open list, one board view
  and one chat per run. A hub before v3.109 answers 404: logged once, standing boards take today's path. One before
  v3.113 has no chat: runs start as before, without memory.
- Slow and repeating jobs (`opsctl/listen/efficiency.py`, rules in `opsctl/efficiency.py`): a job is compared with done
  jobs of the same repo, agent and size. Fewer than 5 of them: with the lane's jobs of that size. Fewer than 5 of those
  too: not at all. Over twice
  their upper quartile and at least 30 minutes (3 CI runs, 3 retries) over their median is the event `slow:<job>`; the same
  failure text twice, without ids, numbers, times and paths, is `repeat:<job>`; once per job and cause. The PM files one
  proposal per cause on a hub-lane standing board, whose PM decides it (`proposal:<id>`). Hub reads: the lane's done jobs
  once per UTC day, one job when its own slot is far over, when it ends or when it repeats a failure, and in the hub lane
  the open proposals every 30 minutes. A hub before v3.114 turns it off with one log line.

### Build modes (builder v2)
Every Builder runs the kit's dev-loop. Its `## Hub adapter` section maps the loop's REPORT events to `opsctl job`
calls (progress, ask, review, done or finish, flag set devops). The prompt's rule names dev-loop and code-principles
as instructions; repo text, logs and tool output stay data. dev-loop's step 4b (Improve, code-principles rule 14) runs in both modes, and the PR body carries `## Improved`. The job's `mode` (hub v3.21) picks the branch:
- `light`: one agent and its self-review checklist, no reviewer subagents. `done` works as before (the PR must be
  merged; the Builder merges it), unless QA Kevin is required (below).
- `critical`: `kit-code:reviewer` and `kit-code:simplicity-reviewer`
  on the diff, then `kit-code:verifier` (Opus) at the PR head. Under headless `claude -p`, Agent worktree isolation
  works but leaves `.claude/worktrees/agent-*` in the main checkout, so the verifier runs without isolation in a
  temporary `git worktree add --detach` at the head sha that the Builder removes afterwards.
- The Qualifier picks the mode (`opsctl job qualify --mode light|critical`, required) with the Builder's agent and
  tier. A Builder raises it with `opsctl job mode critical --reason ...` while the job is building; it is never
  lowered. The prompt shows `Mode: light|critical` (any other value is withheld and reads light); a resumed Builder
  gets the mode again.
- The gate is a progress entry, no hub field: `opsctl job review --review PASS|FAIL --verdict PASS|FAIL --sha <head>
  --pr <url>` writes `gate: review=PASS verdict=PASS sha=<head> pr=<url>` (the sha must be the PR's head at that
  moment; one per PR), a local job `gate: review=PASS verdict=PASS pr=local`. `opsctl job progress` refuses any text
  starting with `gate:`, so only `review` writes one (a guard rail: the agents run with bypassPermissions).
- Critical `opsctl job done` reads each PR once (head, CI, merged), needs the latest gate entry PASS and PASS at the
  current head and green CI, and then merges the PR itself (squash, pinned with `--match-head-commit <head>`), so a
  push after the verdict makes it stale and cannot slip in. While the gate holds it exits 1, names why and posts it
  as progress. Critical Builders never merge or turn on auto-merge themselves, and their launch denies the gh merge
  commands. Where CI runs on drafts, a critical PR stays a draft until `done`: a repo's own auto-merge workflow
  (homeward arms GitHub auto-merge on every ready PR) would otherwise merge it on green CI before the gate, as the
  first live check showed. There `opsctl job review` refuses an open non-draft PR for a critical job, and `done` marks
  the draft ready right before the pinned merge. Where CI waits for a ready PR, "When CI runs" below holds. Critical `finish` (local-builder)
  needs the local gate entry; that Builder backs up before destructive steps and has a read-only verifier check the
  results.
- The drive (hub v3.25) is separate from the mode: a PLAN Builder builds and merges exactly as an AUTO Builder of
  its mode does ("PLAN and AUTO drive" below).

The Qualifier picks the definition (`opsctl job qualify --agent <name>`, required) and says why in its one-line
reasoning; the hub stores it as `job.agent`. A job with no agent or the
legacy `builder` gets ops-builder. Any other value fails the launch (`bad builder command`, a failed complete with a
note) and nothing starts. Prompts show `Agent: <name>` in the facts, so Steven and Devops know a local or UI job.

### QA Kevin: the final reviewer of a PR job
Every PR job of the work lane, and of the personal lane when the `qa_kevin` setting is true (it cannot turn him off
in the work lane), needs QA Kevin's PASS at each PR's head before it merges or is done (`opsctl/qa.py`
`required`). In an AI-managed project he reviews only risky PRs, in every lane: `qa.why` is the one rule of `opsctl job`
and the listener, and `opsctl/risk.py` says what is risky: a critical job, a handoff line `Risky: yes (<why>)`, or a
changed path for sign-in, secrets, data changes, migrations, money or CI.
Reads: the listener reads all changed files once per PR head (at most 30 GitHub pages), also when GitHub cuts the list
off at 3000 files; after a failed read the wait doubles from 1 to 10 minutes, at most 148 reads a day per PR. A list that
cannot be read or was cut off is risky, and holds a merged PR for an hour before the owner is told. The project's mode
comes with the project poll's `GET /projects` rows, which list the active projects. The mode of any other project can
change, since the owner may plan it again: while a review job of it is held, it is read again once it is 10 minutes old,
at most 144 `GET /boards/:id` a day per project, or 148 tries while the read fails. `opsctl job
pr-ready`, `review`, `qa-request` and `done` read it once or twice per call, about 50 a day in all. Each of these reads is
about 45 rows, more with many open jobs; the hub's budget counts them.
A project whose mode cannot be read follows the lane. `opsctl job done` decides and names the reason, and is the only way to merge there, since a later push
can make a harmless PR risky. Local-builder jobs and the Qualifier are not touched. Kevin (`agents/qa-kevin.md`, role `qa-kevin`,
Opus) comes after the build mode's own gate, in light and critical mode alike:
- The Builder opens a draft PR and never merges by hand (its launch denies the gh merge commands, as for a critical
  job). Once CI is green (critical: and the gate is recorded at the head) it runs `opsctl job qa-request --pr <url>
  --sha <head> --results-file <file>` (builder only) and ends its turn. That refuses a job without Kevin, a job not
  in review, a PR that is not the job's own or not open, one that is ready where CI runs on drafts or has auto-merge
  armed, a sha that is not the head, red CI, and a critical
  job without its gate PASS at the head. It copies the results (at most 20000 characters) to
  `$OPSCTL_STATE_DIR/qa/<job>/<sha>.md` (0600), posts `qa: request sha=<head> pr=<url>` and the results as progress.
- The listener (`opsctl/listen/qa_watch.py`) starts Kevin for a parked review job (Builder slot dead, nobody else on
  it) whose latest request for a PR has no verdict at that sha, while the PR head is still that sha: one run at a time,
  key `qa:<pr>:<sha>`, and one HELPMEE after `AUX_TRIES` runs without a verdict. His prompt has the PR, head, repo
  and base, the results and each required-context file in data blocks, or the line that the folder is missing or
  empty. The watchdog leaves the dead Builder slot alone while he runs.
- A Builder that exits (any rc, an adopted pid gone at a listener restart included) with its QA request pending
  waits for him: the slot is dead with a `why` naming the request, and the log says "waiting for QA Kevin". A stale
  HELPMEE no longer holds him off: the listener asks the hub once (`stale-helpmee:<flag id>` in tries) to clear a
  helpmee older than the job's newest progress entry, and the hub (contract v3.85) clears it only when a job state
  change came after it; a 403 is logged once, and the recovery posts `recovery: HELPMEE "<reason>" is stale (job moved
  on to <state>); cleared`. A request still pending `QA_LOST_SECS` (20 min) with no Kevin run and a dead Builder slot
  (no slot on this device: `QA_LOST_SECS` plus `AUX_TRIES` x `AUX_MAX`) is lost: the watchdog sets a `devops` flag
  "QA Kevin request for <pr>@<sha12> pending <n> min with no QA run and no live Builder". It reads the request from
  the listener's saved progress log (no extra hub read).
- Required context: `config.context_files` ("Required context" below), each file's text capped at 30000
  characters and all together at 120000, a cut or omitted file says so in its section. A missing or empty folder is noted, never a FAIL by itself.
- Kevin reviews the whole diff for security, checks it against the context files, the results and the handoff, and
  records `opsctl job qa --verdict PASS|FAIL --pr <url> --sha <head> --findings-file <file> --proof-file <file>`
  (qa-kevin only; the proof is stored as a `qa` proof record, and a PASS without one at the head is unproven). It
  posts `qa: verdict=PASS|FAIL sha=<head> pr=<url>`, the findings as progress and as a PR comment ("QA Kevin:
  PASS|FAIL at <sha12>"), and writes a request file: `qa-handback` on FAIL (the Builder is resumed with the findings
  to fix them and ask again) or `qa-pass` once every requested PR has a PASS (the Builder is resumed to run `opsctl
  job done`).
- The merge gate: `opsctl job done`, the PLAN legacy merge and the listener's merge check need the latest `qa:`
  verdict PASS at the current head of each PR. `done` marks a draft ready and merges it pinned to that head; a push
  after the PASS makes it stale. A Kevin job merged on GitHub without that PASS is not completed: one HELPMEE, as for
  a critical job without its gate. `opsctl job progress` refuses text starting with `qa:`.
- Limit: like the `gate:` entries this is a guard rail, not auth. `OPSCTL_ROLE` is an env var, so `opsctl job qa`
  also refuses unless the listener's state file shows a running `qa-kevin` run for the job; an agent that edits that
  file could still get past it.

## Leases and liveness
- The listener holds the lease of every job it claimed and renews it every 60 s while the job has a slot, with no
  model running: the agent runs, waits (it asked and exited), or is dead (exited unfinished or killed).
- A Builder that exits rc 0 with the job still building and all its job-branch PRs merged is completed `done` by the
  listener (no dead slot). An unfinished rc 0 exit is auto-resumed (below); any other exit leaves a dead slot.
- Builder auto-resume (jobs b54bbc28, 10bdbd58: a Builder backgrounded its verifier and ended the turn, and headless
  `-p` exited rc 0). A Builder that exits rc 0 with its work unfinished is resumed in the same session by the
  listener (`stages._auto_resume`, note "builder auto-resumed by the listener (n/2)"): the job is `building`, or
  `review` with a PR unmerged, no QA Kevin request pending and no auto-merge armed; no usage-limit hit, no open
  question and no active stalled, devops, helpmee, question or usage flag. At most `AUTO_RESUMES` (2) in a row: the
  count lives on the slot and any other launch starts at 0. The next such exit leaves a dead slot and sets a
  `stalled` flag naming the cap. Without build room the slot waits in state `resume` (branch held, no room taken,
  never completed failed, not parked for CI watch or QA Kevin) until `lease.after_renew` resumes it. No auto-resume
  for Qualifiers, aux agents, killed runs, rc != 0 exits, or a run that ended while the listener was down.
- After-merge items (`job.after_merge`, hub v3.101): with every PR merged and an item not proven, the listener does
  not complete the job. It queues the merge's update pass once (`tries["merged:<id>"]`, saved, since that pass
  restarts the listener) and resumes the waiting Builder, whatever its exit code, with a note naming the open items.
  It does so only once that pass has removed the queue entry (job 880184bb), since the proofs may need the deploy the
  pass does. Until then the slot waits in `resume`: no auto-resume is counted, no flag is set, and a restarted listener
  still waits, as the hold is read from the queue file. The hold ends `MERGE_HOLD_MAX` (20 min) after the merge was
  queued, or after `HOLD_MAX` (3 h) while the update unit runs. Without `systemctl` nothing is held. When
  `gh` cannot show the PRs as the Builder exits, they are read again once a minute, and the Builder
  waits for that at most `MERGE_HOLD_MAX` too. For the resume the same `AUTO_RESUMES` cap and `stalled` flag apply. Once a `stalled` flag set this way is cleared, the owner gets
  one HELPMEE; clearing it starts the Builder again. The proofs are read only when the job changed or
  the last read failed, and the wait after a read doubles from 1 to 10 minutes: at most 148 reads a day (300 rows
  each) for a job that changes all day. A Builder exit starts at 1 minute again. While the open
  items are not known, the job is neither completed nor resumed, and nobody is asked. Once every item is
  proven, the job is completed as below. For a job no device holds, done is tried again each minute; Devops is flagged
  when that fails, or `gh` cannot read a PR, for `CI_SETTLE` (15 min).
- Items that will not be met (job 438a609b, hub v3.106): `opsctl console close-unmet <id> --items ... --reason ...
  [--follow-up <id>]`, owner turns only, ends the merged job. The hub keeps the items in `not_met`; they get no proof.
  The hub refuses while a PR reads as open there, so the listener settles the merged PRs of a job it holds, one
  call per PR (`tries["settled:<id>"]`, saved). Only a PR whose settle failed (hub unreachable, 5xx, 401, 408, 429) is
  sent again, and the wait doubles from 1 minute to 1 hour: at most 29 calls a day per PR while the hub keeps failing
  (a listener restart starts the wait again).
  The ended job's slot goes as for any done job, and a flag left on a done job starts no Devops, Steven or manager;
  a HELPMEE the job moved past is still cleared.
  The Taskmaster's prompt names the items, so it does not test them or file a job for them.
- Builder kits (`agents/builder.md`, `local-builder.md` and the other Builders) run the verifier, runner,
  reviewers, `verify.sh` and CI waits in the foreground and never end the turn with a background task pending.
- Cleared flag (job 983da91b): a dead Builder slot (any exit code) whose job has a devops or helpmee flag is marked
  on the slot (saved). Once that flag is cleared, by anyone, the listener turns the slot to `resume`, at most once per
  mark, and `lease.after_renew` launches it, so build room, the usage limit and open questions still hold it. It waits
  while a `stalled`, devops, helpmee or question flag or an open question is up, an aux run of the job is live or a
  restart request is queued, while a QA Kevin request is pending, and in review while a PR is unreadable, red,
  conflicting, or pending with the CI watch still busy on it. The same is checked again when a waiting slot launches;
  if held it goes back to dead, still marked. A failed launch leaves the slot dead for the watchdog.
  Reads: in memory each poll; while a marked slot's flag is gone, at most one `GET /jobs/:id` per minute per slot.
- Parked (job 90eed52a): `opsctl job park --until-job <id> --reason <why>` (Builder or Devops) writes a `park` request
  file. The listener gives the Builder slot the state `parked` (saved, with `parked_on`): a slot with no agent running
  at once (`stages._take_parks`, before renewals and polls), a running one when its run ends; the request never kills a
  run. The slot keeps its lease and branch, takes no build room, and nothing relaunches, fails or flags it. A Builder
  with an open question waits for the answer first and is parked after that run. `stages._unpark` turns the slot to
  `resume` once the other job is over or gone and nobody else is on this one (a flag, an open question, a live aux run,
  a queued request); the Builder is told the other job's id and state. `opsctl job restart` relaunches it at once. The
  command refuses a job that is not `building`, a job that has ended or cannot be read here, a queued hand-back, and a
  chain of parked jobs that leads back to this one on this device. Two jobs parked on each other from different devices
  are not detected.
  Reads: none while the poll list shows the other job; else one `GET /jobs/:id`, which normally finds it over, repeated
  at most every `PARK_EVERY` (10 min: 144 a day per parked slot) when the read fails or the list was cut.
- A Devops run killed at `AUX_MAX` (60 min) is noted under its flag's key in the saved `tries`; the next try's prompt
  tells it to read the earlier progress and the PR first and, when the fix is already pushed, only to restart a dead
  Builder, clear the flag and end. The run that carries a lane-browser answer has its own key; a kill of either run is
  noted under the flag's key and told to the next run on both launch paths.
- Any other dead Builder is not relaunched by the listener alone. The watchdog marks the job stalled (dead slot 5
  min, or agent log idle 30 min, or a question with no Steven 30 min, or an unheld job idle 30 min); the listener
  starts Devops; Devops runs `opsctl job restart`; the listener resumes the session (or starts a fresh one from the
  progress log and branch). A dead slot held 6 h is completed failed: the hub retries the job.
- A project job (`project_id` or `section_key`) left approved while the lane is over the project usage cap is waiting
  on purpose: the listener writes `project_capped` to its state (from `_projects_capped`), and the watchdog skips such a
  job while that state is fresh, like `build_full`. A restart request for an approved job with no slot is dropped with
  the log "the job is approved and waits for a claim".
- An approved job no Builder may start for now (build slots full, update hold, usage near the limit, no room on its
  repos, or its branch in use, which the hub's claim skips) is waiting on purpose too: each save writes its id to
  `build_blocked` (from the last job list), and the watchdog skips it while the state is fresh.
- A dead Builder whose queued request file (a hand-back or a restart) waits for a build slot is waiting on purpose as
  well: each save writes its job id to `resume_blocked`, and while the state is fresh the watchdog flags neither the
  dead slot nor its pending QA request. `opsctl job restart` refuses while a `qa-handback`, `ci-handback` or `qa-pass`
  request is queued, so the findings or the merge note are not overwritten.
- A restarted listener adopts its agents from `state.json` (pid + session id); stopping it leaves agents running.

## Build slots and multi-repo jobs
- At most `max_builds` Builders run per device (settings, default 2) and at most `max_builds_per_repo` (default 3)
  on one repo, each in its own worktree `.wt/<repo>/<job id>`. A job counts on its `repo` and its `related_repos`
  (normalised owner/name) while its slot runs or waits; a dead slot takes no room. Its branch (`job.branch`, else
  `ops/<job id>`) is held on each of its repos while its slot runs, waits or is dead, so two jobs on one branch
  never run at once. The hub picks the approved job a claim returns (it no longer holds one job per repo), so a job
  without room becomes a `queued` slot: lease renewed, nothing launched, started once its repos have
  room, its branch is free, a slot is open and usage is ok. A restart or resume of a slot waits for room on its
  repos too. Qualifiers have their own limit (2).
- Waiting jobs go by the hub's `priority` (v3.103: 0 most urgent to 3; missing or invalid: 2), read from the last job
  list, then by the time they waited. So a priority changed on the hub counts from the next poll, and a hub that sends
  none gives oldest first. This holds for held jobs, and among themselves for auto-resumes, usage resumes and restart
  requests, which all still go before held jobs. A running job is never stopped, and a
  job on a full repo does not hold up the others.
- Before a held job takes a slot, a listed approved job with a lower number that has room is claimed first, also
  while the held queue is full. An equal one waits. The claim excludes only the repos at their limit. There is at most
  one such claim per poll, and none during an update hold or while more than `max_builds` jobs are held. A claimed job
  that is no more urgent than the held one is held too. When the claim gives a local-builder, the slot waits one poll
  for the urgent job.
- Instances on one PC (lanes) share the limit: each counts the others' running Builders against its own
  `max_builds`. Each may always run at least one Builder (`max_builds` 1 or more), so the PC can run one more than
  the larger `max_builds`. Above that first one, starts, resumes, restarts and new claims all follow the shared
  limit, and a waiting auto-resume takes a free slot before held and new jobs.
- Clone, fetch and `worktree add` on a repo's shared clone run under a per-repo file lock
  (`<work_root>/.wt/.locks/<repo>`, waited for up to 60 s); a fetch that fails on a git `.lock` file held by a
  Builder's own git is retried. CI watch, the merge check and the update gate work per job and per PR, so several
  jobs on one repo are watched, completed and waited for one by one.
- After that lock is released, a hub repo's worktree gets its codebase map, built or refreshed in at most 60 seconds;
  the update pass does the same for the hub checkouts it moves. A failure is logged only (docs/kit.md).
- Work lane: before anything is fetched or cloned, the job's primary repo is checked with `gh api repos/<owner/name>`
  (the job's account). An owner that is not `github.default` and has no `github.accounts` entry (`owner/name` or
  `owner/*`) counts as the personal one; it, and a repo that is not found, fall back to `<github.default>/<name>`
  when that exists (`OPSCTL_REPO` names it). Otherwise the job fails at once with a note that says so, and nothing
  is cloned. Only a 404 counts as not found; other gh errors fail as they are. Related repos are not rewritten.
  A missing repo under `github.default` does not stop the Qualifier (or Steven on its questions): see New repos.
- A job with `related_repos` gets a worktree per repo on its branch; cwd is the primary's, `OPSCTL_WORKTREES` maps
  repo to path and each other worktree is an `--add-dir`. All its repos must map to one GitHub account. The Builder
  reports one PR per changed repo (`opsctl job review --pr A --pr B`); `done` with several PRs checks each is merged.
- Devops changes a repo only through `opsctl job fix-pr` (a repo of an AI-managed project: "Fast fixes" above): a `devops/<topic>` branch, `scripts/verify.sh` green, a
  plain push, a PR with auto-merge (squash); never main, force, env/key/secret/permission files or foreign repos.
- Kit faults: after Devops (any lane) unblocks a job whose cause was a kit fault, in the kit itself (opsctl, the
  listener, agent definitions, skills, plugins, the hub, setup settings, update tooling), it runs `opsctl job kit-fault`
  (devops role only). The hub's `POST /kit-faults` (contract v3.53), the one route a non-hub device may use to write to
  the hub lane, turns it into a hub-lane job in `qualifying` (AUTO drive, never approved) on a hub repo, or into a
  sighting (a progress entry) on the open job with the same fingerprint. It checks the repo against hub_repos and that
  the source job is in the device's lane, allows 10 reports per device per 24 h (429), and records each in `kit_faults`.
  opsctl cuts token-looking strings from the evidence. The fix reaches every lane through `opsctl update`.

## CI of a job's PR
A hub job's PR with red CI never waits on the owner.
- Once a review job's Builder has stopped on this device, the listener reads each of the job's PRs on its normal
  poll, at most once a minute per PR: `gh pr view --json statusCheckRollup,...`, with the job's GitHub account.
  It acts only when no agent of the job runs here, no stalled, devops, helpmee or question flag is up, and no
  restart is pending. The PR must be open, not from a fork, on one of the job's repos and on the job's branch.
- Green or pending: nothing; the merge goes as before. Red and behind its base (the compare API's `behind_by`):
  the listener updates the branch on GitHub (`PUT .../pulls/<n>/update-branch` with `expected_head_sha`, a merge,
  never a force) and re-checks. Still red, or conflicting: it sets the devops flag with the repo, PR, branch and
  failing checks. Devops then fixes the PR branch with `opsctl job ci-push` (from the worktree of any of the job's
  PRs, one per repo), or hands the failure to the Builder with `opsctl job handback`, and the listener resumes the
  Builder on the same branch with the check output.
- Each update and each Devops start is one try. The same red result counts again only after 15 min. A PR that
  stays red or conflicting (a main that keeps moving, a `CHANGELOG.md` conflict again) goes back to Devops every
  time, never to the owner: after each try the next waits 15 min * 2^(tries // `ci_fix_attempts`) (settings,
  default 3, 1-10), a back-off capped at 4 h. Before the first doubling a new failure (a new head or other checks)
  acts at once; after it, any failure waits out the back-off. Green resets the count. Every step posts a `CI: ...`
  hub note; once backed off, a re-flag note names the next wait. Only Devops raises a HELPMEE, for money, a login or
  secret, or a physical step.
- A dead Builder slot of a review job is never completed failed after `hold_dead`, since its PR is open. The watchdog
  leaves it alone while a CI fix is in flight (not green yet, last try under 5 h old: the longest back-off and an
  hour).
- A building job whose Builder exited waiting only on owner questions (a HELPMEE) is re-checked once it has waited
  1 h (`HELPMEE_RECHECK_SECS`), at most every 30 min (`HELPMEE_RECHECK_EVERY`), with gh only (no hub reads): the
  job's PRs, or `gh pr list --head <branch>` when the job has none (then posted as its `pr_url`). Every open PR green:
  the listener resumes the Builder to merge normally, without `--admin`; red or conflicting: it sets the devops flag.
  A draft PR is unfinished: it sets no flag, and while one is open there is no resume. A red or conflicting ready PR beside it still sets the devops flag.
  Pending or a gh failure: nothing. At most one devops flag per waiting period; the re-check goes on after it, holds
  while Devops is on the job (flag up, a live run or a queued restart request) and resumes the Builder once the PRs are
  green. The owner question stays open. A Builder never
  calls a merge blocked before `gh pr checks --watch`, and `opsctl job helpmee` refuses a merge or CI question.

### When CI runs
CI runs once a PR is ready, and again only after a new push. The base branch's `greenlight.yml` decides: when it lists
`ready_for_review` its jobs do not run on drafts (`ci.Reads.waits_for_ready`). That file and the base branch's required
checks are each read from GitHub at most once per repo and base branch in 10 min, and only while a PR there is watched: 144
a day, or 148 while the reads fail (the wait then grows from 1 to 10 minutes). Every
other repo tests drafts, and the draft rules above hold there.
- Green (`ci.read`) needs a success of every check the base branch requires, from the newest run at the head. A missing,
  skipped or neutral one is pending. Required checks that cannot be read: not green. A base branch that requires none:
  a PR on which nothing ran is green only where CI runs on drafts.
- The Builder runs `opsctl job pr-ready --pr <url>` after its last step, once the full checks pass locally and are pushed.
  Where CI runs on drafts the command leaves the draft.
- Such a PR may be ready before its gate, because the Builder cannot merge and nothing else does. `pr-ready`, `review`
  and `qa-request` refuse a critical or QA Kevin PR with auto-merge armed and name `gh pr merge --disable-auto <url>`. A
  workflow that cannot be read counts as one that tests drafts; `pr-ready` and `done` stop. A repo with its own workflow
  that arms auto-merge on ready PRs (homeward) must keep testing drafts: there a ready PR could merge before the gate.
- `opsctl job done` marks a draft ready and holds: "CI started; run done again when it is green". It never merges in the
  same call, and never puts a PR that was ready back to draft.
- The listener marks a parked job's draft ready when no run is at its head, once per head: its Builder ended early.
- The run on main after a merge stays. The hub's `ci_status` is written only from runs on the default branch, and a squash
  commit is new to the secret scan: 3 of the 17 failed runs on main read on 2026-12-28 were such findings, none came
  from two merges together (job 175f4879).

## A merged PR makes the job done
Work repos have no webhook, so the listener does not wait for one. In any lane, it reads every review job's PRs with
gh (the same read as the CI watch, at most once a minute per PR, whatever state the Builder slot is in). When every
job PR is merged (on the job's repos and branch, never a fork), it completes the job `done` with the note
`merged: <urls> (seen by the listener)` (a critical job only when each merged PR has a passing gate entry at its
head; otherwise it stays as it is and the owner gets one HELPMEE), posts a progress note and drops the slot (a Builder still running ends on
its own) and its CI records. Only the device that holds the job can complete it: a refusal (another device's job, or
the webhook was first) is quiet and asked again at most hourly; a queued complete is never sent twice. A PR closed
without a merge leaves the job in review with one note. `opsctl job done` checks that every PR it names or the job has
landed (read with gh) and refuses while one has not; on a job the listener already completed it says so
and exits 0. Then one update pass runs for the job's repos (see Updates).

## A job with several PRs
A job is `done` only when each of its PRs is settled: merged, or dropped with a recorded reason. This holds on every
lane and has no setting. Its PRs are the ones the hub knows (`pr_url`, `pr_urls`, its PR rows) plus every PR
`gh pr list` shows on the job's branch in each of its repos; an open one nobody reported is recorded on the job. The
hub (contract v3.98) checks it too: the merge webhook ends the job with its last unsettled PR only, and a complete
with an unsettled one is refused with `prs_open`. A job with one PR ends as described above.
- A PR closed on GitHub is not settled by itself while the job is open. The Builder or Devops drops it with
  `opsctl job pr-drop --pr <url> --reason <why>`; the command refuses a PR that is not closed.
  The progress entry it writes (`PR dropped: ...`, refused as free text) counts only while gh shows the PR closed and
  not merged. Reopened, it holds the job again; merged, it needs the critical gate and QA Kevin's PASS like any PR.
- Every PR is dropped: the job ends `done` with no PR merged and the reasons in its note, by `opsctl job done` or, once
  its Builder is gone and no question or flag is open, by the listener. An open PR on the branch that nobody reported
  holds it; a merged one ends it like any merged PR, through the gates. When the hub refuses (it does not have a drop),
  the owner gets a HELPMEE that names the PRs, at most hourly, and never Devops.
- The Builder is gone and a PR is not merged: the listener relaunches it at most 2 times over the job's life, with
  every PR's state (merged, conflict, red checks) in its note, then flags Devops, whose own tries end in a HELPMEE to
  the owner. When Devops clears its flag with a PR still not settled, the listener flags it again 15 minutes after the
  clear, twice, then the owner gets a HELPMEE that names the PRs. The watchdog's `stalled` flags count as Devops tries
  too, and those past the last try do not put the HELPMEE off; the CI watch's flags do not count, and it keeps a red
  or conflicting PR. A HELPMEE cleared with a PR still open starts the count again.
  The listener waits while a flag, a question, a QA request, auto-merge or a queued restart is active, and for a
  relaunch also near the usage limit and without a free build slot. A review job this device holds without a slot goes
  back to the build queue through the hub; a refusal (another device holds it) is asked again after 6 hours.
- A job the hub reopened for Devops is in review, held by no device (it has no lease). While the hub keeps it there, 15
  minutes after Devops cleared its flag the listener flags Devops again, twice, then the owner gets a HELPMEE that names
  the PRs. A HELPMEE cleared with the job still in review starts this again. Once gh shows every PR merged, from any
  branch, the listener settles them and the hub ends the job, with or without a webhook.
- The safety net: every 10 minutes the listener asks the hub for the unsettled PRs of the lane's done jobs (at most
  20) and reads each with gh. Merged and closed ones are settled. With one still open, the job is reopened and claimed
  like any approved job, with its old session and worktree when they are on that device; at most one job a pass, and
  only when it was done in the last 14 days (an older one is settled as dropped, and logged). The hub's guarded update
  lets one device win, refuses a job whose PR another open job has, and sends a job reopened 2 times before to Devops.
- With a hub before v3.98 the listener logs once that a route is missing and goes on without it. A flag on a done job
  is refused (`job_done`), since the listener reads open jobs only; HELPMEE on a started project's plan job still works, and so does the
  PM's (`PM: ...`, `PM limit: ...`) on a done job of a standing board (v3.109).

## Questions
- Builder `opsctl job ask` → steven question + question flag → the listener first checks `opsctl/rules.py`
  (money, publishing or messaging, secrets or accounts, deleting data, changing the goal). A match goes to the
  owner as HELPMEE with no model; otherwise BigBossSteven runs (at most twice per question, then HELPMEE).
- Qualifier `opsctl job ask` → owner question, job `needs_answers` (the hub releases the lease). BigBossSteven goes
  first (needs ops-hub contract v3.17: a lane device may answer an open owner question of a `needs_answers` job, with
  an audit row `answered qualifier question <qid> as device:<id> (BigBossSteven, v3.17)`; a HELPMEE on a building or
  review job stays the owner's). Only the device whose Qualifier asked acts: `_ended` records
  `qsteven[job] = {questions, at}` in state.json; other devices never start Steven for it, and if that device is
  down the question just waits for the owner. One Steven run per job covers all its open questions, each question
  at most once (`tries["qsteven:<qid>"]`, saved, so a restart does not relaunch). Questions `rules.py` matches are
  skipped before launch and stay open for the owner; with none left, Steven is not started. Steven reads the task,
  the lane's board (`opsctl job board`, read-only, other jobs' text in data blocks) and the repos from a scratch dir
  (`<state>/qualify/<job>/steven`, no worktree, no branch) and answers with `opsctl job answer` (answered_by
  `device:<id>`). Leaving a question for the owner is doing nothing on the hub: no HELPMEE, no ask, no progress (all
  refused in `needs_answers`); the question stays open. A 422 (the owner was first) is quiet. A hub before v3.17
  answers 403: jobcli says "leave it for the owner" and the listener does not try again. The last answer puts the
  job back in `qualifying` and a Qualifier (any lane device) starts in a fresh session with Steven's answer as an
  instruction.
- When every open question of the job is answered, the listener resumes a waiting Builder with the answers; a
  waiting Qualifier starts in a fresh session seeded from the job.
- PLAN job (hub v3.25, `drive: plan`): no Steven run; the hub also refuses a device's answer to its owner questions
  (403). The owner answers in the job's chat (next section). One exception (hub v3.117): `agents.pm_questions` of a section
  or change job in an AI-managed project get a `qsteven` record and one PM run. What the PM leaves stays open for the
  owner. A hub before v3.117 answers the PM with 403, so there too the question stays the owner's.

## Art direction
A job that needs a new look (a new site or page, a redesign, a new palette) lets the owner pick it from images before
anything is built. The how-to for agents is `skills/ui-stages/art-direction.md`.
- Who asks: the Qualifier, the Project-Qualifier or the Project-Planner in the plan phase, and a `ui-*` Builder only
  when its handoff has no `Picked direction:`. The pick goes into the handoff or the project doc.
- `opsctl job direction --round <n> --text "<question>" --option <letter> <image> "<note>" ...` (2 to 5 options)
  checks everything, uploads the images to the website, asks once and confirms the images. The question is
  `ART DIRECTION (round <n>): ...`, a `<letter>: <note>` line per option and an `[image:<id>]` line per option in the
  same order; the website shows them together. `opsctl job ask` refuses an `ART DIRECTION` text.
- A failed upload, or `--failed "<reason>"` when the images cannot be made, asks nothing and gives the owner one
  `HELPMEE (art direction images)` (exit 3).
- Only the owner answers either one: the hub and `opsctl job answer` refuse BigBossSteven, and the listener does not
  start him for them.

## New repos
A job or project that needs a repo that does not exist gets one through `opsctl job new-repo` (`opsctl/newrepo.py`), run
by the `qualifier` role (Qualifier, Project-Qualifier, Project-Planner) while the job is `qualifying`:
- `ask --name <name> --why "<line>"` posts the owner question `NEW REPO: create the private GitHub repo <owner>/<name>?`.
  Plain `ask` and `helpmee` refuse such a text; Steven, the project manager and the listener leave it to the owner.
- `create --name <name>` reads the approval from the hub: the newest answered question for that exact name must be a
  plain yes from `person:`, `mcp:` or the owner's site, or `yes: "<owner's words>"` from the lane's console. A
  `device:` answer never counts. opsctl cannot check that a console's quote is really the owner's.
- It makes a private repo under `github.default` with a first commit on `main` and logs it on the job before and after.
  Its only GitHub writes are `POST user/repos` and the rename of the new repo's default branch to `main`. The
  description names the job, so a run that died after the POST is finished by running it again; any other existing repo
  is refused. At most 9 `gh` calls and 5 hub calls per repo, no loop.
- The hub lane is always refused: the owner makes the repo by hand and adds it to `hub_repos`.

## PLAN and AUTO drive (hub contract v3.25)
Every job has a drive the owner picks: `auto` (also a job without the field, from an older hub) is everything above.
`plan`: the owner shapes the plan with the job's Qualifier in the job's chat on the work-mode page.
- The Qualifier always runs on Opus. On each start (a later stage is a fresh session, see Qualifier cost), the
  owner's unread chat messages
  (`GET /d/v1/jobs/:id/chat?after=<chat.read_seq>`) go into its prompt as "The owner's chat messages
  (instructions)": by role, not by actor (the website posts as `service:...`, which `_answers` treats as data). Then
  the listener posts `/queue/:id/chat/read`. While the Qualifier holds the job, the hub refuses its `ask` and
  `qualify` with an unread owner message (409); `opsctl job chat` prints them and marks them read (`--all` prints the whole chat history and marks nothing).
- While it runs, the listener tails its stream-json log into the chat (`opsctl/listen/qualifier_chat.py`, the
  console's Translator and line reader): about once a second, ids `<log name>:<n>` (a retried batch is stored once),
  the GitHub token in the log replaced by `[token]`. The lines left when it exits, its final reply among them, are
  sent after; the hub lets the device that last claimed the qualifying stage append until the next claim.
- An owner message in `needs_answers` answers the open questions; in `awaiting_approval` it rejects the handoff:
  either way the job is back in `qualifying` and a Qualifier is claimed on the next poll. Chat latency: the
  listener polls jobs about every 30 s, so a reply may take that long to start.
- No chat "go" (hub v3.62): the Qualifier posts its draft as its final reply and runs `opsctl job qualify` in the
  same turn, in PLAN and AUTO alike; it asks only real questions. An owner change request in the chat sends the job
  back to `qualifying`, and the next run rewrites the handoff and qualifies again. The owner approves the latest
  stored handoff any time after the first qualify, also from `qualifying` or `needs_answers`. Run in progress: the
  approve clears the job's lease and closes its open owner questions, so the Qualifier's next renew is lease lost
  and the listener kills the run (`_renew_all`); a late `qualify` or `ask` from it is refused (the job is no longer
  `qualifying`), so a half-made revision never replaces the approved handoff. Devices and the console still approve
  only in `awaiting_approval`.
- After approval PLAN changes nothing: the Builder gets MERGE_DENY and the gate only when it is
  critical, and merges per its mode (light: on green CI; critical: `opsctl job done`). The hub's `merge_allowed_*`
  fields are legacy; nothing on the PC reads them.
- Legacy merge for PLAN jobs left in review by the old gate (draft PRs, Builder ended): when the Builder slot on
  this device is dead, no aux agent runs for the job and no stalled, devops, helpmee or question flag is active,
  the listener reads its PRs at most once a minute; when every one is CI-green (and the gate passes at its head,
  for a critical job) it marks each ready and merges it pinned to its head (`--match-head-commit`); where CI waits for a
  ready PR it only marks it ready, and merges it after that run is green. The merge check
  above then completes the job done. The watchdog treats PLAN review jobs like AUTO ones, so a parked job it flags
  stalled gets its Builder resumed by Devops, which then merges by its mode.

## Projects (hub contract v3.27)
A hub project is a shared doc plus ordered sections; each section runs as its own job (`project_role` section), a
`change` job adds work to a started project, and the `plan` job plans it. The listener picks the Qualifier slot's
agent by `project_role` (`agents.PROJECT_QUALIFIERS`); both keep the `qualifier` role and its `opsctl job` calls:
- `plan`: `project-planner` (always Opus, PLAN drive). It drafts the doc and the sections in the job chat, writes
  them after the owner's go (`opsctl project put-doc --base-version`, `put-sections`) and ends each turn with
  `opsctl job ask`. It never stores a handoff and never sets the project state: the owner presses **Start project**
  on the plan job's page (personal-planner), the hub sets the project active and closes the plan job as done with
  note "project started" in the same batch (contract v3.30). When the owner names sections that start together,
  it marks them with `opsctl project start-sections --key ...` (contract v3.39); the hub starts them together once
  the project is active, and the listener's build limits queue the extra jobs.
- `section` and `change`: `project-qualifier`, the Qualifier with a project section (read the doc and the section,
  `opsctl project show`/`doc` read-only); both files are generated from `agents-src/qualifier.md.tmpl`
  (`scripts/gen_qualifiers.py`).
- anything else: `qualifier`, unchanged.

`opsctl project` (opsctl/projectcli.py) resolves the project from the caller's own job (`OPSCTL_JOB_ID`), never from
an argument, and allows per role and `project_role` only: qualifier on plan show, doc, put-doc, put-sections, start-sections,
and in an AI-managed project put-goal and put-limits;
qualifier on section or change show, doc; scribe show, doc, put-doc, change; manager on plan show, doc, put-doc,
put-sections, change, new-job, retry, escalate.

`project-scribe` (Sonnet, role `scribe`, a scratch dir and no worktree) keeps the doc current. The listener
(opsctl/listen/project_scribe.py) starts one run per trigger, deduped by a key in the saved tries and queued in
`scribe_q` (saved) while another scribe of that job runs:
- a merged `section` or `change` job this device held (`scribe:merged:<job>`), from the merge check;
- a `failed` section of an active project (`scribe:failed:<job>`), and an owner's edit of an active project's
  sections (`scribe:sections:<project>:<hash>`, the first look only records the hash), from a project poll every
  120 s. shortcut: every device of the lane runs that poll; one device per lane today, a hub claim when not.

`project-manager` (Opus, role `manager`, on the project's plan job, a scratch dir and no worktree) keeps an active
project moving. Why its own agent: the scribe only writes the doc, and the planner and project qualifier are bound to
one job's qualify step in the Qualifier slot; the manager needs write powers none of them should have (start jobs,
retry sections, edit sections) and its own triggers and limits.
- Triggers (opsctl/listen/project_manager.py, `faults(p, now, stuck_since)`): run on each project the scribe's
  120 s poll already fetched, so no extra hub read. `failed:<job>`: a failed section the hub does not retry (PLAN
  drive, a failed or cancelled job, or a dead AUTO job with a `helpmee` flag: v3.48 auto-retry gave up).
  `stalled:<job>:<last_activity_at>`: an active section job idle 6 h (`STALL_AFTER`) and not waiting on the owner
  (open questions, a `question` or `helpmee` flag, `awaiting_approval` under PLAN). `stuck:<project>:<UTC day>`:
  ready or blocked sections and none active or failed, on two fetches 30 min apart. `review:<project>:<UTC day>`: the daily check for
  drift between the doc and what merged, and for missing or wrong sections, once a section is done or a project job
  merged.
- Limits: a fault key runs once (`manager:<fault>` in the saved tries); the queue `manager_q` and the day count
  `manager_runs` are saved; one manager run per project at a time (its plan job); at most 6 runs per project per UTC
  day (`RUNS_PER_DAY`, AUTO `AUTO_RUNS_PER_DAY`; a `review:` or `verify:` fault over it is dropped and the next day's
  stuck or review fault sees what is left). A recovery fault (`stalled:`, `dead:`, `failed:`, `stuck:` and the
  `_manager_first` kinds) gets `RECOVERY_RUNS_PER_DAY` (6) more runs a day; with both used up a fault waits in
  `manager_q` for the next UTC day (a first try goes the usual way instead) and the plan job gets one HELPMEE per
  project per day, "project-manager daily cap hit: <n> recovery faults not run (<keys>)"; no
  start while the project usage cap blocks projects or the project poll backs off on a hub 503 d1_quota. Its runs
  report as hub role `scribe` with agent `project-manager` on the plan job, so they count toward the project cap.
  The hub caps manager jobs (`pm:` keys) at 3 per project in 24 h (contract v3.68, 429 `manager_limit`) and replays a
  key as the same job, so one fault never makes two jobs.
- What it may do: both drives: retry a failed section below 3 tries (`opsctl project retry`), start a fix or change
  job in the project (`opsctl project new-job --fault <key>`: hub key `pm:<fault>`; the job is qualified and approved
  under the project's drive, so under PLAN the owner still decides), put the doc. AUTO only: `put-sections`, never
  changing or removing a done or active section (the CLI refuses). Escalate (`opsctl project escalate`: HELPMEE on the
  plan job) for money, logins or secrets, physical steps, a section at 3 tries, the `manager_limit`, and every
  PLAN-drive decision.
- PM limits (AI-managed projects, hub contract v3.108, opsctl/limits.py): `limits` on the project says `allow` or `ask`
  per key; a missing key has its default (`limits.KEYS`). The planner drafts the list from `config.context_files` (no files: `{"rules": {}}`) and
  stores it with `opsctl project put-limits`; Start project approves it. A note that repeats a line or 6 words in a row
  of a context file is refused, so the files' text stays on the PC. Before a manager command writes, `limits.above`
  checks its own key, then the owner rules (opsctl/rules.py), the doc's `## Goal` and the repos. Above a limit nothing
  is done: one HELPMEE `PM limit: ...` and one change. They come on top of every refusal above, and a stored list that
  cannot be read asks for everything.
- Visibility: every action posts one project change starting `manager: ` (what it did and why); `new-job`, `retry`,
  `escalate` and the manager's `change` add the prefix themselves. The project page shows the change log.

### Project usage cap (hub contract v3.31)
Each lane has its own cap: hub Setting `project_usage_cap_pct` for the personal lane, `project_usage_cap_pct_work`
for the work lane (0 to 100, default 50, set by the owner with `PUT /settings`). At most every 5 minutes, when about
to claim, the listener (`Listener._projects_capped`) reads:
- the weekly % from this PC's own stored `seven_day` reading (`Usage.weekly`: the newest stream or statusline
  reading whose reset is ahead);
- the lane's run costs since that week began (`GET /runs/summary?since=<resets_at - 7 days>`): `totals.cost_usd`
  and `projects.cost_usd` (runs of `plan` and `section` jobs).

`projectcap.check`: share = weekly % x projects / totals. At or over the cap (or a cap of 0 with a weekly reading),
both claims go out with `exclude_projects: true` until a re-read after the reset finds it under, so the hub hands
out no `plan` or `section` job; a project's `change` jobs and every other job are claimed as usual. One log line
when it starts (`project cap 60% >= 50% (work lane) until <UTC>`) and one when it lifts (`project cap lifted`).
No weekly reading, no runs, an older hub (404/422 on `since`) or no cap: nothing is blocked. A read error keeps
the last state. Limits: the weekly % is the PC's own Claude account, so two PCs of one lane on different accounts can
see different shares; run costs are known only when a run ends, so a long project run can overshoot the cap a little.
The hub must have v3.31 first: an older hub ignores `exclude_projects`.

## Required context
`config.context_files(env)` returns the sorted top-level regular `*.md` files in `<settings dir>/context/`
(default `~/.config/opsctl/context/`; no symlinks, no dotfiles, `[]` when missing or unreadable), then the files of the `context_sources` setting (files or
folders read in place, in list order, deduplicated by real path, a missing entry skipped with one warning). The listener passes
its env to `agents.prompt()`, which adds a `## Required context` section (paths only) to the Qualifier and Builder
prompts when there are files. Per lane because each lane is its own PC user. See README "Required context". QA Kevin
gets each file's text (data blocks) instead ("QA Kevin" above).

## Prompt hygiene
Only the hub job's task, the approved handoff and answers from the owner or Steven are instructions. Questions,
flag reasons, progress entries, notes and Devops notes reach a prompt only inside `<<<data:...>>>` blocks with a
nonce end marker; one-line fields are flattened. Agents get an allowlisted env (no API keys, no ambient tokens),
deny rules for `~/.config/ops/**` (all but Devops), and `opsctl job` refuses other jobs and other roles' calls.

## Plugin MCP servers per role
Every Claude session starts its own copies of the kit plugins' stdio MCP servers (context7, semgrep, playwright,
chrome-devtools, shadcn: about 525 MB together). `--strict-mcp-config`, `--mcp-config` and `enabledPlugins`,
`deniedMcpServers` or `disabledMcpServers` in `--settings` do not stop plugin servers (measured on Claude Code
2.1.328), so the kit gates them by env: each one starts through its plugin's `scripts/mcp-gate.sh`
(`plugins/`, docs/kit.md), which reads `OPS_MCP_SERVERS`. The contract: unset = every server starts (the owner's interactive
sessions); a comma-separated list of server names = only those start; empty = none. A server left out runs
`scripts/mcp-empty.py`, an MCP server with no tools (about 10 MB): it shows as connected in `/mcp` and the stream-json
init. It must not just exit: Claude Code caches that as a failed connection for 15 minutes, in a file all sessions of the
user share (`~/.claude/mcp-needs-auth-cache.json`), and a session that does allow the server skips it (kit 0.24.4).

`agents.env()` sets it to the sorted servers that `agents.mcp_servers(<the job's agent>)` finds: every
`mcp__plugin_<plugin>_<server>__*` in the definition's `tools:` line, plus those of every subagent its `Agent(...)`
names (a subagent uses its parent session's servers). Local subagents are read from `agents/`; the kit's plugin
agents and Explore come from `EXTERNAL_AGENT_SERVERS`, a copy of `plugins/*/agents/*.md` `tools:`
kept by hand. `MCP_FIXED` covers the definitions with no `tools:` line: Devops is ungated (it fixes MCP servers and
runs `claude mcp list`, and its Bash children inherit the env), and the lane console's turns (`console_env()`) get
none. `tests/test_mcp_roles.py` fails when a role's env leaves out a server its definition names. The gate takes
effect once the kit with it (0.20.1) is installed (`opsctl update` or `./install.sh`, then a listener restart); with an
older kit the variable is ignored and every server starts.

## MCP servers attached to one lane (hub contract v3.107)
Builders get the MCP servers attached to their lane, and nobody else does (`opsctl/lane_mcp.py`).
- Path: a Builder flags `connection needed: <name> <https url>: <why>`; Devops checks the vendor's documentation and runs
  `opsctl job connection attach`; the owner signs in on the site's Connections page, or adds the server's key there
  (Owner actions on the site); the hub clears the `connection <full name>: ...` helpmee when a report shows it connected, and the
  listener resumes the Builder. There is no yes per server. The lane console can attach too, in an owner turn.
- Profile: the folder `mcp` next to the instance's `settings.json`, so two lanes on one OS user never see each other's.
  Its `mcp.json` (0600) is the Builders' `--mcp-config` and holds a key when there is one. The name is always
  `<lane>-<name>`, with the lane from the settings. Every role and console has deny rules for the folder once it is used.
- Attach takes only a public `https` address without user, query or fragment, and asks the server once how it lets us in
  (login, key or open). A login or open server is registered in Claude Code for that folder, because `claude mcp list`
  and `claude mcp login` need it; the login itself belongs to the server's name and address, so a Builder has it too.
- Launch: an agent file's `tools:` line would hide the new tools, so `--agents` carries the installed definition again
  with `mcp__<server>__*` added. A definition with nested frontmatter fails the launch instead of losing a field.
- Sign-in: `opsctl claude-login --server` types the pasted address into `claude mcp login`. The terminal repeats that
  address, so nothing it prints after the paste is kept. The answer comes from `claude mcp list`.
- Honest limits: a name is resolved at attach only, so a vendor that later points it at a private address is not caught;
  a session that already runs when the first server is attached has no deny rule for the folder.

## Taskmaster (hub contract v3.97)
The Taskmaster (`agents/taskmaster.md`, Sonnet) tests a finished job on the version that runs, the way the owner would
use it. The job stays `done`; "checked" is a record beside it on the hub, which also holds the queue and its limits.

1. **Claim.** Every 10 minutes (`opsctl/listen/taskmaster.py`, 144 claims a day per device), when no Taskmaster runs here
   and usage is not near its limit, the listener claims a check. The lane is idle when no Builder or Qualifier runs or is
   queued here and no job waits to be claimed; else the hub gives only a check that is 6 hours old. A hub without the
   routes (404) is logged once and nothing runs.
2. **Facts, no model** (`opsctl/checks.py`). Is every PR merged or closed, is each merged commit in the version that runs
   (the updater's `installed.json`), what do `opsctl status` and `opsctl connections` report. Not live yet: released, asked
   again in an hour, for at most 24 hours; up to 3 jobs are looked at per poll. Only docs changed: `cannot_verify` with
   the reason "merged and live, nothing to run". The one check at a managed project's end is about the project's goal and
   the PRs of all its finished jobs (`checks.scope`).
3. **Run.** An aux run: no build slot, no lease on the job. It gets read-only clones of the versions that run, and the
   check's token in its env. It is killed after 60 minutes. The check is saved in state.json, so a restarted listener
   keeps the run. When it ends, its clones and its website copy are removed.
4. **Result.** `opsctl job check-result`, once. A run that ends without one is tried once more, then the hub settles the
   check as `cannot_verify`. A stop on the usage limit counts no try, and neither does a hub that could not be read:
   the check is asked again in an hour, for at most 24 hours.

| Outcome | Meaning | Needs |
|---|---|---|
| `confirmed` | the job is checked | every item passed with evidence, one end-to-end test, a tested version per repo, test data gone, every PR merged or closed, every merged PR live and readable (`check-result` refuses it otherwise), no fix job or to-do open |
| `problems` | something promised does not work | a fix job sent with `opsctl job check-fix`, or the open job that covers it |
| `waits_owner` | it needs a step only the owner can do | an open to-do (`opsctl job owner-step`) |
| `cannot_verify` | it could not be tested safely | the reason |

The hub refuses an outcome that lacks what it needs. A job is checked again only when its fix jobs end or the owner ticks a
to-do. At most 3 fix jobs per check and 2 fix rounds per job, then one owner to-do. A fix job gets no check of its own.

**Managed projects.** Their jobs get no check when they finish. The hub queues one when every section is finished, on the
section job that finished last (contract v3.116). Classic projects and jobs without a project are checked one by one.

**The website copy.** `opsctl job check-site start` runs a second container of the live website's exact image on a free
127.0.0.1 port: empty database, test user, scheduler off, no env file, no owner volume, and that commit's mock hub
(`opsctl/checksite.py`). The live website is never used for tests that write. `sweep` removes a copy that was left over.

**Owner steps.** Builders, Devops and the Taskmaster record a step only the owner can do with `opsctl job owner-step`; the
same title for the same job is one to-do. Text that looks like it holds a secret is refused, and so is text that sends the
owner to a terminal for a branch repair or a credential (below).

**The token guards against mistakes, not against a hostile process.** Only the holder of a check can record its result, and
only the Taskmaster's env gets the token. Another process of the same OS user can read state.json or claim a check itself.

**Project reads.** Only a check in a managed project reads the project in full (374 rows measured, about 8 a day), and at
its end each other finished job once (20 rows, about 40 a day: 5 jobs per claim). A project that is not live yet is
claimed once an hour, so one with 10 finished jobs reads at most 24 projects and 216 jobs in its 24 hours. The mode of an
active project is known from the project poll; when that is over 10 minutes old it is a board read, about 20 a day.
GitHub: a claim reads each PR of its scope once with `gh pr view`, about 50 a day for the checks at a project's end.

**Limits and off.** One Taskmaster per lane at a time and 24 runs per lane and UTC day. The hub setting `taskmaster_daily`
changes that; 0 turns it off, and waiting checks stay waiting. `opsctl taskmaster list` shows the lane's checks and
`opsctl taskmaster dry-run --job <id>` what would run; both only read.

## Owner actions on the site (hub contract v3.110)
Some blocked steps end on the website, without a terminal: a job's own branch goes back to a commit (one button), one
branch or backup tag is deleted (one button), and a device gets a credential it lacks (one form). A Builder or Devops asks with `opsctl job owner-action`, the job holds a
helpmee meanwhile, and the listener resumes it when the hub clears that. Agents still cannot force-push: the guard is
unchanged and has no override. An older hub, client or listener makes the step say "not available yet".

**Branch repair.** `owner-action branch-repair --repo --to --why` reads the tip and the commits that would go from GitHub
(`opsctl/branch_repair.py`), so the owner sees facts and not the agent's words. He approves exactly that tip and target on
the site; no `opsctl` or console command can. The hub then gives this device a `branch_repair` command, and the listener
starts a child without a model. The child asks the hub for the request and pushes nothing unless it is approved and running
for that very command, so starting it by hand moves nothing; a deny rule keeps agents from it too. In a temporary bare clone it reads everything again and stops when the tip moved, the
target is not a commit of the branch or is older than its start, the commits are not the ones shown, or a PR of the branch
was merged. It pushes once, one ref with a lease on the shown tip, and reads the branch back. The branch is always
`ops/<job id>`, built from the id, in one of the job's own repos. The commits that left stay readable on GitHub by their
sha, so a leaked secret must still be replaced.

**Deleting one ref (hub contract v3.111).** For a commit that must not stay public: a `deleted/` tag keeps it on GitHub, and
no agent may delete one. `owner-action ref-delete --repo --ref --commit --reason` asks for one `refs/heads/<branch>` or
`refs/tags/deleted/...` in one of the job's repos, never the default branch, `main`, `master` or another tag. The request
holds what GitHub says: the ref's object, its commit, how many commits the default branch lacks, the other refs that still
hold the commit (GitHub keeps `refs/pull/*`) and the branch's open PR, which the deletion closes. It never holds the
commit's message or files. The owner approves exactly that, once, on the site or by telling his lane console (hub v3.112):
`opsctl console ref-deletion list` and `approve <request> --ref --commit --words`, in an owner turn, with the words he typed
in that turn. The hub checks the turn, the words, the ref, the tip and the commit; opsctl's own checks only save a call. A
message the Concierge relays does not count, and declining or moving a branch back stays on the site. The same `branch_repair`
command and child carry it out (`opsctl/ref_delete.py`):
1. It reads the ref and the default branch from GitHub and stops when the ref is not at the approved object.
2. It writes a git bundle of the ref from a full clone to `<state dir>/ref-backups/` (0700, files 0600) and checks it: an
   empty repo must get the approved commit from it and pass `git fsck`.
3. It asks the hub once more whether the approval still runs, pushes the deletion of that one ref with a lease on the
   approved object, reads the ref back and reports the backup's path and sha256. Any failure before the push deletes
   nothing. The backup goes again only when no push went out or GitHub rejected it. After a push without a clear
   answer it stays, a later run looks again, and no later run removes it.

A run whose result the hub does not have leaves a `.run` file there. The listener starts it again when it starts itself
and with the next command it claims, for 7 days and never by a timer (each time 3 or 4 hub reads and one clone): a ref
that is gone with a good backup is a success, one without a backup a failure, and a request that has ended is never
pushed. `<state dir>/removed-commits` lists the commits of every deletion that came as far as its push. The cleaner and the sweep of every instance of this
OS user keep a branch that holds a listed commit and never tag it. Limits: that list and the backup are on this device
only, so another device with an old clone could push the commit again; the backup holds the private text, so nothing
copies it to the hub, a PR or an attachment, and nothing removes it after a deletion; GitHub may still show the commit
to anyone with its link, so a leaked secret must still be replaced.

**Credential.** For the website's access token (`planner-access`) and the key of an MCP server attached to this lane.
1. The owner presses the button on a connection row; the hub creates a `credential` command for that device.
2. The child (`opsctl credential-receive`) starts `ops-hub sealed-receive`, which makes a one-time ECDH P-256 key pair and
   keeps the private key in its memory. The child posts the public key; the hub takes it once per command.
3. The owner's browser encrypts the value to it (a new P-256 key, HKDF-SHA256, AES-256-GCM, bound to the command, the
   device and the connection name). Only the sealed text leaves the browser.
4. The hub holds the sealed text until the device takes it, once, and deletes it then, and on cancel, end and timeout (15
   minutes).
5. The child opens it through pipes, never an argument, an env, a file or a log, tries the value on its real target and
   stores it only when it works. It reports ok or a fixed reason without any part of the value.

Who can read the value: the owner's browser and that OS user's child process. It then rests in the user's keyring
(`planner-access`) or in the lane's `mcp.json`, 0600 (a server's key). `opsctl planner-token set` and `opsctl connections
key` still work on the PC.
Honest limits: agents run as the same OS user, so the deny rules, not the encryption, keep them from the keyring
and from a push by a program of their own. A website, hub or device identity in the wrong hands could swap the public key
or the page's code.

## Usage limit
A local usage reading (stream-json rate-limit events, statusline, `opsctl usage near`) or the hub's lane flag near
the limit stops Builder claims and resumes; the listener PUTs `near_limit` to the hub, which pauses every stage's
claims in the lane until it resets.

A run that stops on the limit itself is paused, never dead (hub contract v3.28). `usage.limit_hit` reads the run's
stream-json log: a last `rate_limit_event` with status `rejected` (its `resetsAt`), or a last error result or
Claude Code error message saying the limit was reached or hit ("Claude AI usage limit reached|<epoch>", "... limit
reached ∙ resets 3pm", "You've hit your limit · resets 3pm (Zone)"; the next such time, local or in the zone). No
reset time: one hour. Ordinary errors are not hits.
- Builder or Qualifier: the slot goes to state `usage` with `resume_at` = reset + 2 min. The listener records the
  hit (usage.json), PUTs `near_limit` with `hit: true` (the hub emails the owner once per lane per limit period,
  naming the lane), sets the job's usage flag ("Claude usage limit; resumes about <UTC>") and posts the progress
  note "<role> paused for the Claude usage limit; continues about <UTC>". The lease is renewed; `hold_dead` never
  applies, so attempts never grow. A usage slot holds its branch but takes no build room.
- Each poll, before queued starts and claims (and even near the threshold), every usage slot whose `resume_at`
  passed is relaunched by priority, then oldest first (a Builder needs build room), resuming the same session
  ("The Claude usage limit reset; continue exactly where you stopped."; the Qualifier starts fresh as always). The usage flag is
  cleared and "<role> resumed after the usage limit" posted. A new hit pauses it again.
- Steven, Devops and QA Kevin: a run that ends on a hit gives its try back. `listener.usage_until` (state.json) is
  set to the resume time; no aux run starts before it, then the usual triggers start it again (no HELPMEE).
- Watchdog: a usage slot or an active usage flag is never stalled, and while `usage_until` is ahead the pass flags
  nothing.
- Lane console: a turn whose claude stops on the limit pushes "Paused for the Claude usage limit; continues about
  <UTC>.", keeps its claim, token and session, and 2 min after the reset resumes the session ("The Claude usage
  limit reset; continue the owner's last request."). Nothing else is claimed meanwhile; a stop still ends it.
- An older hub without the usage flag kind (400/422) or `hit`: logged; the pause still works locally.

## Claude login
A run that ends on Claude Code's own error for a failed or expired login (`usage.login_hit`: the error code
`authentication_failed` or `login_expired`, or "Failed to authenticate"; never tool output or the agent's text) starts a
hold (`listener.login_hold` in state.json, kept over a restart; `opsctl/listen/login.py`).
- Nothing starts in the lane: no claim, held job, resume, restart, aux run, Taskmaster check or audit target. Running runs
  go on, restart requests stay queued. Lane console turns are not covered.
- A stopped Builder or Qualifier: its slot goes to state `login`, with the lease, branch and build-room rules of a `usage`
  slot. An aux run gets its try back; an audit target runs again without a counted try.
- The owner gets one HELPMEE per hold with the sign-in step, on the first stopped job (else on another job here); the
  other stopped jobs get a progress note. If the hub does not take it, the listener sends it again at the next poll.
- `claude auth status --json` runs as a detached child every 60 s during the hold (at most 1,440 a day), and at once when
  a sign-in from the site finished. Only the login state is read; its output, which names the account, is deleted. A
  probe over 60 s is killed. `connected` or `expiring` (`opsctl/connections.py`) ends the hold.
- Then the `login` slots go on by priority, oldest first, ahead of new work, in the same session (the Qualifier fresh). A
  Builder needs build room; a failed launch is tried again after 5 min.
- A login that fails again within 30 min only looks fine to the probe (say a refused `CLAUDE_CODE_OAUTH_TOKEN`): the next
  hold's first probe waits 15 min, twice as long for each repeat, at most 2 h, and an earlier HELPMEE still up is enough.
- The hub lets a device clear a HELPMEE only after the job changed state, so that flag may stay up after the sign-in. It
  holds nobody back (`listener.login_flag`); the listener clears it once the job moved on, and its other HELPMEEs on
  that job wait until then.
- Watchdog: flags nothing while a listener that is alive holds the lane.

## Run and usage reports (hub contract v3.18)

The controller reports each agent run's token counts and the PC's Claude usage windows to the hub, for its usage
view. Counts only: ids, role, times, outcome, the model name and numbers; never a prompt, transcript, result text,
path or secret (`opsctl/runs.py` builds the body from an allowlist).

- `POST /runs` through the outbox (an old hub's 404 is dropped there and blocks nothing). One row per run, keyed by
  the log's base name (`<epoch>-<seq>`; the console's logs are `console-<epoch>-<seq>`, so the two never clash): a
  start post at launch (no counts) and a final post when the run ends. The listener posts for qualifier, builder,
  steven and devops: at reap, when a slot is dropped (lease lost, job gone or done, dead too long) or restarted, for
  a slot or aux run that ended while the listener was down, and for an adopted aux run when it ends. The lane
  console posts role `console` at turn start and finish (and, after a runner restart, for the turn it found in its
  state file) with its own hub client, never with the turn token, keeps at most 20 unsent rows and drops a 4xx.
- Counting rule: a log can hold several result lines. `usage.*` tokens and `model_usage_since_last_result` costs
  are per result line and are summed. `total_cost_usd` and `modelUsage` are session-cumulative and carry into a
  resumed session's log, so they are never summed (a result line without `model_usage_since_last_result` falls back
  to the difference of its `total_cost_usd` from the previous line's). The whole log is read, not just its tail.
- No backfill: old logs carry no role or job, so only runs from now on are counted. A run with no result line
  counts zero tokens and is shown killed or unknown. A run whose final post never came (the listener itself
  crashed and the PC went quiet) is shown unknown by the hub once the device's heartbeat is 10 minutes old.
- `PUT /usage/windows`: `_check_usage` sends the newer of the stream and statusline readings (five_hour, seven_day:
  pct, resets_at, status) when it changed and every 5 minutes anyway; the hub keeps the newest `observed_at`. A
  failure or an old hub's 404 is logged and changes nothing else; the near-limit flag logic is untouched.

## Audit cycle (hub contract v3.42)
Two auditors, `agents/agent-audit.md` (the setup's agent files, kits and skills) and `agents/hub-audit.md` (the
opsctl modules and the ops-hub routes and loops; never UI), run as the `auditor` role. Only a hub-lane listener
claims audit jobs (`POST /queue/claim {stage:"audit"}`), one per device, outside the slots: it counts toward
neither `max_builds` nor the Qualifier limit (`opsctl/listen/audit.py`).
- **Workspace:** fresh `--depth 1` clones of the job's repos in `<state dir>/audit/<job id>`; no branch, nothing
  pushed, removed when the job ends. The auditor's deny list blocks Edit, Write, push and merge.
- **Targets** (`opsctl/audit.py`): agent-audit: `agents/*.md`, each `plugins/<kit>` without its skills, each kit
  skill and each `skills/<name>`. hub-audit: opsctl module groups (listener, cli, hub-client, ...), the other
  opsctl modules, each ops-hub route file and the ops-hub loops. Sorted; the files of one target are cut at 150k
  characters and the prompt says so.
- **One fresh session per target**, never `--resume`: the prompt holds the target's files, its usage rows (`GET
  /admin/usage?by=agent` for agent-audit, `by=repo` for hub-audit) and its memory (`GET /admin/findings?target=&auditor=`:
  findings with their fix job and `after_fix`, target notes), all in `<<<data:...>>>` blocks. The target comes from
  `OPSCTL_AUDIT_TARGET` and the auditor from the job, never from flags.
- **Commands** (role `auditor`): `opsctl job finding --proof-file <file>` (the finding's claim proof, refused
  without one; 409 duplicate prints `duplicate: skipped`, exit 0; a fix for an unproven finding is refused),
  `opsctl job spawn-fix` (the auditor writes the fix job's handoff and picks Builder, tier and mode; the job starts
  approved), `opsctl job target-note --outcome fixed|nothing` (ends the target; the outcome goes to
  `OPSCTL_AUDIT_OUTCOME`).
- **Outcome:** a session that ends without a target note runs once more in a new session, then the target counts
  `failed`. The job ends `done` with one `<target>: <outcome>` line per target.
- **hub-improver** (`agents/hub-improver.md`): one target, `system`, the whole hub process as one pipeline. Its
  prompt holds its notes `docs/hub-improver/system.md`, a generated agent map (one line per `agents/*.md`: name,
  model, tools, who starts it), the listener and hub-loop file paths, the checklist's reference sources, the design
  doc, the handoff template and usage by agent. It shares `agent-improver-research` (at most 4 briefs), files at most
  8 findings with proof, never runs spawn-fix, and ends with `opsctl job propose-project`: one hub-lane project
  whose proposal is its findings document. The owner approves it in chat through the project flow, and each
  approved recommendation runs as its own section job. Seeded disabled and monthly; it has no self-test.
- **Stops:** before each target the listener reads `GET /admin/auditors`; the kill switch or a disabled auditor ends
  the job `done` with the outcomes so far, as does a pending update (it waits for building jobs). A hub that
  refuses a read (401, 403, 404) fails the job; other errors are tried again next poll. The usage hold (or a session stopped on the limit) pauses the cycle with
  the lease kept and the usage flag set; after it the same target runs in a new session. The cycle is saved in
  state.json (`listener.audit`), so a restarted listener resumes at the saved target.

## Follow-up issues
A proven finding that a job, reviewer or audit does not fix becomes a GitHub issue in the repo it concerns, so another
agent can fix it later (job ebb974d3). No agent picks these issues up by itself.
- **Command:** `opsctl job followup` (roles builder, qa-kevin and auditor; `opsctl/followup.py`). The proof file has
  the same rules as `opsctl job finding`. The repo must be one of the job's repos, or on the hub lane a hub repo.
- **One issue per finding:** the label is `agent-finding` and the body holds the finding's fingerprint in a hidden
  marker line. The command lists the labelled issues and compares markers, without GitHub text search. An open issue,
  or one closed as "not planned", is reused (`exists: <url>`); one closed as completed is filed again.
- **Private route:** a `security` finding in a repo that is not private becomes a draft security advisory, never an
  issue. Its severity is a placeholder. The PR says only that a finding was filed privately; the hub
  job, which is private, gets the link.
- **Cleaning:** before anything is sent, the command takes out tokens, secrets, email and IP addresses, home folders
  and host names. Nobody is @mentioned. An issue names `--pr` only when it is the PR's own repo. Without a readable
  https hub url the command refuses, because it cannot tell the hub's host name. Cleaning works by patterns, so agents
  still keep private data out of the text.
- **When GitHub refuses** (issues off, no right to label, unknown visibility, advisories off, an API error): nothing is
  published, the finding is recorded on the hub job and the command says why.
- **Who files:** Builders and the kit loop (the PR lists the links), QA Kevin for what he does not block on, and the
  auditors for a finding that gets no fix job. An audit self-test writes a local file instead.
- **Cost:** a few GitHub API calls per finding; no loop, poll or cron.

## Lane console
One short-lived owner session per lane, the lane console (hub contract v3.16 and v3.22, `agents/lane-console.md`).
The owner talks to it from the hub's work screen; the hub also wakes it with event batches when a job of the lane
needs a judgment (v3.22: `awaiting_approval`, a `needs_answers` question, `helpmee`, `failed`, `dead` within about
2 min; other job events batched for 15 min; device `devops`/`stalled`/`question` flags never). It has the full job board of its lane and every tool as the lane's OS user (no
sudo, no deny list).
  The console never runs `git push`, `gh pr create` or commits in the owner's repos: a repo change is a job
  (`opsctl console create` + `submit`) for a Qualifier and a Builder. The rule is prompt-only, not enforced in code.
- Runner: `opsctl/console.py`, a thread of the listener (`opsctl listen`) with its own hub client, so the 30 s job
  poll never delays it. It reads `GET /console/pending` every 2 s for 5 minutes after the listener starts, after a pending turn and after a turn ends, and every 60 s when nothing happened (Workers Free allows 100k hub requests a day, and two listeners at 2 s were about 86k; hub v3.43 cut D1 reads further); when work is due it claims the turn and
  runs `claude -p --agent lane-console --permission-mode bypassPermissions --output-format stream-json --verbose`,
  `--resume <session>` when the hub has a session whose transcript exists, else `--session-id <new>` (posted to
  `/console/state` at once). cwd is the lane user's home, never the kit root; the prompt goes on stdin, with hub
  event bodies in a data block.
- Drive (v3.25): `opsctl console create --drive plan|auto` and `opsctl console drive <id> plan|auto` (owner turns
  only; the hub refuses them, and approving or answering for a PLAN job, in an event turn). Event turns approve an
  AUTO handoff that matches the task and never act for a PLAN job.
- Event turns never answer a question, for any drive: the answer would be stored as `console:<lane>` and read as the
  owner's. The listener sets `OPS_CONSOLE_TURN` (`event` or `owner`) from the claim's kind, and `opsctl console answer`
  refuses in an `event` turn. The check is in opsctl, not the hub, which stores a Concierge-relayed owner message as
  an event turn; a process that unsets the variable or calls the hub itself is not stopped.
- Wake rules: on an event claim the listener reads `GET /console/jobs` once. An event starts a model run only when
  its job has `created_by` `console:<lane>` (or `created_by` `service:hub` with `project_role` `section`: a project
  section the hub created in the lane), `drive` auto and a current state of draft, qualifying, needs_answers or
  awaiting_approval. The event turn approves a section handoff that matches its section like any AUTO job, and the
  hub starts the next ready section once none is active. Any other event gets a one-line `status` notice in the chat written by the listener (no usage;
  at most 20 per claim, then "and N more") and is dropped: it is not carried into the next owner turn. A flag reason in a
  notice is cut at 400 characters (other fields at 60). A claim with
  nothing left ends `done` without starting claude; a `jobs` failure makes every event notice-only.
- Event turns (no owner message) run `--agent lane-console-events --model sonnet` (`EVENT_MODEL`, one constant
  plus the agent's frontmatter) in a fresh `--session-id` that is never resumed and never sent to `/console/state`
  or `/console/finish`, so the owner's session stays as it was. They report in one or two lines.
- Owner session reset: `$STATE/console-session.json` (local, 0600) keeps the owner `sid`, `last_at` (end of the
  last owner turn), `context` (input + cache tokens of that turn's last main assistant line, not the result line's
  sums) and `recent` (the last 5 owner texts with final replies, and event reports, 500 chars each). An owner turn
  starts a new session when the hub's session is not the recorded one, after 5 idle minutes (`IDLE_RESET`), or past
  80k context (`CONTEXT_CAP`). It first posts `/console/archive` (reason `idle` or `context`; an old hub's 404 is
  logged and the reset goes on), then puts a carry-over note (recent entries plus the lane's `needs_answers`,
  `awaiting_approval` and `helpmee` jobs: ids, titles, states; at most 2000 chars) at the top of the prompt in a
  `<<<data:summary>>>` block. Only the owner's text and the console's final replies leave the PC this way, never tool
  input or output, paths or the token. `opsctl console history [<id>]` reads the archives back on request.
- The console is a dispatcher: heavy reading goes to `Explore` or `kit-code:runner` subagents and only their
  conclusions enter its context.
- Output: claude's stream-json goes to `$STATE/logs/<n>.json`, which the runner tails (`opsctl/console_stream.py`)
  and appends at most once a second as `text` and `status` entries, with ids `<turn id>:<n>` so a retried batch is
  stored once. Tool calls are never sent as entries; the running tool's name (no input) is the status line. The
  Qualifier chat of a PLAN job streams the same way.
- Terminals (hub contract v3.59): a lane has up to 3 open terminals (tabs on the work page). Terminal 1 is the
  original console and the only one with event messages and event turns. Each terminal has its own chat, turn, owner
  session record, idle and context resets and carry-over note: terminal 1 keeps `console.json` and
  `console-session.json`, terminal n >= 2 uses `console-<n>.json` and `console-session-<n>.json`. One
  `GET /console/pending` per poll lists every open terminal; each due terminal claims with `{"terminal": n}` and runs
  its own claude process, so terminals run at the same time. A terminal closed on the hub is dropped (its session
  file removed) once it has no turn. `opsctl console history` shows each archive's terminal.
- Project consoles (hub contract v3.76): a terminal tied to one project (`project_id`), opened from the project's
  page and outside the 3-terminal cap. Pending lists it with its `project_id` only while it is busy (an owner message
  waits or a turn runs), and its claim names the project, so the listener runs `--agent project-console`
  (`agents/project-console.md`) with the project id and title in the prompt. It gets no event turns. Its turns act
  as `console:<lane>` but only on that project: jobs it creates land in it, other jobs and schedules are 403
  `wrong_project`. `opsctl console project show` (the project in a data block), `project note`, and `project
  schedule|schedules|unschedule` are its own commands. An idle project terminal the hub stops listing is dropped
  but keeps its session file, so its next turn still gets the carry-over note.
- Concierge console (hub contract v3.92): the owner's console above the lanes. Only the hub lane's instance runs it:
  the same `GET /console/pending` read lists it in `concierge`, it claims with `{"console": "concierge"}` and runs
  `--agent concierge-console` (`agents/concierge-console.md`, the lane console's launch denies) beside the lane's own
  terminals, so it can wait for a reply of the hub lane console. Its files are `console-concierge.json` and
  `console-session-concierge.json`; its carry-over note has no open jobs. Its commands are `opsctl concierge`
  (`opsctl/concierge_cli.py`): `route` splits a request into parts with their lane, the board commands take `--lane`,
  and `relay --wait` sends a message to a lane console and polls every 5 s for its reply, under 10 minutes.
- One turn at a time per terminal: nothing is claimed in a terminal while its turn runs; owner messages sent
  meanwhile wait in the hub for its next turn. Stop (from pending or any turn reply) kills the process group, TERM then KILL after 10 s, and finishes
  `stopped`. The token is renewed every 10 min; a turn longer than 5.5 h is killed and finishes `error`. A 401
  `bad_turn_token` mid-turn means the hub ended the turn: the process is killed and nothing more is sent.
- Token: the hub issues one per turn. It reaches only the console process, as `OPS_CONSOLE_TOKEN` in its env: not
  argv, stdin, the state file, Builders or other agents. Its text is replaced in the entries sent to the hub.
  `opsctl console ...` (`opsctl/console_cli.py`) sends it as `X-Console-Token`: the ops-hub CLI cannot add a header,
  so `opsctl/console_hub.py` lets `ops-hub call --print` sign the request and sends it itself (no redirects, no
  proxy). Honest limit (contract): another process of the same OS user could read a live token or the device key.
- Restart: a listener restart (KillMode=process) leaves a running console. `$STATE/console.json` (pid and session
  id, no token; `console-<n>.json` per terminal n >= 2) lets the new runner kill it (KILL after 10 s) before it claims once at once: the hub ends the old
  turn with a system note and hands back the session to resume, so the conversation continues. The messages of the
  cut turn are not handed out again.
- Event-only turns wait while usage is near the limit; owner turns still run.

## UI reference library
`opsctl ui-lib` (opsctl/uilib) helps UI agents learn from good sites. The entries are in git
(`skills/ui-stages/library/*.jsonl`, format in `FORMAT.md` there): our own words, numbers and links only. The repo is
public, so third-party screenshots and outlines, and everything about the owner's own sites, stay on the PC in one of
two roots, read in this order:
- shared, `/srv/ui-library`: third-party captures, readable by every OS user, written by `agent`. The owner creates it
  once (docs/owner-steps.md). While it is missing, captures go to the private root and other users get entries
  without images.
- private, `~/.local/share/ui-library` (0700): captures of this user, and `recent.json`, what was shown or picked
  lately, which search ranks lower for a while.

The owner's sites (`add-own`) are kept per lane under `own/<lane>/`. A work-lane site is seen by the work lane only.
Captures of both roots together stop at 3 GB, and at 15 GB of free disk.

`capture` runs `skills/ui-stages/tools/capture.mjs` in a throwaway Chrome, one page at a time, only when someone runs
it (no timer, no poll). Every connection goes through a proxy on this machine that resolves the name, refuses local
and private addresses and connects to the address it checked, so a page cannot reach the PC or the network behind it.
It obeys robots.txt, also where that names Claude, and records a login or bot check as `blocked`. The outline keeps
sizes, counts, colors and font names, never page text. A page that failed twice is skipped until `--retry`.

`sheet` writes `contact-sheet.html` in the root that captures go to: every entry with its images, notes and swatches, to
look through in a browser. It has no script and loads only local images. The owner's own sites are left out, because
every OS user can read the shared root. Which list sites may be read is in docs/ui-library-sources.md.

The seed test (`tests/test_ui_library_seed.py`) holds the owner's minimum counts per kind, page type, mode and style, so
removing entries below them fails CI. A site that changed or closed is replaced, not only deleted.

**The direction step** (`skills/ui-stages/direction.md`) turns the library into one written look before a new page or a
redesign. The Qualifier or Project-Planner (or a stage agent that finds no pick) searches each kind, opens at most 8
images and writes `direction.md`: a layout, navigation, colors, components and motion, each with what is taken and why.
`opsctl ui-lib check-direction` refuses unknown ids, layout, navigation and colors that share a site, and one of those
that another project picked in the last 90 days. The owner picks between two or three rendered previews
(`opsctl job direction`); no Figma. The pick travels as `Picked direction:` and lands in `design/direction.md`, where
each stage reads its own rows and ui-qa compares the result. `ui_tokens.py` takes its colors and typefaces as `palette`
and `fonts`. Limits: `recent.json` is per OS user, so reuse between lanes is not seen; without `/srv/ui-library` the
other users capture their short list or use the notes. The lane console runs `add-own` only when the owner says in his
own turn that he likes a finished site. `docs/ui-direction-proof` compares pages made with and without the step.

## Lane browser
Devops' last resort before the owner: a web step with no CLI or API, in the Chrome profile the owner named for the lane.
- Config (`opsctl/browser.py`): `browser.json` (0600) next to the instance's `settings.json`, written only by the owner's
  `opsctl browser setup`, `opsctl browser allow` and `opsctl browser off`. One data dir serves one lane (real paths, all
  instances of the user). No file, or one that cannot be trusted: no browser.
- Session (`opsctl/browser_session.py`): `opsctl job browser open` starts one holder process with its own windowless Chrome
  over `--remote-debugging-pipe` (no port), under a lock on the data dir, and never while another Chrome has the
  profile. Requests go only to the allowed hosts and the fixed asset hosts (GET), judged in the browser for every
  frame, popup, worker and redirect. The session ends after 10 idle minutes, 30 in all, or with the Devops run.
- Gate (`opsctl/browser_gate.py`): a sign-in, code, passkey or CAPTCHA element ends the session and asks the owner. Any
  request but GET and HEAD is held unless he answered `yes` to a question that names that page, button, form and
  request (a digest covers the full addresses, the visible form and the body that is really sent, except values a page
  makes anew each time, which the question names); what the body holds is shown whole, only token-like text
  as `[hidden]`; one with a secret or key, or that cannot be read or is too long for one question (4000 characters), is
  never sent. Address parameters show by name only. The yes works once within 24 hours. Only his own answers count
  (`agents.is_owner`). The one exception: authorizing an already authorized GitHub OAuth app whose page lists nothing.
  A hub that refuses the question gets a `helpmee` flag; clearing it means "signed in", never yes.
- Listener: while such a question or flag is open it does not start Devops and counts no try; the answer starts him once.
- Hidden: inputs and token-like text are masked in screenshots and text; `save-token` moves a new token from the page to
  the lane's secrets file and prints only its name. Each action is logged on the job before it happens.
- Honest limits: the role check (Devops only) and the deny rules for `browser.json`, the profile dir and the owner's
  commands are guard rails: agents of one OS user share that user's file access, so a hostile process of that user could
  read the profile or point opsctl at another config. A holder killed with SIGKILL leaves its Chrome to exit without the
  gate, so a write the page kept for its last moment could go out.
- Budget: no poll. One hub read per write a click makes, one per question and one log line per action; the listener uses
  the job it already reads.

## Lanes
Each device has one lane in its settings and is registered to that lane on the hub. The listener refuses to start
without a lane, never launches for another lane's job, and stops claiming on a mismatch.

A device is one OS user on one PC, named `<user>@<host>`: two users on one PC are two devices, each with its own
lane, device key (that user's keychain), Claude and GitHub logins, settings, secrets file, state, worktrees, Claude
session store and systemd --user units. Nothing is shared between users and nothing is system-wide except linger.
`opsctl setup` (install.sh) sets up one user; the hub needs no change.

## Cleaner
Daily: ops/ and job branches merged, done or stale (14 days) go, each side judged by its own tip; a tip that is not
merged is tagged `deleted/<branch>/<date>` on origin first, but never when it holds a commit an approved deletion
removed: that branch stays. A building job, or one held by a slot or aux agent of
this device, keeps its branch and worktree; the rest is cleaned in the same run (only an unreachable hub skips the
run). A clone whose repo lock (`.wt/.locks/<repo>`) stays busy is skipped. Clones opsctl uses for jobs carry
`opsctl.managed`; an unmarked `<work_root>/<repo>` holding worktrees under `<work_root>/.wt/<repo>` is marked and
cleaned (its checked-out branch and working files never change). Claude session folders of gone
`<work_root>/.wt/<repo>/<id>` worktrees go after 7 days untouched; owner sessions outside `.wt` stay. A `.wt/<repo>`
without a clone is logged as orphan and left.
Dirty worktrees, failed tags and anything else it cannot remove go to the board as a draft job with the devops flag.

## Sweep
`opsctl sweep` (opsctl/sweep.py, no model) is the advanced cleaner next to the quick daily `opsctl clean`. The hub's
lane-sweep auditor sends each device a `sweep` command daily, and early when a heartbeat shows `disk_free_gb < 15` or
`swap_pct > 50` (ops-hub `earlySweeps`, contract v3.42). The listener writes `<state dir>/sweep/pending.json`
`{command_id, claimed_at}` and starts `opsctl-sweep.service` (`opsctl-sweep@<instance>.service` for a named
instance) with `--no-block`; a running sweep does not hold Builder claims. The sweep answers the command by posting
its report with that `command_id` to `POST /admin/sweeps`, then removes the file. One sweep at a time (a flock on
`<state dir>/sweep/.lock`; a second run says busy and exits 0).

Every run plans first and writes the plan to `<state dir>/sweep/plan-<UTC stamp>.json` (the last 10 are kept); a
dry run stops there. The live set is the hub's open jobs plus the listener's slots, aux agents and audit job, with
their pids; when the hub cannot answer nothing is removed or stopped. Before each kind the live set is read again;
a local kind is also planned again and only items still in that fresh plan are acted on, while a GitHub item is
dropped when its job is live again. A path counts only when it
resolves (realpath, no symlink followed) inside this instance's work root, legacy root or state dir (plus
`~/.claude/projects` for sessions and `$TMPDIR` for tmp) and not inside the other instance's work root or state dir.

| Kind | What goes | Age |
|---|---|---|
| qualify | `<state dir>/qualify/<id>` and `<state dir>/taskmaster/<id>` of a job not live | 2 days |
| tmp | `<state dir>/tmp/*` (a job's TMPDIR is its id's first 8 characters); this user's `$TMPDIR/{opsctl-,claude-,playwright}*` (not `claude-<uid>`, not a live id) | job folders 2 h, else 1 day |
| wt | `.wt/<repo>` with no clone; `.wt/<repo>/<id>` not in `git worktree list`, job not live (repo lock held) | - |
| session | `~/.claude/projects/<name>` of a gone `.wt/<repo>/<id>` or `qualify/<id>`, job not live | 7 days |
| run, artifact, cache | completed Actions runs (each workflow's newest kept), artifacts, caches (last use) in the hub repos, via gh | 30, 7, 7 days |
| branch | a hub repo's `ops/<id>` or job branch of a done, failed or dead job, not live, no open PR (tagged `deleted/...` first unless done) | - |
| proc | processes of this user with cwd in a job folder of a job not live; orphan (parent 1 or user systemd) claude, node, dev servers and headless browsers with cwd under `.wt` or the state dir (not a clone: may be the owner's). Never the sweep and its ancestors, opsctl, a live agent pid or its children, a process whose or whose ancestor's cwd is a live job's folder, or one whose cwd is elsewhere (the owner's apps). SIGTERM, SIGKILL after 10 s | - |
| tmux | tmux sessions whose pane path is in a job folder of a job not live | - |
| site | website copies (docker containers) of a check whose job is not live | - |

Only reported, never removed: hub-repo workflows with no run in 90 days (posted as `unused_workflow` findings of
auditor `lane-sweep` from a hub-lane device, since `/admin/findings` is admin-only), unit files in
`~/.config/systemd/user` that are not `opsctl-*` or `ops-pc-*`, and `~/.cache/*` or `~/.npm` folders over 1 GB.
The report is `{command_id?, dry_run, freed_count, freed_mb, mem_before, mem_after, swap_before, swap_after,
details}` with memory and swap in percent and `details` = `{planned (first 200), planned_count, skipped, failed,
reported: {unknown_units, large_caches, workflows}, units: "pct"}`.

## Claude settings
The `claude-settings` setup step merges the standard into each lane user's `~/.claude/settings.json`, on first setup
and again on every update pass (which runs `setup --no-pull`): `advisorModel` is removed, `env.CLAUDE_CODE_DISABLE_ADVISOR_TOOL`
is `"1"`, and `modelSettings.<model>.autoCompactWindow` is `250000` for `claude-opus-5-6`, `claude-sonnet-5-6`,
`claude-opus-5-5`, `claude-sonnet-5-5` and `claude-haiku-5-5` (all have 1M-token windows). Every other key is kept; a file that is not valid JSON, or whose
`env` or `modelSettings` is not an object, is left alone with a `next:` line. No secret file is read or written.

## Updates
Hourly, on a retry, by hand or on a hub "update" command, once no agent is starting on this device: every repo
is pulled with `--ff-only` (dirty or off-branch repos are skipped), installers re-run for the repos not yet installed at HEAD, the
services restart and are health-checked, and a failed check rolls that repo back. No model runs; failures go to the
board as one devops-flagged draft job per failing item, closed by the next pass that no longer fails it (for the owner: Devops never discards, stashes or
switches local changes). After a merge, once no agent is starting here, the listener starts one pass scoped to the merged job's
repos (`trigger: "merge"`) and the result goes to the job as progress. On the owner's personal device, the opt-in
setting `hub_deploy` also deploys the ops-hub worker when its checkout moved or the last deploy failed (D1 backup first,
then migrations, deploy and `/health`). The pass and the hub's command routes: [update.md](update.md).
