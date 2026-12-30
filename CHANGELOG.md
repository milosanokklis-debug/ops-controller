# Changelog

## Unreleased
- Only the project manager (PM) raises something to you, on every AI-managed project and standing board that has one. What
  a Builder, BigBossSteven, Devops, the listener, a lane console's event turn or the hub would have sent you now goes to
  the PM. It settles what it may and sends you the rest in one message: what is needed, why, what was tried and what it
  recommends. What only you decide (money, deleting data, secrets, logins, a new repo, a changed goal, art direction) still
  always reaches you, with the same buttons. When the PM cannot run you get one notice per board with what waits, and
  nothing is lost. Boards without a PM work as before. `opsctl pm escalate` now needs `--why`, `--tried` and `--recommend`.
  Needs hub v3.122; with an older hub, what it cannot hold for the PM goes to you as before (job aa34a934).
- A screenshot, render or capture run always ends by itself. A page that keeps the browser busy used to hang it for days.
  Every browser call now has 60 s. `shoot.mjs` and `render.mjs` also end after 120 s plus twice their planned waiting
  (`--timeout <seconds>` changes it). At a limit the tool fails and closes its Chrome (job fc49e3f2).
- A run reports only its own cost. A run without a result line reports none (it was 0), and a resumed session whose first
  result has only the session's total reports none instead of counting the earlier runs again. The listener and the
  consoles keep over a restart whether a run was resumed. The cost in the evidence of a slow or repeating job is the hub's
  number, unrounded, and names the runs without a cost (hub v3.120; an older hub sends no count) (job 538b9154).
- Every AI-managed project starts in PLAN drive. There a Job-planner's `Does not fit:` and `More jobs:` questions now reach
  the project's PM first. It can answer, move or cancel the job, or start a new one, which then waits for the owner's
  approval. What the PM leaves stays the owner's, and so does every other question of a PLAN job. Until now these
  two reached the PM only in AUTO. Needs hub v3.117; with an older hub they stay the owner's (job 6f312a72).
- While a Builder waits for your answer, the listener leaves its draft PRs alone: no Devops run for a red or
  conflicting draft, and no Builder resume while a draft is open. A finished PR left as a draft now waits for the answer
  (job 0cb38920).
- The owner's rights of a project manager run (reply, cancel a person's job, a priority or new job without asking, the
  owner's memory items) come from the listener's own record of the run it started, matched to the live process, and no
  longer from the environment. The PM's Bash is denied that record and direct hub calls. What is left: `docs/design.md`
  (job cb0e3f73).
- CI runs once a PR is ready, and again only after a new push. `opsctl job pr-ready` marks a finished PR ready in a repo
  whose `greenlight.yml` waits for that; a critical or QA Kevin PR may then be ready before its gate, never with
  auto-merge armed. A PR is green only when every required check succeeded on its last commit: a missing, skipped or
  outdated `verify` never counts. Repos that test drafts work as before (job 175f4879).
- In an AI-managed project QA Kevin reviews only risky PRs, in every lane, also where `qa_kevin` is off: critical jobs, a
  handoff line `Risky: yes (<why>)`, and PRs that change sign-in, secrets, data, migrations, money or CI files.
  `opsctl job done` names the reason, and merges the harmless ones. Other jobs keep today's rule (job 175f4879).
- The Taskmaster checks an AI-managed project once, when all its sections are finished: the project's goal, across the PRs
  of all its finished jobs. Other jobs are still checked one by one. Needs hub v3.116; with an older hub each job of the
  project is checked as before (job 175f4879).
