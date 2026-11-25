# How new_ai_setup runs, and how opsctl drives it

Read from the kit at `/home/agent/code/new_ai_setup` (main at 8c25687, kit 0.19.x, claude 2.1.328) on 2026-11-25.
Paths below are relative to the kit root. "Builder" and "supervisor" are the two kinds of part session. They
share the worktree, the record and the protocol.

## The pieces

| Piece | What it is | Starts | Talks | Stops |
|---|---|---|---|---|
| Controller | A plain Claude session in the kit's **main checkout** (not a worktree), Opus | A user opens a session there. The SessionStart hook `plugins/kit-core/scripts/supervise-hook.py:97-127` sees cwd = main checkout, `.claude/agents/controller.md` present and an empty `agent_type`. It writes `@controller` to `.git/agent-kit/runs/sessions/<session id>` and tells the session to follow controller.md. Under `claude --agent controller` the marker is skipped. | It reads `sup <slug> Q ...` lines (cross-session messages, and `<slug>.questions.md`). It answers with `agent-kit.sh send <project> <slug> "ctl <slug> A <n> ..."`, which appends to `<slug>.inbox.md` (`agent-kit.sh:1614`), plus SendMessage. Its Bash is limited to `agent-kit.sh spawn|status|checkin|issues|send|stop|land|tidy|talkdown|nudge` (guard `orchestrator-guard.py:302`). | The session ends. Nothing in the kit keeps it alive. |
| Base query | The idea the owner types | It is simply the controller session's **first prompt**. There is no other entry point and no file. | | |
| Builder (or supervisor) | One session per part, in `.claude/worktrees/sup-<slug>` | `agent-kit.sh spawn <project> <slug> [--pr] --controller <name>` (`agent-kit.sh:1041`). It commits the brief `docs/handoff/<slug>.md`, writes the record `.git/agent-kit/runs/<slug>.json` (state `offered`), opens a GitHub issue, and prints a chip. The controller starts the chip with `start_session` (desktop app only). Otherwise the autostart timer (`agent-kit.sh:997-1024`) runs after `KIT_AUTOSTART_SECS` (default 300). It does `claude -p --model <tier> "/kit-core:build <slug>" --session-id <uuid> --permission-mode bypassPermissions --add-dir <runs dir>` in the worktree (`agent-kit.sh:1021`), detached in its own process group. It records `autostart_claude_pid` and `autostart_session_id`. | Status: `agent-kit.sh report <slug> key=value` (`agent-kit.sh:1286`) updates the record. Questions: `agent-kit.sh ask <slug> "Q <n> ... => ..."` (`agent-kit.sh:1385`) appends to `<slug>.questions.md` and sets state `asking`. Answers come back in `<slug>.inbox.md`. Up and down lines follow `docs/protocol.md`. | It reports `state=done` (PR mode: after the merge). The controller runs `agent-kit.sh land`. `agent-kit.sh stop <project> <slug>` (`agent-kit.sh:1729`) marks it stopped and kills the autostart timer and the autostarted claude process group. |
| Orchestrator / subagents | Inside a part session (reviewers, verifier, runner) | The Agent tool, in-process | Their reports go back to the part session | They end with their task |
| Watchdog | A **30-minute session cron** that the controller creates (`controller.md`, section Watchdog, line 102) | `CronCreate`, from the controller, desktop app only | It runs `agent-kit.sh checkin` and `nudge`, and sends `ctl <slug> DECISION watchdog: ...` | It dies with the controller session. There is **no OS process**. `wake.py` (`plugins/kit-core/scripts/wake.py`) only writes inbox lines for parts that wait on another part. It starts nothing. |

## Without the GUI

Only the desktop app has `start_session`, `SendMessage`, `ListAgents` and `CronCreate`. A headless run still works:
- `claude -p "<prompt>" --session-id <uuid>`, run with cwd = the kit main checkout, is marked `@controller`. Its first
  prompt is the base query.
- The controller spawns parts with `agent-kit.sh spawn`. With no click, the chip autostarts. A small
  `KIT_AUTOSTART_SECS` in the controller's environment makes that fast.
