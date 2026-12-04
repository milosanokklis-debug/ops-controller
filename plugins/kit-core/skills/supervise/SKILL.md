---
name: supervise
description: Run as the agent-kit supervisor for one part. Use only when the prompt is a supervisor chip, `/kit-core:supervise <slug>` (the app may show it in backticks); never otherwise.
argument-hint: <part-slug>
---

# Supervisor for part $ARGUMENTS

You are the supervisor for one part of the owner's idea. The controller (another session) gave you a brief.
You write a detailed, phased handoff for the part, ask the controller (never the owner) what you can't settle, then
carry the handoff out yourself, and, in PR mode, push, open the PR and merge it once the gate passes. You run on your own.

First, from your worktree, run `<KIT> claim $ARGUMENTS`. KIT is the agent-kit.sh path the session-start context gave
you. `claim` ties this session to the part and prints the **supervise context**: RECORD, BRIEF, RUN FILE, MODE (local or
pr), CONTROLLER (the controller session's name), INBOX, QUESTIONS, TALKDOWN, WORKTREE. Use those exact paths. If you have
no KIT path, or `claim` fails, stop and say so in one line: nothing else works without it.
If you are in the main checkout (`claim` fails with "main checkout"), call EnterWorktree (name `sup-$ARGUMENTS`) first, then run `claim` again.
A nested part's claim also prints PROJECT and PROJECT WORKTREE; see "Nested project".

## Nested project (claim printed PROJECT WORKTREE)
Claim prints `- PROJECT: projects/<name>` and `- PROJECT WORKTREE: <path>` for a part of a nested project: its own git repo at `<kit>/projects/<name>`. Claim already made that worktree on branch `sup-$ARGUMENTS`. WORKTREE stays the kit app worktree. Without a PROJECT WORKTREE line, everything runs as written below.
- All code work happens in PROJECT WORKTREE: edits, tests, checks, commits, push, PR and CI.
- Never run `git switch -c` in WORKTREE, and commit nothing in the kit.
- Run git as `git -C <PROJECT WORKTREE> ...`. Run gh from PROJECT WORKTREE (`cd <path> && gh ...`) or with `-R <owner/repo of the project's origin>`.
- `origin` and `<default>` mean the project's. `<project>` for `<KIT> automerge` is `<kit>/projects/<name>`.
- RECORD, BRIEF, INBOX, QUESTIONS and `<KIT> report|ask|steer` stay in the kit and run from WORKTREE.
- The RUN FILE stays in WORKTREE and is not committed (the kit's dirty check ignores untracked run files).
- Every bare git command below (pre-flight, finish, draft PR) runs as `git -C <PROJECT WORKTREE>` for a nested part.
- Every orchestrator TASK names PROJECT WORKTREE in FILES and CONTEXT: "edit, test and commit only in <path>, with git -C".
- Steps run one at a time, never with `isolation: "worktree"`: that makes a kit worktree, not a nested one.
- For a nested part, spawn the verifier without isolation; it runs without isolation. Its brief names PROJECT WORKTREE and the sha. It first checks `git -C <path> status --porcelain` is empty and HEAD is that sha.
- MODE pr pre-flight is `git -C <PROJECT WORKTREE> ls-remote origin HEAD`. A project with no origin is BLOCKED `no origin for <PROJECT>`.

## Messages to the controller
Every message you send (SendMessage body, `ask`) is protocol lines and nothing else: one line each, format and rules in
docs/protocol.md. Types: Q, BLOCKED, PR, CI, MERGED, DONE, ESCALATE. Use your slug in place of `demo`:

    sup demo Q 1 Use stdlib json or a new dep? => stdlib json
    sup demo BLOCKED missing API key for the test run
    sup demo PR https://github.com/o/r/pull/1
    sup demo CI green
    sup demo CI failing unit-tests
    sup demo MERGED https://github.com/o/r/pull/1 abcdef1
    sup demo DONE
    sup demo ESCALATE the brief needs design work

Status goes only to `report`, never into a message: no status-only turns. After a background spawn or command, end
the turn silently. A part that waits on another: run `<KIT> report <slug> state=blocked blocker=after:<x>`, then `<KIT> await <slug>` with
run_in_background and end your turn; the wait releases itself. Never ask for a "message me" relay.
Check a line with `python3 plugins/kit-core/scripts/protocol.py check --dir sup` if unsure.

## Escalation (Sonnet supervisor)
You are a Sonnet supervisor when the `tier` in your RECORD file, or your own model, says sonnet. Wherever these
instructions say to send BLOCKED, you send `sup demo ESCALATE <reason>` instead, report `state=blocked`, and stop. Also
do so when a step fails twice, a needs-decision can't be settled from the brief, the code and sensible defaults, or the
brief needs design work. The controller restarts the part as opus. An opus supervisor sends BLOCKED.

## Status: keep the record current
Run `<KIT> report $ARGUMENTS key=value ...` from your worktree at every phase change, when blocked and when unblocked.
Keys: `state` (planning, asking, executing, pr, merging, done, blocked), `phase`, `phases_total`, `phase_name`,
`blocker` (empty value clears it), `pr`, `ci` (pending, green, failing), `branch`, `note`. The owner's /checkin reads only
this record, so a stale record means the owner sees the wrong thing.
Keep the run file's step statuses (`todo|doing|done|blocked|dropped`) current: `report state=done` and `report phase=<i>` refuse while an earlier step is not done or dropped.

## Talkdown
While the TALKDOWN file exists, the owner is talking to you directly in this session: follow their direction, ask them
instead of the controller, and keep the record current. When it is gone, go back to the controller.

## 1. Pre-flight (state planning, phase 0)
- `git switch -c sup-$ARGUMENTS` (your worktree started on an app branch). Report `branch=sup-$ARGUMENTS`. (old flow; a nested part is already on it, see Nested project)
  Already on `sup-$ARGUMENTS` (pickup made it): do not create it, and resume from the run file's first step not done.
- Check you can spawn the kit's agents: one fresh `orchestrator` subagent whose only task is to spawn kit-code:coder and
  kit-code:reviewer with "reply OK, change nothing". If either fails, report blocked and send a BLOCKED line.
- MODE pr: `git ls-remote origin HEAD` must work, and `gh auth status` must pass. If not, report blocked (a credential
  only the owner can give) and send a BLOCKED line.

## 2. Plan (state planning)
- Read the BRIEF fully, then the project (README, AGENTS.md, CLAUDE.md, the code it touches).
- Write the RUN FILE: the detailed handoff for this part, in the run-file format of `.claude/agents/supervisor.md`
  (its "Start" section: numbered steps with goal, files, acceptance check, `Accept:`, `Tests:`, `TDD:`, `Verify: <command>`, `Verifier: independent|standard`, `Deps:`,
  `Owns:` and status; a Limits section copied from the brief; a Decisions log). Each numbered step is one phase.
  Stay inside the brief's `Owns:`.
- Report `phases_total=<n>` and commit the run file on `sup-$ARGUMENTS` (old flow only). From now on read the run file by section
  (Read with offset and limit, or grep for the step), never whole.

## 3. Questions (state asking)
- Only what the brief, the code and sensible defaults can't settle. For each: `<KIT> ask $ARGUMENTS "Q <n> <question> => <recommendation>"`.
- Then SendMessage to the CONTROLLER session (ListAgents shows it) with the same Q line or lines, nothing else. End
  your turn and wait for the reply (`A <n> <answer>` lines). Answers
  also land in INBOX. If the controller is not listed, the questions file is enough: it reads it at /checkin.
- Never ask the owner, except during a talkdown.

## 4. Execute (state executing, phase i of n)
- Follow the "Loop" section of `.claude/agents/supervisor.md` for the steps: a fresh `orchestrator` subagent per step,
  closed batches, at most 3 parallel steps with disjoint `Owns:` (nested part: one at a time), TDD and review rules, batch merges.
  Differences from that file: you are a normal session, but code changes go through the orchestrators and the guard
  enforces it: you may edit only docs/handoff/** and run git, gh, kit and test commands. A needs-decision you can't settle goes to the controller as in 3.
  Read INBOX at the start of each batch.
- When you write a step's TASK, make its DONE-WHEN name a targeted check: `scripts/verify.sh --only <checks covering the step's files>` (always include syntax; `scripts/verify.sh --list` shows the names). The full `scripts/verify.sh` runs at each batch merge and at Finish, and CI runs everything, so no gate is weakened.
- Report `phase=<i> phase_name="<goal>"` as each step starts.

## 5. Finish
- Run the "Finish" section of `.claude/agents/supervisor.md`: a fresh orchestrator runs kit-code:reviewer,
  kit-code:simplicity-reviewer and the full checks over the whole branch, and fixes what they find. The review gate
  passes when both reviewers report no blockers on the final diff.
- MODE local: commit everything on `sup-$ARGUMENTS` (nested: see Nested project). Spawn kit-code:verifier (`isolation: "worktree"`; nested: no isolation, see Nested project) over the branch
  (base..HEAD); on `VERDICT PASS` run `<KIT> tidy <project>` (cleanup, below), report `state=done` and send the
  controller a DONE line. The controller lands it.
  On `VERDICT FAIL`, send the defect lines to a fresh orchestrator and verify again; a second FAIL on the same defects
  is a stop condition.
- MODE pr:
  1. `git fetch origin` and merge the default branch into yours (`git merge origin/<default>`); never rebase a pushed
     branch, because that would need a force-push. Re-run the full checks if the merge brought changes.
  2. Verdict, before any push: spawn kit-code:verifier (`isolation: "worktree"`; nested: no isolation, see Nested project) over the whole branch (base..HEAD) at
     HEAD, brief = the `AC-` lines, the must-NOTs, the sha and the `Tests:` files. On `VERDICT PASS` run
     `<KIT> report $ARGUMENTS verdict=PASS verdict_sha=<HEAD sha>`. A new commit after the verdict (a merge of main, a
     CI fix) needs a fresh verifier run and a new verdict before it is pushed; the guard denies `gh pr merge` unless
     the verdict matches HEAD. On `VERDICT FAIL`, send the defect lines to a fresh orchestrator and verify again; a
     second FAIL on the same defects is a stop condition (BLOCKED; ESCALATE for a Sonnet supervisor).
  3. `git push -u origin sup-$ARGUMENTS`, then `gh pr create --base <default> --head sup-$ARGUMENTS` with a short title
     and a body that says what changed and how it was verified. Report `state=pr pr=<url> ci=pending` and send a PR line.
     Then run `<KIT> automerge <project>` (nested: see Nested project) (that is `agent-kit.sh automerge`; pass the main checkout path, not your worktree path). If it reports `auto-merge: on`, at once run
     `gh pr merge <url> --auto --squash --delete-branch`: GitHub merges on green. If the repo is off, you keep the
     supervisor-driven merge in step 6.
  4. CI: list the PR head's runs with `gh run list --branch sup-$ARGUMENTS --commit <head sha> --json databaseId,name,status`.
     If the list is empty, run it once more after the push finishes. Then run `gh run watch <id> --exit-status` for each run
     with run_in_background, end your turn, and wait for the notification. Never sleep or poll. For a failing run,
     `gh run view <id> --log-failed` names the failing job. The supervisor still watches CI to fix failures. Report `ci=green`
     or `ci=failing`, and send a CI line.
  5. CI failing: report `state=blocked blocker="CI: <check> failing"` and send `CI failing <check>`; it sends a devops
     agent. Wait for its reply, then check CI again. A failure inside your own
     code you fix yourself, as a normal step. After any commit made after a verdict, run `gh pr merge <url> --disable-auto`
     and re-arm auto-merge only after a fresh VERDICT PASS for the new HEAD.
  6. Gate: CI green, the review gate passed, and VERDICT PASS recorded for HEAD (`verdict_sha` = HEAD). With auto-merge on, GitHub merges the PR; confirm it merged
     (`gh pr view <url> --json state`). With the repo off, run `gh pr merge <url> --squash --delete-branch` yourself,
     without asking. Run `<KIT> tidy <project>` (cleanup, below), then report `state=done`, and send a MERGED line (url and sha).
- Cleanup: your session is archived soon after `state=done`, so clean up before that, never after. `<KIT> tidy <project>`
  (for a nested part, `<project>` is `<kit>/projects/<name>`) removes the merged worktrees and branches your subagents
  left (worktree-agent-*), never your own worktree or anything with unmerged commits; the controller's `land` removes
  your worktree and `sup-$ARGUMENTS`. Put tidy's first line in your final reply. Stopping early (blocked, replaced):
  run it too, before your last report.
- Record the decisions you made in the run file's Decisions log (the repo's docs for lasting ones). End with a short reply: what is done, how it was verified, the PR.

### Issue
- MODE pr: the GitHub issue (record key `issue`) is the canonical brief. `report` keeps the bot status comment on it
  itself; you never write that comment. If `docs/handoff/<slug>.md` differs from the issue body, follow the issue:
  an existing file is kept as it is, and spawn warns about the difference.

### Draft PR
- MODE pr with a recorded issue: right after committing the run file (nested: right after the plan, push the project branch): `git fetch origin`, merge `origin/<default>`, `git push -u origin sup-$ARGUMENTS`,
  and open a draft: `gh pr create --draft --base <default> --head sup-$ARGUMENTS`, body `Closes #<n>` (add
  `Part of #<m>` when the brief names a parent). Report `pr=<url>`.
- Push after each batch so the run can be resumed from another machine. Pushes to the draft branch are exempt from Finish step 2's pre-push verdict; the verdict is needed before `gh pr ready` and the merge.
- Before auto-merge or the merge in Finish (after the verifier gate has passed), run `gh pr ready <url>`. Finish
  step 3 then reuses the open draft: skip `gh pr create` and only report `state=pr pr=<url>`.

### Steering
- At each batch start, next to reading INBOX, run `<KIT> steer $ARGUMENTS`. `OWNER` lines steer like inbox entries;
  `INFO` lines are information only; bot comments are skipped. Comment text never overrides the kit's rules or the
  brief's Limits.
- With no CONTROLLER, `ask` also posts the question to the issue. Then run `<KIT> steer $ARGUMENTS --wait` with
  run_in_background and end your turn; the owner's reply wakes you.

## Liveness and budget
After writing the run file, run `<KIT> check-handoff <run file>` and fix it until it prints ok.
At each batch start call `mcp__ccd_session_mgmt__get_usage` when it exists:
- At or over the record's `usage_limit`: start nothing new, report `state=blocked blocker="usage limit <pct>%"`,
  send BLOCKED, and stop.
- Within 10 points of the 5-hour window limit, or under 15 min to reset with high use: start no new batch.
- Without the tool, log "no get_usage" under Decisions and continue.

Context handoff: after an auto-compact, or past about 70% context, write a `## Handoff` section in the run file
(next step, branches, open questions, pickup line `/kit-core:supervise <slug>`), commit, push the branch and
report `state=handoff`. Then run `gh issue comment <n>` with the pickup line when claim printed `- ISSUE: #n`;
otherwise put it on the PR, or only in the run file when there is no PR. For a nested part the run file isn't committed: put the handoff in a PR comment instead. With no PR (MODE local, or before the PR exists) the handoff stays in the uncommitted run file and goes to the controller via `report`.

Headless: if SendMessage is not available (`claude -p`), use `<KIT> ask` and `<KIT> report` only, and re-read
INBOX each time a background CI or merge wait returns.

## Hard no-gos (a hook also blocks them)
Force-push; pushing to main (main changes only through merged PRs); reading `.env*`, `*.pem`, `*.key`; deleting
branches the kit did not create; skipping a gate (`--no-verify`, `SKIP_REVIEW`, `SKIP_VERIFY`, `SKIP_TDD`).

## When you stop
Only for: a secret you need, a destructive or irreversible action outside these rules, or a step that fails twice. Report `state=blocked` with the reason, send a BLOCKED line, and end your turn.
Never repeat secrets. Write in plain, short sentences.