- In an AI-managed project Devops can unblock work with a fast fix: `opsctl job fast-fix open` opens a small PR (at most 5
  files and 50 changed lines, no migration, secret, sign-in or CI file) that the listener merges as soon as CI is green. A
  second PR then makes it permanent (`fast-fix permanent`, or a job's PR with `opsctl pm fast-fix-link`), or a revert PR
  undoes it (`fast-fix undo`). The hub keeps the record; the PM hears of a fast fix that stays stuck, and a project cannot
  finish with an open one. A fix that is not allowed becomes a normal job. Devops of these projects starts as plain Claude
  Code and reads `opsctl docs devops`. Classic projects and standing boards work as before. Needs hub v3.115 (job
  d761d7cf).
- The owner can talk to the project manager of any AI-managed project or standing board. It answers each message with a
  reply (`opsctl pm reply`), and can change a priority, start up to 5 jobs per message or stop a job because the owner
  asked. Decisions, preferences and open points are kept (`opsctl pm remember`, `forget`) and are in the prompt of every
  later run on that board; a chat run also sees what the earlier runs did. A new goal or limit is only proposed: the owner
  saves it. A run started by anything else cannot reply and cancels only a job that the plan or a PM started, never one
  the owner asked for; all other limits hold as before. A message to a project that is planning, paused or done now starts
  a run too (#701), and a board without jobs gets one fixed reply. Needs hub v3.113; without it runs start as before,
  without memory (job 7f22144a).
- An AI-managed project is planned for one approval: its planner stores the goal, the plan with its first jobs, the PM limits
  and the expected cost, shows all four together, and Start project approves them. Each job of the project then goes to a
  Job-planner, which checks that it helps the goal before it writes the handoff. A job that does not fit, or a goal that
  needs more jobs, becomes a question to the PM, which can now move a job to another board or cancel one that the plan or a
  PM started (`opsctl pm move|cancel`); a job a person wrote stays the owner's to cancel. Classic projects and standing
  boards keep their Qualifier and planner (job 1884218d).
- The Builder of an AI-managed project works within limits that code holds. It opens its PR with the new
  `opsctl job pr-open`, one per repo and job; a second one is refused there and at review, qa-request and done. A job may
  run 300 `gh` commands, 5 CI starts and 10 remote D1 commands; the next is refused with a message, and the project's
  manager can raise a limit with `opsctl project resource-limit`. When the system kills such a Builder, the job says that
  it was likely over its memory limit. Classic projects work as before (job 095e8d93).
- The credential form works again. Devices stayed on ops-hub client 0.4.1, which has no `sealed-receive`; the normal
  update pass now installs 0.61.0. The note says the client updates itself only when opsctl will replace it (job
  ea9ed263).
- The owner can approve the deletion of one branch or `deleted/` backup tag on the website, for a commit that must not
  stay public. Builders and Devops ask with `opsctl job owner-action ref-delete`; no command approves it. The device makes
  and checks a private backup (`ref-backups/` in its state folder), deletes exactly that ref with a lease, and the cleaner
  and the sweep never push the removed commits again. Agents still cannot delete such a ref. Needs hub v3.111 (job
  fc922a74).
- Two steps that sent the owner to a terminal now end on the website: moving a job's own branch back to a commit, and
  giving a device a missing credential. Builders and Devops ask with `opsctl job owner-action branch-repair|credential`.
  The device checks the branch again before one push with a lease; a credential is encrypted in the owner's browser, tried
  on the device and stored only when it works. `opsctl connections` shows the website's token as `planner-access`. An owner
  step or helpmee that names the old commands or a git force-push is refused and names the action. Agents still cannot
  force-push. Needs hub v3.110 (job 3f69c741).
- Every AI-managed project and every standing board (jobs without a project) has its own project manager. It starts on an
  event: a Builder's question, a failed or dead job, red CI the Builder could not fix, a stalled or devops flag, the
  owner's message, in a project also a HELPMEE, QA Kevin's findings and the project checks. It settles the event with
  `opsctl pm` within the limits, writes what it did and why in the board's log, and asks the owner for the rest with one
  HELPMEE. BigBossSteven and Devops get only what it leaves. At most 20 runs per board a day, and two per problem. Classic
  projects work as before. `standing_board_pm: false` in the PC's settings gives standing boards the old path; with a hub
  before v3.109 they keep it by themselves (job a7b8b8fb).
- Classic jobs built by `ops-builder` start as plain Claude Code with a short task and their own permissions
  (`opsctl/roles.json`), and read the Builder's procedures with the new `opsctl docs builder`. 232 words at launch
  instead of 5,188, though the first turn is about 4,300 tokens larger because it lists the account's connectors. Every
  other agent starts as before. To undo it, set that entry's `modes` to `[]`. `scripts/replay_job.py` builds a past job
  again away from the real hub and GitHub (job c04322e9).
- The project manager hears when a job runs far beyond similar jobs (build time, CI runs, retries) or fails twice the same
  way. It settles a cause inside the project, and files one proposal per cause for the rest with `opsctl pm propose`: the
  numbers and the expected saving come from the listener. The manager of `agent-improvement` or `hub-fixes` decides it with
  `opsctl pm decide`; a proposal starts no job by itself. Classic projects get no such signal. Needs hub v3.114; with an
  older hub it stays off (job 53337a1c).
- The project manager of an AI-managed project works within limits the owner approves. The planner drafts them from the
  lane's context files, in its own words (`opsctl project put-limits`), shows them in the chat, and Start project approves
  them. By default money, deleting data, secrets, publishing, a new goal and other repos need the owner; the rest is
  allowed. Above a limit opsctl does nothing but raise one HELPMEE that names the action and the limit. A classic
  project's manager works as before. Drafting needs hub v3.108; without it the defaults apply (job 3cfa49cc).
- When a PC's Claude login expires, the owner gets one HELPMEE with the sign-in step. The listener starts nothing and uses
  up no retries until the login works, then continues the stopped runs in their sessions by itself. Each run failed on its
  own before, its job was retried until it was dead, and Devops was started on the same broken login (job 54e8e0a2).
- Agents get a map of the code in ops-hub, ops-controller and personal-planner: who calls a function, what a change
  reaches, how two parts connect. Setup installs CodeGraph 1.6.7 (free, local, no telemetry) in place of graphify. The map
  is built when a Builder's worktree is prepared and refreshed after the update pass moves a hub checkout; a failure
  never fails the job or the pass. `scripts/codemap_bench.py` reruns the comparison behind the choice, reported in
  `docs/codemap-comparison.md`: no map, graphify and CodeGraph each answered every question, and CodeGraph used 4% fewer
  tokens than no map, which can be chance. A graphify installed before stays until you run `uv tool uninstall graphifyy`. Kit 0.25.0 (job cfa01c7d).
- A Builder that lacks an MCP server asks for it, and Devops attaches it to that lane only: `opsctl job connection
  attach|remove|list`, or `opsctl console connections attach|remove` in an owner turn. The owner signs in on the site's
  Connections page (or types a key with `opsctl connections key`), and the job goes on with the server's tools. A new
  server needed a shell on the PC before, and every lane and role of the user got it. Without an attached server nothing
  changes. The sign-in needs hub v3.107 (job ccfd353f).
- A kit MCP server that a session leaves out (`OPS_MCP_SERVERS`) now serves no tools instead of exiting. Claude Code
  cached the exit as a failed connection, so for 15 minutes other sessions of the same user skipped Semgrep, context7 or
  the browser tools they needed. Kit 0.24.4.
- The Builder of an AI-managed project runs as plain Claude Code: no agent file and no forced skills, a task of at most
  150 words and its own permissions, both from one role table, `opsctl/roles.json`. Pushes to main, force pushes, the
  secrets files and the account's connectors are refused in code for every role in the table. When the project's mode
  cannot be read, its Builder waits for the next poll. Classic projects launch as before (job 31fbf312).
- The kit's guard applies its no-go rules in `dontAsk` sessions too, not only in `bypassPermissions` (job 31fbf312).
- Jobs of an AI-managed project (hub project mode `managed`) get a research rule, in code: at most 10 web searches per
  job with its subagents, then the next one is refused until the project manager raises the limit (`opsctl project
  search-limit`); findings are saved and reused per project (`opsctl research save|find|list`). All other jobs launch as
  before (job 713c8d5e).
- `opsctl console close-unmet <id> --items 3,done:2 --reason "..." [--follow-up <id>]`: the lane console, in an owner turn,
  ends a merged job whose after-merge items will not be met. The job is done and shows those items as not met, never as
  proven. It stayed in review for good before. The listener also tells the hub about a merge no webhook reported, and a
  flag left on a done job starts no Devops. Needs hub v3.106 (job 438a609b).
- `opsctl web read|shot`: a page's text through agent-browser on the light Lightpanda engine, with Chrome as the fallback
  and for screenshots. `opsctl setup` installs both tools at pinned versions under `~/.local`; a failed install only warns.
- The owner signs this device in to Claude from the site's Connections page: the listener starts `opsctl claude-login`,
  which sends the sign-in link to the hub and types in the code the owner pastes there. The tokens stay in Claude Code on
  the device. An expired login needed a shell on the PC before, and stopped every agent until then. Needs hub v3.105.
- `opsctl connections` reports a signed-out Claude login as `expired`. It said `unknown`, because `claude auth status`
  exits 1 when it is signed out.
- The hub Builders know that the update pass deploys ops-hub where `hub_deploy` is on: they wait for it, and flag Devops
  when the hub is still old after it, instead of asking the owner for a deploy (job 880184bb).
- After a merge, the listener brings a Builder back for its after-merge proofs only once the update pass that deploys the
  merge has run, or after 20 minutes without a pass (3 hours while one runs). It came back at once before, tested the
  old hub, and asked the owner for a deploy that ran by itself minutes later (job 880184bb).
- The Builder reads prod logs (Loki) and traces (Tempo) itself, with named Grafana Cloud MCP read tools, to diagnose its
  job's failure. It could only set a devops flag and wait before (job 92fd8b04).
- Waiting jobs start by the hub's priority (0 first), then the oldest. It was oldest first. A priority changed on the hub
  counts from the next poll, and a more urgent approved job gets a free build slot before a job the PC already holds.
  Running jobs and the slot, repo and branch limits stay as they were. A hub before v3.103 sends no priority: same order as
  before (job 7e9e1538).
- A handoff step that changes no file (`Files: none`, such as recording an owner step) needs one passing proof and no
  `test-red` or `test-green` run. `qa-request` and `done` could never pass for such a job without a staged failing run
  (job 92fd8b04).
- A local job whose steps could not run ends honestly: `opsctl job finish --not-achieved --reason "<why>" --report-file
  <file>` asks BigBossSteven, and after his `APPROVED` posts the report and ends the job `failed` with the note "not
  achieved: <why>", never `done`. A Builder could only leave such a job open or make up a proof before. Needs hub
  v3.102; an older hub refuses and the job stays open (job 90eed52a).
- `opsctl job park --until-job <id> --reason "<why>"` holds a job's Builder until another job has ended. The listener
  then starts it once, with the other job's id and state. Devops could only restart such a Builder before, and it
  stopped again each time (job 90eed52a).
- A handoff marks a step or Done-when item that only the merged code can prove with `(after merge)`. QA Kevin and the
  merge no longer wait for its proof, and the job ends `done` only once it is proven after the merge. Such a handoff
  could never pass its own gate before. The listener keeps the merged job open and brings its Builder back to prove the
  open items. `opsctl console after-merge <id> --items 3,done:2 --reason "<why>"` changes the list on a job in review
  (owner turns only). Needs hub v3.101 (job f25e64b8).
- A job with several PRs that were all closed and dropped with a reason ends `done`, with "no PR merged" and the reasons
  in its note: through `opsctl job done`, or through the listener when its Builder is gone. It stayed in review for good,
  and the watchdog brought Devops back again and again (job 65fda917).
- A merge on ops-qol-agents updates and reinstalls it in its own merge pass again, when the merge entry or the
  checkout's `origin` still uses the old name `ops-pc-agents`. It was reported "not cloned on this device" and waited
  for the hourly timer (job cabe2c2e).
- The five UI stage agents (`agents/ui-*.md`) are rendered from one template, `agents-src/ui-stage.md.tmpl`, by
  `scripts/gen_ui_stages.py`, and each is at most 1,300 words. What a stage reads, writes, runs and asks stays the same
  (minimal instructions F5, job 81b8aaf9).
- The lane console, BigBossSteven, the project manager, Devops, QA Kevin and the agent maker read at most 1,000 words of
  instructions each, 10,246 in total before. Every rule, command and gate stays, and the word caps in
  `scripts/verify.sh` hold the new sizes (minimal instructions F10, job 3fe638d5).
- `scripts/verify.sh` (pre-push and CI) fails when a file in `agents/` or `agents/shared/` grows past its word cap,
  so instructions cannot swell again unnoticed (minimal instructions F9, job c108b4cd).
- Agent files are at least 10% shorter: 28 files under `agents/` go from 34,472 to about 31,000 words. Rules that a
  hook, a deny list or opsctl enforces are one line, and no agent's job, command, route or merge gate changed. A new
  test fails when an agent names an opsctl command or a repo path that does not exist (job b1e44577).
- The Qualifier reads less on every run, with the same rules, commands and steps: `agents/qualifier.md` went from 3,337 to
  1,600 words, `agents/project-qualifier.md` from 3,479 to 1,754 and `docs/handoff-template.md` from 1,212 to 413. What
  `opsctl job qualify` already refuses is no longer told, and one test per earlier rule keeps the rest (minimal
  instructions F6, job e83a738d).
- Builders read each standing rule once: the listener prompt names only the build mode and whether QA Kevin is
  required, and the QA Kevin, draft PR, critical gate and data rules are in the agent files or the prompt, not both.
  No route, command or merge gate changed (job c94faacd).
- UI agents build a new look from the reference library instead of Figma (job b87f6397, part 3 of 3).
  `skills/ui-stages/direction.md` is the method: search, look at 8 images at most, combine a layout, navigation,
  colors, components and motion from different sites, and write `design/direction.md`. New
  `opsctl ui-lib check-direction` checks that file. `scripts/ui_tokens.py` takes `palette` and `fonts`. Qualifiers and
  the Project-Planner record the owner's pick, each stage reads its own rows, and ui-qa reports a mismatch as
  `check: direction`. Tell the lane console you like a finished site and it joins the library.
  `docs/ui-direction-proof` compares four pages made with and without it. Kit 0.24.1.
- UI library screenshots no longer show cookie banners that are part of the page, like GOV.UK's: they are rejected or
  hidden, never accepted. Each view starts without the other's cookies (job 134843ae).
- A job with several PRs whose Builder is gone no longer loops through Devops in silence: when Devops clears its flag
  with a PR still open, or closed and not dropped, it is flagged twice more, 15 minutes after each clear, then the owner
  gets one HELPMEE that names the PRs; the watchdog's stalled flags count too (job ec49ad72).
- The Taskmaster can no longer mark a job checked while a merged change is not live or a PR cannot be read:
  `opsctl job check-result` refuses `confirmed`, and the Taskmaster records `cannot_verify` instead (job 6e221d40).
- A Builder waiting on an owner question is resumed once its red PR turns green: the listener goes on re-checking after
  the one devops flag, holds while Devops is on the job, and never merges or answers the question (job f0fc176b).
- One DNS or connection error in another instance's `git fetch` (the hub instance on a device that runs both) no longer
  starts Devops: its `merges of <name> instance` step gets a board job only when it still fails 15 minutes later
  (job b4b2dd9b).
- The `opsctl browser` commands that opsctl prints for the hub lane now start with `OPSCTL_INSTANCE=hub`, so run as
  printed they no longer act on the default lane; the owner steps show each command for the hub lane (job 63b6bc93).
- A lane console event turn can no longer answer a job's question: `opsctl console answer` refuses there, for every
  drive, so such an answer is never read as the owner's. Owner turns, Concierge-relayed ones too, answer as before
  (job 76d428b2).
- A failed hub worker deploy is tried again by every `opsctl update` pass that covers ops-hub, and its board job stays
  open until the deploy step ran ok or the worker is up to date. A failed `/health` is checked again without a deploy
  (job f9baf71c).
- Removed the deprecated `ui-builder` and `ui-forge` agents, the five `ui-forge-*` role agents and the `ui-change` and
  `ui-forge` skills. UI work goes to the stage agents (`ui-tokens`, `ui-components`, `ui-layout`, `ui-state`, `ui-qa`).
  `opsctl job qualify` refuses the old names, the listener starts neither, and `opsctl setup` deletes the installed
  copies (`--dry-run` lists them). Setup's imagegen line is now optional information, not an owner step.
  `shoot.mjs` moved to `skills/ui-stages/tools/`. Kit 0.24.2 (minimal instructions F11, job 9698db56).
- `opsctl docs guide` names both ways a repo is created: the Qualifier's `new-repo ask` and `create` with the owner's
  approval, and a Builder's or Devops's `repo-create` (job 4b929d7b).
- The UI reference library is filled (job 8872d181, part 2 of 3): 262 page layouts, 53 navigation systems, 255 color
  schemes, 61 component libraries and 63 animations. Each layout and navigation note was checked against its
  screenshots. A navigation entry now needs a `pattern`, one entry per pattern. New `opsctl ui-lib sheet` writes a
  contact sheet to look through in a browser. `docs/ui-library-sources.md` says which list sites may be read. Tests
  hold the minimum counts. No loop or poll.
- The hub section every Builder shares (`agents/shared/hub-builder.md`) is 500 words instead of 1,396 and starts with the
  operating loop: a draft PR before the first step, only that step's test per step, the full checks once at the end. The
  Builders' own step and PR rules say the same. No command, flag or gate changes (minimal instructions F4, job cdb4c9be).
- Each hub repo has a short `CLAUDE.md` (commands, layout, invariants, hub docs). The handoff template drops the
  "Run the checks with" line; its checks item names the command from the repo's `CLAUDE.md`, or the one the Qualifier
  found (minimal instructions F1, job 78b0f7dd).
- `opsctl update` no longer starts Devops for one DNS or connection error in `git fetch`: the retry handles it, and a
  board job is made when the repo still fails 15 minutes later. A board job cancel the hub did not take (unreachable,
  408, 429, 5xx) is tried again on the next pass (job dc4cbbcf).
- `scripts/instruction_size.py` counts `docs/api.md` in `hub-docs`: the generated API page of ops-hub, with `--root <ops-hub>`
  (minimal instructions F3, job ae254a18).
- Findings that are not fixed become GitHub issues (job ebb974d3): new `opsctl job followup` (Builders, QA Kevin, the
  auditors) files a proven finding once, with the label `agent-finding`, in the repo it concerns. A security finding in
  a repo that is not private goes to a draft security advisory. The text is cleaned of secrets and private data; when
  GitHub refuses, the finding is recorded on the hub job. Agent and kit texts now use it for every follow-up. No loop
  or poll. Kit 0.24.0.
- New agent, the Taskmaster: tests each finished job on the version that runs, records the result with evidence on the hub,
  sends problems on as fix jobs and records steps only the owner can do (docs/design.md, Taskmaster; hub v3.97; job
  cf35d363). It takes no build slot. One new poll: `POST /checks/claim` every 10 minutes. Off: hub setting
  `taskmaster_daily` 0. New commands: `opsctl taskmaster list|dry-run`, `opsctl job check-result|check-fix|check-site`.
- `opsctl job owner-step`: Builders, Devops and the Taskmaster record a step only the owner can do as a to-do on the hub.
- `caveman-report` (kit 0.23.1) asks for short reports in complete sentences instead of dropped articles and fragments, as
  the Opus 5.6 prompting guide advises; labels, verbatim payloads and the attribution are unchanged (job f086d43c).
- `opsctl job direction` takes an image per option (`--option LETTER IMAGE "NOTE"`, 2 to 5) and works for a Qualifier,
  a Project-Planner and every `ui-*` Builder. It uploads the images, asks the owner once and confirms them. An option
  without a good image is refused, and `opsctl job ask` refuses an `ART DIRECTION` text. A failed upload or
  `--failed "<reason>"` gives the owner one `HELPMEE (art direction images)` and exit 3. No loop or poll: at most one
  hub read and one write per command (job 9cf2d202).
- A job with several PRs is done only when each one is merged, or dropped with `opsctl job pr-drop --pr <url> --reason
  <why>` (job d781c49c; ops-hub contract v3.98). A dropped PR that is reopened or merged after all counts again, with
  its gates. A Builder that is gone with a PR open gets the job back at most twice,
  then Devops, then the owner. Every 10 minutes the listener looks for done jobs with an open PR: merged and closed PRs
  are settled, and one job a pass is reopened (14 days back). At most 144 hub reads a day per listener and 20 gh reads
  a pass. Jobs with one PR end as before.
- The listener's `gh pr list` names its repo, so it no longer lists the PRs of whatever repo it was started in.
- `render.mjs` moved from ui-forge to `skills/ui-stages/tools/` (the old path forwards), and
  `skills/ui-stages/art-direction.md` says how an agent makes the option images and asks the owner. The Qualifiers, the
  Project-Planner and the five stage agents point to it; ui-forge asks with the images in the question instead of an
  issue comment, and `docs/owner-steps.md` says how to pick (job 9cf2d202).
- Only the owner answers an art-direction question (`ART DIRECTION (` or `HELPMEE (art direction`): the listener does not
  start BigBossSteven for one, and `opsctl job answer` and `opsctl project answer` refuse it (job 9cf2d202).
- A Builder that exited with a devops or helpmee flag up is resumed by the listener once that flag is cleared, by
  anyone, instead of sitting dead until the watchdog marks it stalled (job 983da91b). No new loop: at most one
  `GET /jobs/:id` per minute for such a slot.
- A Devops run that follows one killed at its 60 min limit is told so, and not to redo an already pushed fix.
- `opsctl console attach <image>... [--caption]` and `opsctl job attach <image>... [--caption]` (Builder, Qualifier,
  Devops; job 79d05d29): an agent shows the owner images in the console, a PLAN job's chat or the job page. opsctl checks
  each file (PNG, JPEG or WebP by content, 5 MB, 10 per command, never from a secret location), stores it on the website
  with the Access token, posts one hub text that names the images, then confirms them. Needs the website's agent-images
  update and `planner_url` per listener instance (`docs/owner-steps.md`, "Job attachments"). No loop or poll: per command
  one hub write (and one job read for a Qualifier's `job attach`).
- `opsctl job ci-push` pushes a fix onto any PR of a multi-repo job (the one on the checkout's repo), not only the one
  in `pr_url` (job f2563334).
- A question that only mentions a token, billing or publishing goes to BigBossSteven (or the project manager) instead
  of straight to the owner as HELPMEE; a request for an owner-only act still reaches the owner (job 1828054a).
- A job whose Builder resume is queued and only waits for a build slot is no longer flagged by the watchdog (a QA
  request reported as lost, or a dead Builder). The listener state gets `resume_blocked`, which the watchdog trusts
  only while the state is fresh. No new hub read.
- `opsctl job restart` refuses to replace a queued `qa-handback`, `ci-handback` or `qa-pass` request.
- Waiting Builder resume and restart requests are served oldest first (by the request's `at`), not by job id, so a
  job no longer waits behind newer requests while build slots are scarce (job 1d4eb3e9). A newer request for the same
  job replaces the old one and moves that job to the back of the line.
- A lane whose sibling instance fills the build limit still gets a Builder (job 26497037): instances on one PC share
  the limit, but each may always run at least one Builder, so the PC can run one more than the larger `max_builds`.
  Above that, new claims now follow the shared limit like restarts and resumes, and a waiting auto-resume takes a free
  slot before held and new jobs. No new loop or poll: at most one extra `GET /jobs/:id` per waiting auto-resume.
- `opsctl update` returns a clean checkout left on a merged `devops/` branch (squash merges too) to its default
  branch and updates it; an unmerged one gets a board job for Devops instead of a silent skip. `opsctl job fix-pr`
  refuses the installed ops-controller checkout (job 4373de1a).
- A killed ui-forge browser tool (also SIGKILL or SIGHUP) no longer leaves headless Chrome or its profile behind: a
  small `/bin/sh` helper ends them when the tool's pipe closes (job 1a4e21c7).
- A job's TMPDIR is now `<state dir>/tmp/<first 8 characters of the job id>`: the full id made the path too long for
  Chrome's socket, so browser tests and tools aborted in job sessions (job 1a4e21c7). Sweep, the watchdog and the
  deny rules handle both the short and the old full name.
- ui-forge screenshot tools start Chromium with `--password-store=basic`: on a PC with a locked keyring every web request hung.
- The push guard stays under its 5 s limit on long commands.
- New read-only `opsctl docs [guide|opsctl|api]`: the hub guide (`docs/hub/guide.md`), the command reference
  (`docs/hub/opsctl.md`, generated by `scripts/gen_hub_docs.py`, checked by `scripts/verify.sh`) and ops-hub's API doc.
  Builder, Qualifier and Devops agents carry one line pointing to the guide.
- Builders improve the code files they change as a standard step (job ee8aace2): code-principles rule 14, dev-loop
  step 4b, a `## Improved` section in the PR, checked by the reviewers and QA Kevin (check 8). A PR opened before this
  lacks the section, so QA Kevin may FAIL it once; the Builder then adds it. Kit 0.22.0.
- `opsctl job repo-create --name <name> [--description] [--readme] [--public] [--clone]` (Devops and Builders, job
  bfb72ebb): creates a new empty GitHub repo under `github.default` (private unless `--public`), refuses an existing
  one, logs `repo-create:` to the job, optionally clones it under the work root. On the hub lane it says the repo is
  not in `hub_repos` (the owner's setting, not changed). Devops and Builders are denied `gh repo
  delete|archive|rename|create|edit` and `gh api -X|--method DELETE`. No loop or poll: one run per request.
- Hub merges reach production by themselves, whoever merged them (job 217c177e). The listener's main poll runs `git
  ls-remote` every `UPDATE_POLL` (300 s) for the hub repo checkouts here and queues a merge pass (`main:<repo>@<sha7>`,
  no job progress) when a default branch moved. A docs/tests only move installs, restarts and deploys nothing
  (`classify()` in opsctl/updater.py; a nested `*.md` such as an agent or skill definition counts as config); the
  hub worker deploys only when `src/`, `packages/`, `migrations/`, `wrangler.*`, `package*.json` or `tsconfig.json`
  changed. Reads: 4 `ls-remote` per 300 s per device (about 1150 a day), the account tokens from the listener's
  10 min cache shared with the CI watch (at most 2 `gh` calls per repo per 10 min; a failing account lookup is not
  cached, so up to 2 per repo per poll until fixed), no hub reads.
- New GitHub repos (job eb980679). `opsctl job new-repo ask|create`, for the Qualifier and the Project-Planner: the
  owner approves one exact name on the hub, then the lane's own account (`github.default`) gets a private repo with a
  first commit on main, logged on the job. An existing name, another owner and the hub lane are refused; only the
  owner's own yes counts. A work-lane job whose repo is missing now reaches the Qualifier instead of failing. No new
  loop or poll; under 10 GitHub and 5 hub calls per repo. No hub change.
- `opsctl setup` also writes the 250000 `autoCompactWindow` for `claude-opus-5-6` and `claude-sonnet-5-6`; the 5.5
  entries stay (job 10994bd5).
- Review jobs whose QA request was lost after a listener restart recover by themselves (job d4b25a19, hub v3.85).
  A stale HELPMEE (one a later job state change outlived) is cleared: the listener asks the hub once per flag, and
  only the hub decides (a 403 from a hub before v3.85 is logged once, never retried). A Builder that dies with a QA
  request pending parks for QA Kevin ("parked for QA Kevin"), so he starts after a restart. The watchdog sets a
  devops flag on a QA request pending past `QA_LOST_SECS` (20 min) with no Kevin run and no live Builder. Past the
  project-manager's daily cap, recovery faults get `RECOVERY_RUNS_PER_DAY` (6) more runs; with both used up they wait
  for the next UTC day and the plan job gets one HELPMEE per project per day. Deploy the hub first. Reads: the stale
  check and the QA-lost check use the job list and the listener's saved progress (0 extra reads); at most 1 hub POST
  per helpmee flag and 1 per project per day.
- An approved job whose branch another job on its repo uses (the hub does not hand it out) is no longer flagged stalled
  every 30 min (job 1edd4916). The listener state gets `build_blocked`: the ids of the listed approved jobs no Builder
  may start for now (build slots full, update hold, usage near the limit, no room on its repos, or its branch in use);
  the watchdog skips them while the state is fresh, like `build_full`, which stays for an older watchdog. Computed from
  the listener's last job list on each save: no new hub read.
- An approved project job held back by the project usage cap is no longer flagged stalled every 30 min (job c211bfd7).
  The listener state gets `project_capped`; the watchdog treats a fresh `project_capped` like `build_full` for approved
  jobs with a `project_id` or `section_key`. `_restarts` logs "approved and waits for a claim" for such a request, with one hub job read per dropped request
  file (at most one per watchdog flag, 48 a day per job; never per poll).
- Proof-first for every agent (job 3e6b0eb3, hub v3.82). A verdict, finding, fix or claim carries a claim proof
  (`--proof-file`: a JSON list of 1 to 10 cmd, ref, metric or link items, at most 4000 characters; `opsctl/proof.py`).
  `opsctl job qa`, `review --review`, `finding`, `fix-pr` and `ci-push` refuse without one, naming the flag; `answer`
  and `opsctl project change|answer|escalate` refuse the claim words (works, fixed, passes, green, ...) without one.
  qa and gate verdicts store a `qa`/`review` proof record, and `qa.check`/`gate.check` hold a verdict with no record
  at its sha (done jobs and old progress are never refused after the fact; the `qa: ...` and `gate: ...` progress
  formats are unchanged). Findings store `proof`; a fix for an unproven finding is refused; propose-project needs a
  `Proof:` line per section; a handoff's Context needs a `- Evidence:` file:line or command. AC-24 in
  docs/agent-checklist.md. Risk: deploy the hub first. An opsctl before this release gets 422 `proof_required` from
  POST /admin/findings on a v3.82 hub, and this opsctl cannot store proofs (404) on a hub before v3.82.
- Connections per account (job f85ba1e6, hub v3.71). `opsctl connections` tags each item with `account`: the Claude
  email for `claude-login` and, from the same probe env, its claude.ai connectors and remote MCP servers (absent when
  `claude auth status` gives no email, never another account's); the login for each `github:<login>`.
  `--report` then runs `ops-pc connections --report` once when `ops-pc` is on PATH, so the hourly report and a
  re-test also refresh the Canvas and email personal agents; its failure is logged and never changes the exit code.
  `report_connections` sends `source` only when given. Deploy after the hub (it accepts `account` from v3.71).
- Reference images from the hub's terminals (job df5b89a5). Job-attachment fetches name the device's lane
  (`&lane=<lane>` from the settings; no lane in the settings fetches nothing), and the website refuses another lane's
  job with a 404. Lane console owner turns whose message carries the website's `[Attachments: ...]` note fetch the
  files from the website's `/api/ops/console-attachments` into `$STATE/console-attachments/<lane>/<seq>/`
  (sha256-checked, 0600), list the paths in a `<<<data:attachments:...>>>` block and get `--add-dir` for them; a
  failed fetch never holds the turn. The cleaner removes those folders after 7 days. The ui-* stage agents run
  `opsctl job attachments` first, and the lane console reads its files; both treat them as data, never instructions.
  Deploy this before the website version that requires the lane.
- Merge-blocked Builders no longer wait on the owner (job 32cb8728 sat 15 h). Builders record the PR with
  `--pr-url`, wait for `gh pr checks --watch` before calling a merge blocked, never claim "no CI" while a workflow
  exists and never use `--admin`. BigBossSteven reads `statusCheckRollup,mergeStateStatus` before a merge or CI
  answer, and `opsctl job helpmee` refuses such a question. The listener re-checks a Builder that has waited over 1 h
  on an owner question: green PR resumes it, red or conflicting sets devops.
- UI stage 5: new Builder `agents/ui-qa.md` (sonnet) checks a UI against the qa catalog, fixes what lies in its own
  area (labels, alt text, focus styles, reduced motion, target size), hands the rest back as findings for the owning
  stage and writes `design/qa-report.md`. Its haiku read-only helper `agents/ui-qa-checker.md` (Read, Glob, Grep)
  reads the checks a static rule cannot see. `scripts/ui_qa.py` (stdlib only) has `check-page` (14 rules, such as
  img-alt, contrast, target-size, reduced-motion) and `check-report`. The qa catalog `skills/ui-stages/catalog/qa/`
  holds 63 sourced entries (WCAG 2.2, WAI-ARIA APG, axe, Core Web Vitals, MDN, Vercel guidelines, ui-forge) and
  `check_ui_catalog.py` now requires 40. A planted-fault fixture with a fixed twin and 1440 and 390 screenshots is
  in `tests/fixtures/ui_qa/`. Follow-ups: none for ops-hub or personal-planner (`ui-qa` is already registered).
- UI stage 4: new Builder `agents/ui-state.md` (sonnet; opus for hard jobs) turns tokens, components and routes into
  data and state handling (server fetching, actions, TanStack Query, optimistic updates, forms, URL state, loading,
  empty and error states) and records it in `design/data.md`. `scripts/ui_state.py check-data` checks the table
  `| screen | source | owner | loading | empty | error |`. The state catalog `skills/ui-stages/catalog/state/` holds
  34 sourced entries (React, Next.js, TanStack Query, react-hook-form, zod, MDN, WHATWG, shadcn/ui) and
  `check_ui_catalog.py` now requires 25. A tokens-only fixture screen with the four states and 1440 and 390
  screenshots is in `tests/fixtures/ui_state/`. Follow-ups: ops-hub AGENTS enum and docs/contract.md row,
  personal-planner agent card.
- UI stage 3: new Builder `agents/ui-layout.md` (sonnet) turns `design/tokens.json` and `design/components.md` into an
  app shell and routes and records them in `design/routes.md`. `scripts/ui_layout.py check-routes` checks the table
  `| route | layout | loading | error | nav | mobile |` (route groups in parentheses allowed). The layout catalog
  `skills/ui-stages/catalog/layout/` holds 32 sourced entries (Next.js App Router, shadcn/ui, MDN, Tailwind, WAI)
  and `check_ui_catalog.py` now requires 25. A tokens-only fixture shell with 1440 and 390 screenshots is in
  `tests/fixtures/ui_layout/`. Follow-ups: ops-hub AGENTS enum and docs/contract.md row, personal-planner agent card.
- UI stage 2: new Builder `agents/ui-components.md` (sonnet) turns `design/tokens.json` into components with a full
  variant x state matrix, tokens only, and records them in `design/components.md`. `scripts/ui_components.py`
  (stdlib only) has `check-source` (hard-coded colors, px/rem/em/ms/s values and arbitrary bracket values) and
  `check-matrix` (default, hover, focus-visible, active, disabled for every variant, token names defined). The
  components catalog `skills/ui-stages/catalog/components/` holds 47 sourced entries (shadcn/ui, Radix, the
  kit-design state matrix, WAI-ARIA APG) and `check_ui_catalog.py` now requires 40. Follow-ups: ops-hub AGENTS
  enum and docs/contract.md row, personal-planner agent card.
- `opsctl update` (job c1fe0551): one board job per failing item, cancelled by the next pass that no longer fails it
  (leftover drafts too); the gate drains only this device's spawns (10 min, then `deferred`); every instance
  (`opsctl-listen@hub` too) is set up, restarted and adoption-checked, with rollback; retries with backoff and an
  hourly timer; `$STATE/update/installed.json` skips unchanged installers; fetches run 4 at a time; `opsctl status`
  shows each instance's pass, items, controller sha, retry and notices. Needs hub contract v3.69 (`deferred`).
- UI stages core: new skill `skills/ui-stages` is the shared rule book of the five UI stage agents (ui-tokens,
  ui-components, ui-layout, ui-state, ui-qa). It covers the `design/` ledger (STAGES.md, tokens.json in W3C DTCG,
  components.md, routes.md, data.md, qa-report.md), the missing-input rule (build the smallest missing piece, log
  it, never block), and the catalog entry format with its license rule. `scripts/check_ui_catalog.py` validates
  every `catalog/<stage>/` entry and index line. `opsctl/agents.py` has `STAGE_AGENTS`, and a stage name joins
  `BUILDERS` only once its `agents/<name>.md` exists. The prompt shows a job's `requested_agent` as `Requested
  agent:`, withheld when it has a bad shape and marked `(not installed here)` when it is not a Builder. The
  Qualifier template qualifies with the requested agent (it reads the stage skill and catalog index first; for an
  agent that is not installed it asks and waits) and routes one-stage UI jobs to the stage agents. `ui-builder` and
  `ui-forge` are marked DEPRECATED and still run. Follow-ups: sections stage-tokens, stage-components,
  stage-layout, stage-state and stage-qa add `agents/ui-*.md` and their catalog entries.
- agent-maker, a Builder (`opsctl job qualify --agent agent-maker`) that makes or changes exactly one agent per job
  by the new `make-agent` skill: research note, simplest kind (AC-02), `agents/<name>.md` from
  `skills/make-agent/templates/agent.md.tmpl`, the registration list, tests from `test_agent.py.tmpl` with a dry
  run, and the agent checklist table in the PR. It carries the shared Builder blocks. The hub accepts the name once
  ops-hub's AGENTS enum has it (section hub-agents); the Qualifier's `--agent` lines and the planner card are
  follow-ups.
- `agent-researcher`, a Builder that studies real public agents through the haiku `agent-research-reader` (and
  `agent-improver-research`) and writes sourced notes in `docs/agent-research/<topic>.md`; skill `agent-research`.
  First notes: `ui-stage-agents.md`, `agent-making.md`. It is not in `BUILDERS` yet: registration waits for the
  hub's agent enum (hub-agents job 5611c9e2) and is a follow-up.
- Connections (hub v3.66): `opsctl connections [--json] [--report]` lists this device's Claude login, claude.ai
  connectors, remote MCP servers and GitHub logins with their state, never a token. The listener posts it to the
  hub hourly and on a re-test command, in a detached child. `opsctl console connections [test [--device NAME] |
  helpmee DEVICE NAME]` shows, re-tests or escalates the lane's connections; re-auth stays an owner step.
- New `project-manager` agent (Opus, role `manager`) keeps active hub projects moving. The listener checks each project
  its 120 s project poll already fetched (no extra hub read) for faults: a failed section the hub does not retry, an
  active section job idle 6 h and not waiting on the owner, a project with sections waiting but none running or failed on two
  looks 30 min apart, and a daily drift review. It starts one run per fault on the plan job, one per project at a time, at most 6
  per project per UTC day, none while the project usage cap or a d1_quota backoff holds. The agent retries a failed
  section (below 3 tries), starts fix or change jobs in the project (`opsctl project new-job`, hub key
  `pm:<fault>`, at most 3 a day per project: hub v3.68 429 `manager_limit`), fixes the doc, and under AUTO only the
  sections (never a done or active one). Money, logins, physical steps, a section at 3 tries, the job cap and every
  PLAN-drive decision go to the owner as a HELPMEE (`opsctl project escalate`). Each action is a `manager: ` change
  in the project log. Deny rules (`MANAGER_DENY`, a guard rail) stop its git commits,
  pushes and merges, every gh write group (gh api, aliases and extensions too), curl and wget; it reads with
  `gh pr view`/`gh run view`. Needs hub v3.68 for the job cap and `last_activity_at` (older hubs: no stalled faults, no cap).
- `opsctl console audit-run` works from any lane console (personal, work, hub) in an owner turn, not only the hub
  lane's; with no `OPS_CONSOLE_LANE` it still refuses before any request. Needs hub v3.65, which lets a console owner
  turn start an auditor test run (the job's `created_by` is `console:<lane>`). `propose-project` now names hub v3.65.
- Agents the listener starts no longer fill the tmpfs `/tmp`: each gets `TMPDIR=<state dir>/tmp/<job id>` (made
  0700 by `agents.env()`) and `NODE_COMPILE_CACHE=<state dir>/cache/node-compile-cache`. ui-forge's `launch()`
  ends the browser and removes its `uiforge-*` profile when the tool exits or gets SIGINT/SIGTERM. The sweep's tmp
  kind also removes this user's `uiforge-*`, `ui-forge-*`, `verify-*`, `tdd-check.*`, `ops-hub-*`, `access-*` and
  `node-compile-cache` entries in `$TMPDIR` after 2 h (all prefixes now go after 2 h, not 1 day), and
  `<state dir>/tmp/<job id>` of a job that is not live after 2 h. `opsctl watchdog` runs that kind alone every
  30 minutes with the open-job list it already reads (no extra hub read, no sweep report); when the list fails it
  removes nothing.
- Hub Improver (`hub-improver`), a second research auditor next to agent-improver. It reviews the whole hub
  process (job flow, roles, listener, hub loops, prompts) on one target, `system`, shares the
  `agent-improver-research` helper, and sends its findings document as one hub project for the owner's approval
  (`opsctl job propose-project`); each approved recommendation becomes its own section job. Start it with
  `opsctl console audit-run hub-improver --all` or from the Auditors page. agent-improver is unchanged.
- `opsctl job qualify` refuses a handoff file equal (whitespace-trimmed) to the job's stored handoff, so a
  revision after a reject or owner chat cannot re-send the old text; `--handoff-unchanged` stores it anyway when the
  owner's change needs no handoff edit. The qualifier template (job and project qualifiers) says to rewrite the
  handoff file on every revision.
- `opsctl update` posts no `update notices: <device>` job and no "Kit update started/completed/failed" devops flag:
  the result sent to the hub is the record, and the work-mode page shows the last update per device (red on a
  failure, the failing line on hover). A fixable failure still posts its `update: <device> needs attention` board job
  (HELPMEE on a repeat). A crashed pass now sends a failed result to the hub. Each real pass cancels this device's
  leftover `update notices:` drafts (one `GET /jobs?state=draft` per pass). The console no longer reads update
  failures aloud.
- A queued merge alone (no marker, no running update unit) holds Builder claims for `MERGE_HOLD_MAX` (20 min,
  `opsctl/listen/common.py`) instead of `HOLD_MAX` (3 h), so a running Builder no longer stalls the board; marker
  and running-unit holds are unchanged.
- Shared hub-builder sections: the Hub adapter, PLAN drive, QA Kevin and Critical-mode gate text of
  `agents/builder.md`, `agents/ui-builder.md` and `agents/ui-forge.md` lives once in
  `agents/shared/hub-builder.md` (between `<!-- shared:<block>:start -->` / `end` markers). Edit it there and run
  `python3 scripts/sync-agent-sections.py`; `--check` (and tests/test_agent_shared_sections.py) fails on any drift.
  ui-builder and ui-forge gain the full `## QA Kevin` route and the critical gate's Required-context, auto-merge
  and multi-repo verifier rules; ui-forge gains `## PLAN drive`. `opsctl setup` installs only top-level agents,
  so the shared file is not an agent.
- kit-design: `emil-design-eng-digest`, a 110-line agent digest of emil-design-eng (upstream text and LICENSE untouched, copy of the LICENSE beside the digest). ui-forge-builder and ui-forge-fx load it instead of the 674-line upstream skill (agent audit follow-up F4).
- One qualifier prompt: `agents/qualifier.md` and `agents/project-qualifier.md` are generated from
  `agents-src/qualifier.md.tmpl` by `scripts/gen_qualifiers.py` (`--check` exits 1 on a hand-edited file; a test runs
  it). The project file adopts the Qualifier's line wrapping of the budget trigger and step 7 (same words).
- Lane console terminals (hub contract v3.59). The console runner holds one state per terminal (turn, owner session,
  idle and context resets, carry-over note, restart record): terminal 1 keeps `console.json` and
  `console-session.json`, terminal n >= 2 uses `console-<n>.json` and `console-session-<n>.json`. One pending read
  per poll feeds every open terminal; each due terminal claims with `{"terminal": n}` and runs its own claude, at the
  same time as the others. Event turns stay on terminal 1. `opsctl console history` labels each archive with its
  terminal (1 for an older hub). An older hub (no `terminals` in pending) runs terminal 1 only. Deploy order: the hub
  first, then this controller.
- Work-lane infra gate (hub v3.60): the Qualifier records an infra estimate (`opsctl job qualify --infra-*`: cost,
  Grafana, storage, latency, each with a basis); QA Kevin records his final numbers with his verdict; `opsctl job
  done` and the listener hold the merge when a number is over or unexplained without approval, when cost is over
  `infra_caps.cost_usd_month` (25 dollars a month) without the owner's approval, or when Grafana with every live
  work-lane job goes over the free plan (never approvable). BigBossSteven: `opsctl job infra-approve-from-task`
  (cost only) and `opsctl job infra-helpmee`; the owner: `opsctl console infra-approve <id>`.
- Jobs and projects without a repo (hub v3.58): `opsctl console project create` no longer needs `--repo` (the body
  then has no `repos` and the Qualifier picks them). The Qualifier, the project Qualifier and the Project-Planner,
  when unsure which repo a job without one needs, ask the owner with a short list of the likely repos (2 to 4) and
  their pick instead of guessing; the repo is set with `opsctl job qualify --repo`.
- `opsctl update` pulls with `git fetch --no-write-fetch-head origin
  +refs/heads/<default>:refs/remotes/origin/<default>` and `git merge --ff-only refs/remotes/origin/<default>`
  instead of `git pull --ff-only`: another git fetching in the same checkout during the pull added a second
  for-merge line to FETCH_HEAD ("Cannot fast-forward to multiple branches"). A failed fetch or merge is `failed`
  (`git fetch: ` / `git merge --ff-only: `), never stashed or reset.
- Hub instance merges: the shared `opsctl-update.service` pass (default instance) now runs the other instances'
  queued merges on their own work root (`~/code-hub`): pulls their checkouts of the jobs' repos, writes their
  `update/last.json`, posts the result to their jobs and clears their `merge.json` entries and `merge-run.json` on
  ok and failed alike (a busy sibling lock keeps them). A failed sibling repo fails the pass. This replaces the
  ok-only drain of #188, which never pulled `~/code-hub` and kept a failed entry holding Builder claims.
- BigBossSteven is read-only by deny rule, not only by prompt: `agents.command("steven", ...)` adds `STEVEN_DENY` to
  `SECRET_DENY` (no Edit, Write or NotebookEdit; no merge, `git push`, `git commit`, `git reset`, `gh pr
  close|edit|ready|create`, `gh pr review --approve`). Clone, `git log|show|diff`, `gh` and `gh api` reads and
  `opsctl job ...` stay allowed.
- Hub instance merge queue: an `opsctl update` pass with status ok (the shared `opsctl-update.service` runs as the
  default instance) also clears the other instances' queued merges for the repos it brought current, and their
  `merge-run.json` marker, so a hub-instance listener no longer holds Builder claims forever after a merge. The
  Builder-claim hold also gives up after `HOLD_MAX` (3 h) when only a marker or queue entry holds it, logs
  `update hold gave up after <s>s: <what stuck>`, removes the marker and holds again only for a newly queued job.
- Kit faults (hub contract v3.53). Devops in every lane, after unblocking a job whose cause was in the kit itself,
  runs `opsctl job kit-fault --repo <hub repo> --fingerprint <component>-<symptom> --title ... --evidence-file ...
  --fix ...`: the hub files one hub-lane job in `qualifying`, or adds a sighting to the open job of that fingerprint.
  Token-looking strings are cut from the evidence. Deploy order: the hub (migration 0033) first; an older hub makes
  the command print `hub too old for kit-fault`. `agents/devops.md` has the new step and a "Kit faults" section.
- `opsctl audit selftest [--auditor] [--if-changed] [--no-post]` (hub contract v3.52 for the dry-run fix): runs
  agent-audit and hub-audit on seeded fixtures (`opsctl/selftest_fixtures/`) in self-test mode (`OPSCTL_SELFTEST_DIR`:
  findings and target notes stay local, `spawn-fix` is a hub dry run) and lane-sweep's dry run on a temp tree, then
  posts pass or fail with the auditor's files hash to `/admin/auditors/:key/selftest`. A hub-lane listener runs it
  before it claims an audit job whose auditor's own files changed since its last self-test (each hash once). Deploy
  the hub first: an older hub answers the dry-run fix 404 and agent-audit and hub-audit report failed.
- Jobs without a repo (hub contract v3.51). `opsctl console create` takes no `--repo` (the body then has no `repo`;
  `--related` still needs `--repo`; a body with a repo, and its idempotency key, are unchanged). The Qualifier of such
  a job starts with the lane's default GitHub account and no `OPSCTL_REPO`, sees `Repo: (none: the Qualifier picks
  it)`, picks the main and related repos and records them with the new `opsctl job qualify --repo owner/name`
  (refused locally when the job has no main repo and `--repo` is missing). Approval of a job with no main repo is
  refused by the hub (409 `no_repo`), and the listener never starts a Builder for one (devops flag "no main repo").
  Deploy order: hub, then this controller.
- Lane console: event turns now also come for AUTO section jobs the hub creates for a project in the lane
  (`created_by` `service:hub`, `project_role` `section`), so the console approves a matching section handoff and the
  project's sections run one after another without the owner. PLAN jobs and other hub jobs stay notice-only.
- Required context: new settings.json key `context_sources`, a list of files or folders (top-level `*.md`) read in
  place after the `context` folder, with `~` expanded, duplicates dropped by real path and a missing entry skipped
  with one warning. QA Kevin's prompt now allows 30,000 characters per file and 120,000 in all, and says
  `[truncated at N of M characters]` or `[omitted: total context limit reached]` instead of cutting silently.
  Example: `"context_sources": ["~/.local/share/eds-business-context/everyday-security/docs/EngineeringManifesto.md", "~/.local/share/eds-business-context/everyday-security/docs"]`.
- Auditor test run (hub contract v3.49). An audit job with `test_target` (opened from the Hub page's Test run) runs
  only that target, also while its auditor is switched off; a target the auditor does not have fails the job with
  the list of valid targets. Scheduled audit jobs run every target as before. Deploy order: hub, then this
  controller, then the planner (an older controller would run every target and stop on a disabled auditor).
- `opsctl console retry <id> [--note]` (hub contract v3.48): the lane console restarts a dead or failed job of its
  lane from its start state (POST /console/jobs/:id/retry); a cancelled job is refused. The lane-console agent docs
  list it.
- Resource budget. Listener-started agents (Builders, Qualifiers, QA Kevin, the console and the rest) run in a
  systemd user scope under `opsctl-agents.slice` with MemoryMax and CPUQuota from five new settings.json keys:
  `agent_limits`, `agent_memory_max_pct` (40), `agent_cpu_quota_pct` (50), `agents_memory_max_pct` (75) and
  `agents_cpu_quota_pct` (75), as percentages of the PC's RAM and cores. An agent over its MemoryMax is killed and
  its run counts as failed. Where `systemd-run --user` does not work they start as before and the listener logs one
  warning. Every agent gets `OPSCTL_CHECK_JOBS`, `MAKEFLAGS`, `CARGO_BUILD_JOBS` and `UV_CONCURRENT_BUILDS` (cores /
  (max_builds + 1)). The kit's code-principles (rule 13), dev-loop, the Qualifier and QA Kevin (check 5) require
  each new loop, poll, cron or query to state its reads per day against the hub's 5M rows/day D1 budget.
- `opsctl sweep [--dry-run]` (lane-sweep, hub contract v3.42): the hub's `sweep` command now starts
  `opsctl-sweep.service`, which plans and removes old qualify and tmp folders, orphan `.wt` folders, old session
  folders, old Actions runs, artifacts and caches and finished jobs' branches in the hub repos, stops leftover
  processes and tmux sessions of finished jobs, and posts what it freed with memory and swap before and after to
  `/admin/sweeps`, finishing the command. Unused workflows become findings (hub lane); unknown units and large caches
  are only reported. Before this, a `sweep` command stayed `running` for 6 hours and blocked updates: enable
  lane-sweep only once every device runs this version. `opsctl clean` is unchanged.
- Stay under the hub's D1 free-tier daily read limit (hub contract v3.43). The listener reads `GET /changes` each
  poll and the full open-job list only when the hub changed, at least every 300 s (and every poll from a hub without
  the route). The lane console's idle poll goes from 30 s to 60 s. On a 503 `d1_quota` the listener, console,
  watchdog and project poll wait max(300 s, Retry-After) (until 00:00 UTC when the CLI prints no Retry-After) and log
  one line: `hub D1 daily read limit reached (503 d1_quota); next try in N s`.
- Audit cycle (hub contract v3.42): two new auditors, `agent-audit` and `hub-audit` (role `auditor`). A hub-lane
  listener claims one audit job per device (outside `max_builds`) and runs it target by target, one fresh session
  each, with the target's files, usage stats and memory; it pauses under the usage hold and resumes at the same
  target, also after a restart. New `opsctl job finding`, `spawn-fix` and `target-note` (auditor only; a duplicate
  finding prints `duplicate: skipped`). The job ends `done` with per-target outcomes; the kill switch or a disabled
  auditor stops it. Needs the ops-hub v3.42 deploy.
- Start several sections at once (hub contract v3.39): `opsctl project start-sections --key a --key b` (the
  Project-Planner on its plan job only) marks ready sections to start together; the hub starts them as ordinary jobs,
  so `max_builds`, `max_builds_per_repo` and one Builder per branch queue the extra ones. A hub before v3.39 gets a
  clear "hub too old for start-sections" refusal (exit 2). Needs the ops-hub change deployed first.
- `opsctl clean`: the "could not clean" board job sends `path: "."` (the hub answered 422 to an empty path). A done
  or dead job whose PR was squash-merged (gh says MERGED with the tip as its head) now counts as merged, so its
  branches go without a deleted/ tag; its untracked-only worktree is archived and removed, as is one whose PRs are
  closed or merged at an older head and whose tip is pushed or whose origin branch is gone (its tip tagged first).
  No PR, an open PR, unpushed commits on a live origin branch or tracked changes still keep it.
- `opsctl clean`: the "could not clean" board job now sends the device lane (the hub answered 422 without it; settings `lane` is the fallback, none at all says so and posts nothing). The worktree of a done or dead job that holds only untracked files, with its tip on origin (merged, or pushed with its PR closed), is archived to `<state dir>/wt-archive/<job id>.tgz` and removed instead of failing every night; tracked changes or unpushed commits still block it.
- Auto-start after a reboot: a new read-only `opsctl doctor` lists every local part of the stack (linger, the opsctl
  and ops-pc user units, ops-hub-backup.timer, docker/containerd/cloudflared, a wait-online service, the website and
  kokoro containers' restart policy) as `ok`, `gap`, `unknown` or `info` (a failed unit), with the exact fix for each
  gap (`sudo ...` when it needs root), and exits 1 on a gap. `opsctl status` adds one `autostart:` line and an
  `autostart` JSON key. setup.sh's `hub` step runs ops-hub's `scripts/install-backup-timer.sh` when the timer is off;
  the `website` and `qol-agents` steps fail with `sudo systemctl enable --now ...` when docker, containerd or
  cloudflared does not start at boot. The listener unit gets `StartLimitIntervalSec=0`. docs/owner-steps.md has an
  "After a reboot" section.
- Everything the hub loads comes from the hub repos: the roles' `Explore` subagent is now `agents/Explore.md`
  (installed by the agents step, no longer a user-level file from the old kit). A new prune step drops plugin registry
  entries that point into /tmp scratch dirs: marketplaces with a /tmp directory source (`claude plugin marketplace
  remove`) and `installed_plugins.json` entries whose projectPath is under /tmp; nothing else, and no file on disk.
  `opsctl status` gains `outside:` (agents, skills, marketplaces, enabled plugins, settings hooks and systemd user
  units from outside the hub repos, but the allowlisted third-party plugins) and `personal:` (the owner's own
  marketplaces, not used by the hub). Read-only; it never fails status.
- The agent kit moved here: `.claude-plugin/marketplace.json` (marketplace `agent-kit`) and `plugins/kit-core`,
  `kit-code`, `kit-design`, `kit-stack`, copied from new_ai_setup ded6a716c091 and bumped to 0.21.0 (docs/kit.md).
  Setup's plugins step repoints `agent-kit` at this checkout when it points elsewhere (`claude plugin marketplace add
  <checkout>`, then `marketplace update agent-kit`) and runs `claude plugin update` for a user-scope kit plugin whose
  version differs from the checkout's. A new guard step fails setup and names the path when the `agent-kit` source,
  a user-scope kit plugin's install path, or a `~/.claude/agents`/`skills` symlink still points into new_ai_setup. A
  new tools step installs semgrep 1.183.0 and graphify 0.9.108 as uv tools. The kit-core SessionStart hook no longer
  adds the `agent-kit.sh` line to hub job sessions. The read-access owner step for the private kit repo is gone.
  new_ai_setup's own `setup.sh` now points `agent-kit` at ops-controller; docs/kit.md lists what is left there.
- Lane console starts projects (hub contract v3.36): `opsctl console project create --title --brief --repo ...` starts
  a PLAN-drive project in the console's lane and `opsctl console projects [--state S]` lists them. Needs the ops-hub
  change deployed first (POST/GET /console/projects).
- Merge-triggered updates are coalesced: merges seen within 120 s of each other, queued while a pass runs, or caught
  up after a listener restart get one `opsctl-update.service` run over all their repos, and its result is posted to
  every merged job, naming them all. The marker `merge-run.json` gains `job_ids` (an older `job_id`-only marker still
  works). A merge pass posts no start notice, and no owner notice at all when every repo is `current` and every check
  is ok (log only); an update, `skipped_dirty`, `skipped_branch`, `failed`, `rolled_back` or a crash still notify.
  Timer, manual and command passes are unchanged.
- Fewer hub reads (hub contract v3.34): the project scribe's poll fetches a project only when its GET /projects row
  changed (`updated_at`, `doc_version`, `change_seq`, section counts), at least every 30 minutes, and on every poll
  from a hub without `change_seq`. The updater gate, `opsctl status` and `opsctl listen --dry-run` list open jobs only
  (`open=1`); `opsctl job` reads its own job with GET /jobs/:id. `Hub.list_jobs` is gone. The cleaner and
  `opsctl job list` still read every job.
- Plugin MCP servers per role: every listener and lane-console session gets `OPS_MCP_SERVERS`, the plugin MCP
  servers its agent definition and its subagents name in `tools:` (qualifier, project roles, Steven and the console:
  none; qa-kevin: semgrep; ops-builder and local-builder: context7, semgrep; ui-builder and ui-forge: also
  playwright and chrome-devtools). Devops stays ungated. The kit's gate (kit 0.20.1, `plugins/*/scripts/mcp-gate.sh`,
  in this repo since the kit moved here) starts only those, saving about 350-525 MB of RAM per headless session;
  unset means every server starts, so the owner's interactive sessions are unchanged. Takes effect after setup and a
  listener restart.
- `opsctl clean` frees the disk of finished jobs: it no longer skips the night while a job builds or a slot is
  held; such a job (slot, aux agent or `building` on the hub) keeps only its own branch and worktree, and a clone
  whose repo lock is busy is skipped (`busy`). Every clone a job uses gets `opsctl.managed`, and an unmarked
  `<work_root>/<repo>` that holds `.wt/<repo>` worktrees is marked and cleaned. This includes the controller
  checkout (e.g. ~/code/ops-controller): its local `ops/` branches now follow the usual rules (merged, done, or 14
  days stale after tagging); its checked-out branch and working files never change. Claude session folders of gone
  `<work_root>/.wt` worktrees go after 7 days untouched (owner sessions stay). A `.wt/<repo>` without a clone is
  logged as `orphan` and left.
- Builder auto-resume: a Builder that exits rc 0 with its work unfinished (job `building`, or `review` with a PR
  unmerged, no QA Kevin request pending and no auto-merge armed; no flag, open question or usage pause) is resumed in
  its session by the listener, at most 2 times in a row (slot state `resume` while it waits for build room); the
  third such exit leaves a dead slot and a `stalled` flag naming the cap. The builder kits now run the verifier,
  runner, reviewers, `verify.sh` and CI waits in the foreground and never end the turn with background work pending.
- Job estimate (hub contract v3.32, client 0.16.0): `opsctl job qualify` and `opsctl project put-sections` require
  `--estimate S|M|L|XL` and `--estimate-reason` (with `--estimate-basis` and `--estimate-low-confidence`); on an older
  hub's unknown-field 422 they retry once without it and print a note. New `opsctl job history` lists past jobs.
  The Qualifier, Project Qualifier and Project-Planner size every job; a project's planning job's bucket stands for
  the whole project. Needs the hub at v3.32 first.
- Projects phase 3 (hub contract v3.31, client 0.15.0): a per-lane project usage cap. The personal lane reads
  `project_usage_cap_pct`, the work lane the new `project_usage_cap_pct_work` (both default 50). When the lane's
  `plan` and `section` runs reach that share of this PC's weekly (`seven_day`) Claude usage, the listener claims
  with `exclude_projects` until the weekly reset (logged once, and once when lifted); `change` and non-project jobs
  keep flowing. New `Usage.weekly`, `opsctl/projectcap.py`, and hub client `claim_stage(exclude_projects=)`,
  `get_settings`, `runs_summary(since)`. Needs the hub at v3.31 first.
- `opsctl update` posts exactly two owner notices: `Kit update started on <device> (trigger <t>)`, then `Kit update
  completed on <device>` or `Kit update failed on <device>: <reason>` (the first failing item, one line, 400
  characters at most). A gate-skipped pass posts none, and a crash still closes as failed. A new fixable failure
  cause gets one devops board job (key `update-<user@host>-<cause id>`, recorded in `$STATE/update/causes.json`);
  Devops fixes it and re-runs `opsctl update --force` once. The same cause again sets HELPMEE, with no new job.
  Dirty or off-branch repos alone get no Devops. The listener runs Devops once per update board flag, and the
  console shows only the notices and a HELPMEE for update jobs.
- Projects phase 2 (hub contract v3.30, client 0.14.0): a project's plan job runs the new `project-planner` (Opus) in
  the Qualifier's slot, a section or change job runs `project-qualifier`, any other job the `qualifier` as before.
  New `opsctl project` (show, doc, put-doc, put-sections, change), scoped to the caller's job's project and role.
  New `project-scribe` (Sonnet) runs once per trigger: a merged project job, a failed section, an owner's sections
  edit. The owner starts the project with Start project in personal-planner; the hub then closes the plan job done.
- Qualifier pre-check: "design" is no longer a hard word. A prompt or title saying "Small UI change" stays Sonnet
  unless the job has related repos or a reject note; "system design", "ui-forge" and "redesign" give Opus.
- Standard Claude settings for every lane: the `claude-settings` setup step (so every update too) merges into
  `~/.claude/settings.json` the advisor off (`advisorModel` removed, `CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1`) and
  `modelSettings.<model>.autoCompactWindow` 250000 for Opus, Sonnet and Haiku 5.5. Other keys are kept.
- Claude usage limits: a Builder, Qualifier, Steven, Devops, QA Kevin or lane console run that stops on the usage or
  session limit (`usage.limit_hit`: a rejected rate-limit event or the limit message) is paused, not dead. Its job
  gets the hub's new usage flag (kind `usage`) and a progress note with the expected resume time; the same session
  continues about 2 minutes after the reset, ahead of new work. Pauses never cost attempts or aux tries and never
  raise stalled, Devops or HELPMEE. The listener sends `hit: true` with `near_limit`, so the hub emails the owner once
  per lane per limit period (needs ops-hub contract v3.28).
- `opsctl update` posts a "Kit update started" and a completion notice (completed successfully, partial, failed or
  skipped, with repo path, result and fix lines) as devops flags on one `update notices` job, so the owner sees them
  even when the restart ends the console turn. The console notice shows up to 400 characters of a flag reason.
- Required context: `.md` files in `~/.config/opsctl/context/` (per lane user) are listed in the Qualifier and Builder
  prompts; the Qualifier reads them and the Builder has its reviewers and verifier read them and reports the files.
- QA Kevin, a mandatory Opus final reviewer for every work-lane PR job (personal lane: new setting `qa_kevin`,
  default false). The Builder opens a draft PR, never merges by hand, and after green CI (and the critical gate)
  runs the new `opsctl job qa-request --pr --sha --results-file`. The listener starts `agents/qa-kevin.md` on the
  parked job; he reviews the whole diff for security, the lane's required-context files
  (`~/.config/opsctl/context/*.md`) and the test results, and records `opsctl job qa --verdict PASS|FAIL --pr --sha
  --findings-file` to the job and as a PR comment. A FAIL resumes the Builder with his findings; a PASS resumes it to
  run `opsctl job done`, which merges only with his PASS at the head (the listener's merge check and PLAN merge too;
  merged without it: one HELPMEE). New reserved progress entries `qa: request ...` and `qa: verdict=...`.
- Lane console event turns start only for jobs the console created (`created_by` `console:<lane>`) with drive AUTO
  and a state up to `awaiting_approval`. Every other hub event shows as a short listener-written notice in the
  chat (no model run, no usage) and is not carried into the next owner turn.
- Devops owns every CI/CD failure. The listener no longer raises a HELPMEE after `ci_fix_attempts` tries on a red or
  conflicting job PR: it re-flags Devops every time, with a back-off of 15 min * 2^(tries // `ci_fix_attempts`),
  capped at 4 h, reset when the PR goes green; a backed-off re-flag note names the next wait. The watchdog's CI quiet
  window grows to 5 h to match. devops.md has a playbook per fault (merge conflict incl. `CHANGELOG.md` keep-both, red
  check, flaky rerun, workflow fault via `fix-pr`) and clears its flag after every CI try; bigbosssteven.md routes
  CI/CD questions to Devops through the Builder (`opsctl job flag set --kind devops`), never HELPMEE.
- Chats (lane console and PLAN Qualifier chat) no longer relay tool calls: only text replies reach the hub, and
  the status line names the running tool without its command.
- PLAN jobs merge like AUTO jobs: after approval a PLAN Builder builds and merges by its mode (light: ready PR,
  merge on green CI; critical: draft PR, the gate, `opsctl job done`). `opsctl console allow-merge` is gone and the
  watchdog no longer exempts PLAN review jobs. PLAN jobs already parked in review with draft PRs are merged by the
  listener once CI is green (and the gate passes, for critical).
- ui-forge: Figma is required and the owner picks the art direction before the build. Every ui-forge job first runs
  an art-direction round: three direction briefs (director), their style-frame requests (assets), Figma style frames
  imported with the new `gen-import.mjs --frame` (never an asset), published on `ops/<job id>-directions` and the
  job's issue, then the new `opsctl job direction --round <n> --text ...` (builder, ui-forge jobs only) asks the owner
  (`ART DIRECTION (round <n>): ...`). A letter picks, anything else starts a new round; the build follows the pick and
  the critic checks it. `opsctl job imagegen` no longer falls back to code-made art: signed out it raises a sign-in
  HELPMEE (a fresh one once an answered one did not fix it), a failing check or `--failed "<error>"` raises a
  `HELPMEE (image generator failing)`, and it exits 3 so the Builder ends its turn. These HELPMEEs now park the job
  like any owner question (waiting slot, lease kept, no stall, resumed on the answer). Setup and the owner steps list
  Figma as required for ui-forge. Needs hub contract v3.26 (a lapsed lease with an open owner question keeps its
  attempts).
- Qualifier cost (about $1.08 a job): the advisor is really off for Qualifier runs. Its env sets
  `CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1`, since the `advisor` deny rule alone left the tool on (42% of the cost, the
  whole transcript sent uncached each call). Other roles keep it.
- Qualifier cost: tool output is capped (`BASH_MAX_OUTPUT_LENGTH` and `bashOutputMaxChars` 12000,
  `CLAUDE_CODE_FILE_READ_MAX_OUTPUT_TOKENS` 8000), deny rules keep it out of `~/.claude/projects` transcripts and the
  listener's run logs, and `agents/qualifier.md` asks for narrow reads (`grep -n`, `sed -n` ranges, `head`). Large
  tool results were about half its Opus cost (cache writes).
- Qualifier cost: a later stage (answers in, a restart, a PLAN chat turn) starts a fresh session seeded from the job
  (answers, progress, stored handoff as data; PLAN: the owner's earlier chat messages and its last reply) instead of
  `--resume`, which replayed the whole history (about 21% of the cost). Builders still resume.
- ui-forge, the large UI kit: a new hub Builder agent (`--agent ui-forge`, picked by the Qualifier for a new site or
  page or a redesign; ui-builder keeps small changes) that runs five fresh role agents (`ui-forge-director`, the only
  one with web and browser tools; `-assets`; `-builder`; the read-only `-critic`; the optional `-fx`) from the new
  skill `skills/ui-forge` (five rules, the clean room, one tier scheme: Tier 0 code-made, Tier 2 hosted, no Tier 1;
  references; zero-dependency Node tools: gen-import, asset-check, shoot, render, similar and gates, with per-page
  parallel shots). Art is generated only through the hosted Figma `generate_image` (claude.ai connector, free plan)
  and imported with `gen-import.mjs` (host allow-list, type and size checks, manifest entry). `opsctl job imagegen`
  and setup's `imagegen` step check the sign-in: signed out, one HELPMEE with the sign-in link that never parks the
  job (the listener and the watchdog skip it), and the job goes on with code-made art. curl and wget are denied in
  ui-forge sessions.
- The merge decision follows the job's qualified mode (AUTO: the Builder merges once checks pass; PLAN: the Builder
  opens the PR and leaves it), not a per-job question from the lane console. Until the hub has that field the console
  does nothing about merging. Supersedes #87.
- The lane console never pushes, opens a PR or commits in the owner's repos (both agents and the turn prompt): a
  repo change is a job (`opsctl console create` + `submit`). PC fixes stay allowed. Prompt rule only, not enforced.
- ui-builder is the small UI change kit: for a change to part of an existing UI it follows the new skill
  `skills/ui-change` (reuse the tokens and neighbouring components, no new colours or fonts, anti-slop rules, states
  and accessibility, before/after shots at 1440x900 and 390x844 with health checks, a five-line rubric, one fresh
  read-only review and one fix round) and loads emil-design-eng, web-design-guidelines, frontend-ui-engineering,
  accessibility-engineering and, with `components.json`, shadcn. A job that needs a new direction, a redesign or
  generated art stops with `opsctl job ask` recommending `ui-forge`. `opsctl setup` (and `opsctl update`) also
  enables the design plugins (kit-design, hallmark, design-and-refine, taste-skill, vercel-react-skills; marketplaces
  Nutlope/hallmark and 0xdesign/design-plugin are added when missing) and has a `skills` step that copies this repo's
  `skills/<name>/` to `~/.claude/skills/<name>/`.
- Critical PRs stay drafts until `opsctl job done`: a repo's own auto-merge workflow merged a ready critical PR on
  green CI before its gate in the first live check. `opsctl job review` refuses an open non-draft PR for a critical
  job, and `done` marks the draft ready right before its pinned merge. Builders open critical PRs with `--draft`.
- Builder v2: the hub Builders run the kit's dev-loop in a light or critical build mode. `opsctl job qualify` requires
  `--mode light|critical` (agents/qualifier.md says how to pick it). `opsctl job mode critical --reason` raises a
  building job's mode (hub v3.21); it is never lowered. `opsctl job review --review PASS|FAIL --verdict PASS|FAIL
  --sha <head> --pr <url>` records the critical gate as a fixed-format progress entry (a local job: no PR, no sha),
  and `opsctl job progress` refuses text in that format. In critical mode `opsctl job done` merges the PR itself,
  pinned to the head, only with review and verdict PASS at the head and green CI; `finish` needs the local gate. The
  listener does not complete a merged critical job without a passing gate (one HELPMEE instead). The prompt shows the
  mode and names dev-loop and code-principles as instructions. ops-builder, ui-builder and local-builder load
  dev-loop first and map its REPORT events to `opsctl job`; ui-builder adds the design auditor, and setup installs
  kit-design.
- Builder gaps (plumbing for builder v2). `opsctl job done` with one PR now checks it has landed, like the multi-PR
  path, and refuses while it has not (auto-merge pending: the listener finishes the job). ops-builder, ui-builder and
  local-builder have an explicit `tools:` list (with `Skill` and the `Agent` types builder v2 uses), no `model:` line
  (the job's tier is `--model`), load `kit-code:ponytail` and `kit-code:code-principles` with the Skill tool as their
  first action (a `skills:` line does not load a skill in headless `claude -p --agent`; ui-builder also loads the
  frontend-ui-engineering and accessibility-engineering skills, and declares the Playwright and Chrome DevTools MCP),
  and say when to use the kit-code skills. A local-builder's command carries deny rules for `<work_root>/.wt`, the
  legacy work root and the other jobs' folders in the state dir. Reversing "no plugins needed": `opsctl setup` (and
  `opsctl update`) has a `plugins` step that enables kit-code, kit-core and agent-skills at user scope; the kit repo
  is private, so a gh login without access gets a `next:` line.
- `opsctl update` and `opsctl setup` restart opsctl-listen whenever it runs older code than HEAD, even when the setup
  stamp already equals HEAD: the listener records its HEAD in `$STATE/listener-rev.json` at start, else its unit's
  start time is compared with the HEAD commit time. A pass run from a builder worktree updates the live checkout
  (opsctl-listen's `ExecStart`) and says so, or reports it unknown (`partial`). A no-op pass still restarts nothing.
- A job always has an agent and a tier. `opsctl job qualify` now requires `--agent` (ops-builder, ui-builder or
  local-builder; there is no default) and `--tier` (opus or sonnet) and refuses anything else before calling the hub.
  The listener does not start a Builder for an approved job with no valid agent or tier (no silent default): it posts
  a progress note and sets the `devops` flag. agents/qualifier.md says both are required, with a reason for each.
- Several Builders per repo: the new setting `max_builds_per_repo` (1-10, default 3) replaces the one-Builder-per-repo
  rule; `max_builds` stays the overall cap. Two jobs on one branch never run at once (a dead slot keeps its branch),
  and a restart or resume waits for room on its repos. Clone, fetch and `worktree add` on a shared clone run under a
  per-repo file lock (`<work_root>/.wt/.locks/<repo>`); a fetch that hits a git `.lock` file is retried. Set
  `max_builds_per_repo: 1` for the old rule. Deploy the hub that stops holding one job per repo with it.
- The Qualifier writes every handoff in one template (docs/handoff-template.md, based on Claude Code's best
  practices and GitHub spec-kit): Goal, Non-goals, Context, Constraints, numbered Steps each with a `Check:` line,
  Done when, Risks, Open questions. agents/qualifier.md embeds it word for word; `python3 tests/handoff_check.py
  <file>` checks a handoff against it. `opsctl job qualify` is unchanged.
- The lane console's `GET /console/pending` poll is adaptive: every 2 s for 5 minutes after the listener starts, a
  pending turn or a turn's end, else every 30 s (was always 2 s: about 43k hub requests a day per listener, close to
  Workers Free's 100k/day cap across two). An owner message after a quiet spell waits up to 30 s for its first reply.
- The listener's poll reads far fewer hub rows (D1 Free's 5M rows/day limit was hit): it lists `GET /jobs?open=1`
  (ops-hub v3.19: no done, failed or dead jobs), fetches a slot's closed job with one `GET /jobs/<id>`, falls back to
  the full list on a hub that answers 422, and backs off (60 s up to 5 min) while the hub fails. Deploy the hub first.
- Run and usage reports (ops-hub contract v3.18): the listener posts each agent run (qualifier, builder, steven,
  devops) and each lane console turn to `POST /runs` at launch and at reap, with token counts, cost, turns, duration,
  outcome and model only (`opsctl/runs.py`; cost is summed from the per-result `model_usage_since_last_result`, never
  from the session-cumulative totals), and pushes the PC's 5-hour and weekly usage windows to `PUT /usage/windows`
  every 5 minutes or on change. An old hub answers 404; that is logged and dropped, nothing blocks. Runs before this
  version are not counted. Needs no client bump.
- BigBossSteven answers the Qualifier's questions first (needs ops-hub contract v3.17). When a Qualifier asks and
  the job is `needs_answers`, the listener on the device that asked starts Steven once on the open owner questions
  (each at most once, rules.py matches skipped and left for the owner, the record saved across restarts). Steven
  reads the lane's board with the new read-only `opsctl job board [--job <id>]` and the repos from
  `<state>/qualify/<job>/steven` (no worktree), and answers with `opsctl job answer` (now also an open owner question
  of a `needs_answers` job; a HELPMEE stays refused). Answers are `answered_by: device:<id>` with a hub audit row; the
  Qualifier treats them like the owner's ("## Answers so far (owner or BigBossSteven)"). Unanswered questions stay
  open for the owner: no HELPMEE, no ask, no relaunch. Against an older hub the answer is a 403 and nothing loops.
- Three Builders: the Qualifier picks `ops-builder`, `ui-builder` or `local-builder` per job
  (`opsctl job qualify --agent`, default ops-builder, the why in its reasoning) and the listener starts
  `claude --agent <job.agent>` (none or legacy `builder` = ops-builder; an unknown agent fails the launch with a
  note). `agents/ui-builder.md` works design first and puts before/after screenshots (desktop and phone, via the
  browser MCPs) in the PR from an `ops/<job>-shots` branch. `agents/local-builder.md` changes no repo: it works in
  `<state>/local/<job>` and ends with `opsctl job finish --report-file report.md` (the report as progress, the job
  done with no PR); `review`, `done` and `handback` refuse a local job. All three share the `builder` role, so
  max_builds, repo locks, leases, the watchdog and questions are unchanged. Setup installs both new agents. No hub
  change needed (ops-hub's contract now documents the agents and a done with no pr_url).
- Lane console (ops-hub contract v3.16): the listener runs one long-lived Claude Code session per lane in its own
  thread (`agents/lane-console.md`, installed by setup like the other agents). It polls `/console/pending` every 2 s,
  runs a turn per owner message or hub event batch (`--resume` keeps the conversation), streams text, tool and status
  entries to the hub about once a second, honours stop, renews the turn token, and survives a listener restart.
  `opsctl console jobs|job|create|submit|approve|reject|cancel|flag|clear|answer` is the console's job board through
  the token routes; the token goes only into the console's env. Needs a hub with v3.16; no client bump.
- `opsctl status` is now one read-only view: listener unit state, each slot (repos, pid liveness), live builder pids,
  the last update, the count and last line of `outbox/dropped.log`, and the controller's git HEAD. `--json` prints
  one JSON document; `--hub` adds one read-only hub GET (without it the hub is never called). Its probes run
  concurrently under a 1.5 s deadline (a hung keychain or systemctl shows as unknown), and it always exits 0.
- Fix: a Builder that exits rc 0 with the job still building and every PR on the job branch merged now finishes
  the job `done` with that `pr_url` (it used to leave a dead slot for the watchdog). Open or missing PRs, a gh
  failure, or a non-zero rc keep the dead-slot path.
- Internal: `opsctl/listener.py` is split into modules under `opsctl/listen/` (no behaviour change; every
  import from `opsctl.listener` still works).
- Fix: a dead Builder slot (say a finished Builder whose job is in review) no longer locks its repos; only running
  and waiting slots do.
- Fix: the update gate (`opsctl update` and the listener's merge pass) counts only live slots (running or waiting).
  Held and dead slots, and `building` jobs held here, no longer block it.
- Work lane: a job repo whose owner is not `github.default` and has no `github.accounts` entry, or that is not found,
  falls back to `<github.default>/<name>` when that exists; otherwise the job fails at once with a clear note and
  nothing is cloned.
- Merged PRs finish jobs in any lane: the listener completes a review job `done` once gh shows all its PRs merged
  (work repos have no webhook), then runs one `opsctl update` pass scoped to the job's repos (`trigger: "merge"`,
  queue `$STATE/update/merge.json`) and posts the result to the job. Needs ops-hub v3.14 for the trigger and the note;
  an older hub refuses both and the pass still finishes. `opsctl update --merge-job <id>` / `--repo OWNER/REPO` by hand.
- `opsctl update`: every skipped repo carries a `fix` (commit or stash, or `git switch <default>`), is named in the
  summary and goes to the board (skipped_branch too).
- `opsctl update`: opt-in hub deploy (settings `hub_deploy`, personal lane): wrangler login check, D1 backup to
  `~/.local/state/ops/`, migrations, `wrangler deploy`, `/health`; it stops at the first failure with its fix.
- setup.sh: `--github OWNER/REPO=LOGIN` (repeatable) is passed to `./install.sh` in both lanes; the work lane's
  webhook step prints the manual hook setup for each work repo.
- Fix: a held Builder job (repo busy) no longer takes a build slot, so one running Builder plus one held job no
  longer blocks a third job on a free repo at `max_builds` 2. Held slots are capped at `max_builds`.
- Job attachments: a screenshot the owner attaches in the website chat is fetched by the listener into
  `$STATE/attachments/<job id>/` before the Qualifier or Builder starts (`OPSCTL_ATTACHMENTS`, also `--add-dir`);
  `opsctl job attachments` re-fetches. One 5 s attempt, never a retry loop; a failure only posts a progress note.
  The website is `planner_url` (settings) or `OPS_PLANNER_URL`; its Access service token `opsctl-planner` lives in the
  keyring (`opsctl planner-token set`). Setup creates the token and adds its id to `ACCESS_SERVICE_CLIENT_IDS`.
  The cleaner removes a final job's folder.
- Fix: `opsctl update` posting a needs-attention job to the board now sends the device's `lane`; before, the hub
  answered 422 "lane must be one of personal, work".
- Client 0.4.1 (the ops-hub CLI no longer cuts piped output at 64 KiB, which blinded the listener once `GET /jobs`
  passed that size). `opsctl setup`/`update` now reinstalls this checkout's own node_modules client when its version
  differs from the pinned one (before, an existing client was never upgraded).
- CI on hub job PRs: once a review job's Builder stops, the listener watches the PR's checks. A red PR that is
  behind its base gets its branch updated on GitHub (a merge, no force); one still red or conflicting gets Devops
  via the devops flag. Devops fixes it on the PR branch with `opsctl job ci-push` (plain push after
  `scripts/verify.sh`; no CI, env or secret files) or hands it back with `opsctl job handback`, and the listener
  resumes the Builder on the same branch. After `ci_fix_attempts` (settings, default 3) the owner gets a HELPMEE.
  A review job is no longer completed failed after `hold_dead`, and the watchdog does not stall one under a CI fix.
- Build slots: at most `max_builds` Builders per device (settings, default 2) and one per repo; jobs on other repos
  build in parallel, a job on a busy repo is held (lease kept) and started when it frees; Qualifiers no longer count.
- Multi-repo jobs: optional `related_repos` (up to 5) get a worktree each on the job's branch (`OPSCTL_WORKTREES`,
  `--add-dir`); `opsctl job review|done` take one `--pr` per repo, `done` waits until every PR is merged, and
  `opsctl job qualify --related-repo` records them. A hub without the fields gets single-repo jobs, as before.
- Devops: `opsctl job fix-pr` pushes a repo fix from `devops/<topic>` after `scripts/verify.sh`, opens the PR with
  auto-merge (squash) and logs it; it refuses main, force, env/key/secret/permission files and foreign repos. The
  Devops agent's commands deny force-push, `--no-verify`, pushes to main and `.env*` files.
- Job repos may be a bare name (`personal-planner`): resolved with the lane's `github.default` login; the job's hub
  note says which repo. setup.sh: restarts and checks the concierge (and offers to drop the old token drop-in), checks
  golem and `/api/health` after a website rebuild, and the finish table shows `email_to` from D1. `test_install` no
  longer depends on `node_modules/.bin/ops-hub`.
- `opsctl update`: one pass that brings the device up to date (pull `--ff-only`, re-run the installers of repos
  that moved, restart, health-check, roll back on a failed check, report). A weekly `opsctl-update.timer` runs it,
  and the listener runs it for a hub "update" command (contract v3.11, docs/update.md; the hub and website parts
  follow). Results go to the hub through the outbox and show in `opsctl status`; failures post one devops-flagged
  board job per device per day. `opsctl setup --no-pull` leaves the checkout as it is.
- Standalone: ops-controller no longer needs the old agent kit (`new_ai_setup`): no kit clone, setup.sh or plugins.
  Agents run straight from `~/.claude/agents`; job repos are cloned to `~/code/<repo>` (settings `work_root`) with a
  worktree per job; run state lives under opsctl's own state dir. `opsctl run` (v1) and `--kit` are removed; setup
  migrates a home set up by an earlier version (see docs/owner-steps.md).
- Devops can do web steps with no CLI or API in a Chrome profile the owner names per lane (job 65284186):
  `opsctl browser setup`, `opsctl browser check`, `opsctl browser allow` and `opsctl browser off` for the owner,
  `opsctl job browser` for a running Devops. Off until the owner sets it up. Only `github.com` at first; sign-in screens
  and every change go to the owner as `HELPMEE (browser ...)`, and Devops goes on after his answer. No new poll.
- UI reference library, part 1 (job 6da7e87f): `opsctl ui-lib search|show|pick|check|capture|add-own|root` and the
  first 27 entries (layouts, navigation, colors, libraries, animations) in `skills/ui-stages/library`. Screenshots and
  the owner's own sites stay on the PC, never in git. The capture tool refuses local and private addresses and obeys
  robots.txt. One owner step per PC: docs/owner-steps.md. No timer or poll. Kit 0.23.0 (ui-references points to it).