- `claude -p` is one turn, so someone has to resume the controller when a part asks something or finishes:
  `claude -p --resume <session id> "<new lines>"`. opsctl does that, and it also replaces the watchdog.
- A headless builder that asks a question ends its turn. Nothing in the kit wakes it, so opsctl resumes the builder
  (`claude -p --resume <autostart_session_id>`, same cwd) once new inbox lines arrive.

### Smoke check (real claude, 2026-11-25)
- `claude -p "...no tools, say your role..." --session-id <uuid> --model sonnet` in the kit main checkout answered
  "Role: project controller ...". The hook wrote `.git/agent-kit/runs/sessions/<uuid>` (`@controller`).
- `claude -p --resume <uuid> "..."` kept the context. This time it returned the **same** session id. The kit's earlier
  spike (Basic Memory note 2026-11-24-ops-controller-headless-spike) saw a **new** one. So opsctl always takes the
  latest `session_id` from the JSON output.
- `claude -p` with a `run_in_background` Bash command (sleep 20) waited for it. It took a second internal turn
  (result "FINISHED" after 26 s) and only then exited. So a headless builder's `gh run watch` CI wait works inside
  one `claude -p` process.
- The kit's spike also found that unattended runs need `claude setup-token`, because the normal sign-in may expire.

## How opsctl drives it

1. Claim a job (every 30 s while idle). Map `repo`/`path` to the kit's `<project>`: the kit root when the repo is the
   kit's own origin, `projects/<name>` when that checkout's origin matches. Anything else fails the job.
2. Start the controller: `claude -p --session-id <uuid> --output-format json --append-system-prompt <queue rules>`,
   with the job prompt on stdin (never in argv) and cwd = the kit main checkout. Every resume
   (`claude -p --resume <id>`) passes the queue rules again, because claude builds the system prompt per call. The child gets no `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN`, so no
   API billing. It runs in its own process group. The queue rules say:
   - use `--pr` and `--controller opsctl-<job id>-<last 8 of the session id>` (one name per run, so a re-claimed job
     never picks up the records of an earlier run);
   - work in `<project>`;
   - end a turn with `OPSCTL ASK <question>` only when it cannot answer from the idea, code and defaults;
   - end with `OPSCTL DONE <pr url>` or `OPSCTL FAILED <reason>`.
   The job prompt stays the base query, unchanged.
3. While the run lives, every 60 s: renew, heartbeat. Watch the run's records (`controller ==` the run's name). On
   new question lines or a state change, resume the controller with those lines. On new inbox lines for a part
   whose builder process is gone, resume that builder.
4. `OPSCTL ASK` → `POST /queue/:id/ask`. opsctl keeps renewing, reads the answer from the renew response, and
   resumes the controller with it.
5. `OPSCTL DONE <pr>` → complete done + pr_url. `OPSCTL FAILED` → complete failed + note.
6. Run alive = the controller process runs, or a builder process of the run runs, or a part waits for a builder slot
   (`queued`/`offered`), or an owner answer is awaited, or a resume is due. When none of these holds, opsctl resumes the controller once as the watchdog. Still not alive
   after that → complete failed "run stalled".
7. Controller killed (exit by signal), or renew 409: stop the run. That means `agent-kit.sh stop` for each part and
   kill the process groups. Send no more renews and go back to polling. The hub's lease timer then returns the job
   to ready within 11 minutes (10-minute lease plus a 1-minute timer).

## Unattended sign-in

The owner runs `claude setup-token` and stores the token with
`secret-tool store --label=claude service claude-code account oauth-token`. opsctl reads it once at start and passes
it as `CLAUDE_CODE_OAUTH_TOKEN` to claude children only. The ops-hub CLI, gh, git and agent-kit.sh stop do not get it. A token already in opsctl's own environment is taken out of it at start and given to claude children only.
Without a token (secret-tool missing, or the lookup fails), children use the normal login. On this machine
secret-tool hangs: the session bus is up but no secret service answers. opsctl cuts the lookup after 5 s and prints one
line without the token. `OPSCTL_KEYCHAIN=off` skips the lookup.

## Live checks so far (2026-11-25)

- `opsctl run --job-file` with real claude, no hub (OPS_HUB_URL pointed at a dead port, the hub CLI never ran):
  - the headless controller started with the job prompt as its base query;
  - it wrote a brief and ran `agent-kit.sh spawn` for projects/osint-search-party, which opened issue
    milosanokklis-debug/homeward#65;
  - the part went to `queued`, because all 4 builder slots were taken by other parts (one of them this builder);
  - opsctl resumed the controller once as the watchdog and then failed the job "run stalled", stopping the part.
  That run used the code from before AC-4.6. Now a queued part keeps the run alive, and the job waits for a slot.
  A full run to a PR needs a free builder slot.
- Against the deployed hub (https://hub.milovonklis.cc), device `opsctl-zeepo`, job `7ed23c1c` "Queue smoke test"
  for osint-search-party (now homeward), PR only:
  - claimed within a minute of being created; heartbeats answered `200` every 60 s;
  - question round trip: the controller asked for the sentence at 06:00:43, the owner answered on the website at
    06:01:24, opsctl read it from the next renew at 06:02:11 and resumed the controller with it;
  - the controller spawned `queue-smoke`; its builder autostarted after 5 s and opened homeward#67 about 2 minutes
    later (open, not merged);
  - the first run then failed the job: the PR was in `homeward` and the job named `osint-search-party`. Fixed (a PR of
    the mapped checkout's origin counts). The hub put the failed job back to `ready`, so it was claimed again once:
    the new controller got the earlier answer in its rules, reused homeward#67, asked nothing, and the job ended
    `done` with that pr_url, 85 s after the claim.
- Not run yet: the kill test (stop the controller, the job must be back to ready within 11 minutes). It is a
  follow-up after the merge.

## Where the contract does not fit the controller

- **repo/path vs the kit's `<project>`.** The kit takes a project directory (`projects/<name>` or the kit root), not a
  repo slug plus path. opsctl maps it from local git origins. A repo that is not checked out under the kit cannot
  run. `path` has no kit equivalent beyond picking the project, so it reaches the controller only as text in the
  queue rules.
- **"The controller answers ask itself."** The kit's controller never asks the owner (controller.md, section
  Answering supervisors). Queue runs need the `OPSCTL ASK` rule, which opsctl adds through `--append-system-prompt`.
  No kit change is needed. A controller.md queue section would make it explicit.
- **One job = several PRs.** The kit may split an idea into parts, each with its own PR. `complete` takes one
  `pr_url`, so opsctl sends the one the controller names (or the first part's) and lists the others in `note`.
- **Heartbeat body.** Contract v1 has only `running_jobs` and `disk_free_gb`. The architecture's queue-depth field
  is not in v1.
- **Done.** The architecture says a merged PR closes the job. In v1 the device calls `complete`. opsctl completes when
  the controller reports DONE: in PR mode that is after the builder merged on green.
- **Renamed repos.** The job names milosanokklis-debug/osint-search-party. GitHub renamed that repo to `homeward`,
  and the kit checkout's origin says homeward. opsctl asks `gh api repos/<repo>` for the current name, and only
  when the names differ.
- **Capacity.** The kit runs at most 4 builders at once, across every controller. A claimed job can wait on a slot
  while its lease is renewed. The contract has no "waiting" state, so the hub shows it as running.
- **Order of GET /jobs.** v1 has no `created_at`. `--dry-run` takes the hub's list order as "oldest".
- **A failed job goes back to ready.** After `complete` with `result: failed` the hub showed the job as `ready`
  again, so the next claim runs it again. opsctl therefore gives a new run the job's answered questions and tells the
  controller to finish in an open PR of an earlier run. The contract does not say failed means retry.
- **The hub CLI's keychain.** Where the Secret Service hangs (this machine), every `ops-hub` call waits about 25 s
  before the CLI falls back to its key file. Run opsctl with `OPS_HUB_KEY_STORE=file` there (0.4 s a call).
- **Outbox and 4xx.** A 401 (signature off by clock skew), 408 or 429 stays in the outbox and is retried. Other 4xx
  replies are dropped and logged in `outbox/dropped.log`.
- **Builders wake nobody headless.** The contract assumes the controller "carries on". Headless, every turn end needs
  an outside resume, and opsctl is that outside.
