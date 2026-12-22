---
name: dev-loop
description: >
  The build loop every agent-kit builder runs for one part or job, in two modes: light (one agent, self-review
  checklist) and critical (independent reviewers and verifier, gate enforced in code). Same loop for the kit and the
  hub; only reporting differs (REPORT events through an adapter). Loaded by the kit builder and the hub builders.
---

# dev-loop

One loop, two modes, two adapters. Code rules come from the `code-principles` skill; load it with this one.

## Inputs
- The brief (kit: `docs/handoff/<slug>.md`; hub: the job's handoff). Its acceptance lines (`AC-n.m`), owned
  files and must-NOTs are the contract.
- The mode: `light` or `critical`. Kit: the record's `build` key (claim prints `- BUILD:`). Hub: the job's mode.
- Your model tier is separate from the mode. Keep the tier you were started on.

## Reporting: REPORT events
The loop emits six events. Write them through your adapter; never invent other channels.

| Event | Kit adapter (agent-kit.sh, protocol lines to the controller) | Hub adapter (opsctl, job board and issue) |
|---|---|---|
| `REPORT progress <text>` | `agent-kit.sh report <slug> state=... phase=... note=...` (no message) | `opsctl job progress ...` |
| `REPORT ask <text>` | `agent-kit.sh ask <slug> "Q <n> <question> => <recommendation>"`, and the same `sup <slug> Q` line to the controller | `opsctl job ask ...` |
| `REPORT review <text>` | `report review=self\|PASS review_sha=<HEAD>`, and `verdict=PASS verdict_sha=<HEAD>` for critical | `opsctl job review --pr ... --review ... --verdict ... --sha ... --proof-file <file>` |
| `REPORT followup <finding>` | `gh issue create --label agent-finding` with the fields below | `opsctl job followup ...` |
| `REPORT done <text>` | `report state=done`; `sup <slug> PR\|CI\|MERGED\|DONE` lines | `opsctl job done` (local work: `opsctl job finish --report-file ...`) |
| `REPORT blocked <text>` | `report state=blocked blocker=...`; `sup <slug> BLOCKED` (a Sonnet builder: `ESCALATE`) | `opsctl job flag ...` |

Raising the mode is a progress event: kit `agent-kit.sh report <slug> build=critical reason=<why>`; hub
`opsctl job mode critical --reason <why>`. The mode only goes up, never down. The hub agent file gives its exact
flags; the kit's are in the build skill and docs/builder-flow.md.

Follow-ups: a finding you do not fix (yours, a reviewer's, one in other code) becomes a GitHub issue through
`REPORT followup`; it is never only a line in the PR or the report. Every issue has the path:line, what goes wrong and when,
the proof, a suggested fix, the source PR or job, and the label `agent-finding` (`gh label create` it once when missing).
Local work: look for an existing open issue with that label on the same finding first and link that one. No
secrets, private data or host names in an issue. A security finding in a public repo gets no issue and no line in the
PR: tell only the user (the hub command files it privately); unsure means security. The PR's follow-up list links
the issues. A PR that fixes an `agent-finding` issue says `Closes #<n>`.

Proofs (hub, a handoff with `Proof:` lines): the evidence of each step is recorded on the job, not only told. Step 3's
failing run is `opsctl job proof run --step <i> --kind test-red -- <cmd>`, step 4's passing run `--kind test-green`,
step 5's lint and typecheck `--kind lint|typecheck`, each Done-when item `--step done:<j>`, green CI `opsctl job proof
add --kind ci --link <run url>`, and step 6's checklist (critical: the simplicity-reviewer's reply) `--step
simplicity`. Proofs count at the PR head only; `opsctl job proof check` names what is missing, and `qa-request`,
`done` and `finish` refuse until it is clear. The hub agent file gives the exact flags.

## Scripts
Two scripts ship in this plugin's `scripts/` folder: `${CLAUDE_PLUGIN_ROOT}/scripts/tdd-check.py` and
`${CLAUDE_PLUGIN_ROOT}/scripts/check-diff.py`. Run them with `python3`, from the repo's work tree. If the
variable shows unexpanded (you read this file by path), the folder is `../../scripts` from this file. In the kit,
`agent-kit.sh tdd-check ...` runs the same tdd-check.
- `tdd-check.py <red-sha> --tests <f1,f2> [--run "<test cmd>"]`: the red commit holds only the test files; with
  `--run` the tests fail at red (in a temporary worktree); the tests are unchanged since red. Prints `ok` or
  `FAIL <reason>` lines.
- `check-diff.py <base>`: lists what the work tree adds since its merge-base with `<base>` (untracked files too) that needs a decision: `comment <file>:<line>`,
  `suppression <file>:<line>`, `dependency <file>: <name>`, and what it removes from tests: `test-removed
  <file>[:<line>]` (a deleted test file, or a removed assertion or test definition). Prints `ok` when there is none. Exit 0 clean, 1
  findings, 2 usage.

## The loop (both modes)
1. **Ground.** Read the brief and the code it touches: callers, tests, existing helpers. Write one line: the goal and
   the smallest change that meets it (the feature or fix; step 4b improves what it touches).
   - Critical: also list the callers of every file you will edit, in the run file or progress log, before the
     first edit.
2. **Shape.** A few lines in the plan: data shape and the caller-side interface. Light: skip for pure copy, config
   or docs changes.
   - Critical: required for every step. For an uncertain shape, two options and the pick. Any new layer, option
     or dependency gets one line: `complexity justified because ...`.
3. **Test first.** For each behaviour step: write the tests from its `AC-` lines (each test names its AC id), commit
   them alone (`test: <AC ids> (red)`), run `tdd-check.py <red> --tests <files> --run "<cmd>"` (must fail on an
   assertion, not a syntax or import error), record `Red: <sha>`. Docs, copy and config-only steps note
   `TDD: exempt (<reason>)`.
4. **Implement** the smallest change for the feature or fix (step 4b comes after) under code-principles, never
   touching the test files. Then
   `tdd-check.py <red> --tests <files>` (no `--run`) must print `ok`. A wrong test gets its own new red commit,
   never an edit in the green commit. The same premise fails twice: write the premise down and test it before a
   third fix.
   - Critical, risky step (the brief's `Risky:` areas, auth, secrets, money, deletion, migrations, deploy, guards,
     hooks): one fresh correctness reviewer on that step's diff before the next step.
   - Critical, risky step with branching logic: **mutation check.** Change one line of the new logic (flip a
     condition, drop a call), confirm a test fails, revert. Record the result in the run file.
4b. **Improve.** Once, after the last step is green and `tdd-check.py` printed `ok`, before step 5: read each changed
   code file against code-principles rule 14.
   - Code that tests do not cover: first commit tests that pass on the current code, in a file no red commit lists
     (else `tdd-check.py` reports changed tests). Never edit a file a red commit lists: its problems are follow-ups.
   - Commit improvements apart from the feature or fix (`refactor: ...`) and run the tests after each; drop one that
     breaks something and cannot be fixed quickly.
   - An improvement that alone would trigger an escalation to critical stays a follow-up.
   - Result: the PR body (local work: the report) gets a short `## Improved` section: what was improved per file, or
     "Nothing needed improving" with the files looked at, then the follow-ups: each one filed with `REPORT followup` and linked.
5. **Self-clean.** Run the repo's formatter, linter, typecheck and tests (kit: `scripts/verify.sh` when it exists).
   Run `check-diff.py <base>`. Remove or reshape each finding, or keep it with its keep-list reason
   (code-principles). Never delete or weaken an existing test: undo each `test-removed` finding, or keep it only
   when the brief's `Do not undo` or `Carry forward` line names that test as ported, and write the new test's name
   next to it in the run file. Critical: the check-diff output goes to the reviewers. Run tests and builds under
   `nice -n 10` with `OPSCTL_CHECK_JOBS` workers (opsctl sets it; vitest, make and cargo read it) and never start
   extra parallel test runs. A new loop, poll, cron or query: state its reads per day (code-principles rule 13).
6. **Self-review.** Read the whole diff once against code-principles' checklist. Record `Checklist: pass` or what you
   changed, in the run file. Light: this is the review. Critical: it is not the gate.
7. **Verify on the real surface** when there is one: run the CLI, load the page, call the endpoint. Record the
   command and the result.
8. **Report and finish.** Evidence report: goal, what changed, what was verified (command -> result), what was not.
   Label each claim measured or inferred. Then the mode's finish below.

## Light finish (one agent)
No reviewer, verifier or simplicity subagents. Explore and the runner may be used only to keep noisy search and log
output out of your context. After step 8: the default branch merged in, full checks green, `Checklist:` recorded:
`REPORT review self` (kit: `report review=self review_sha=<HEAD>`), then PR, CI green, merge.
Wait for the PR's checks (`gh pr checks --watch`) before you call a merge blocked, never claim no CI while a
workflow exists, and never `--admin`. Hub: record the PR right after opening it (`opsctl job progress --pr-url
<url>`).

## Escalating light to critical
Switch to critical, and say so with `REPORT progress mode=critical <reason>` (kit: `report build=critical
reason=<why>`), when:
- the diff touches an area you did not expect: security, auth, permissions, secrets; money, deletion, migrations,
  backups; deploy, CI, infra; guards, hooks, agent definitions or the kit itself; concurrency, locks, queues;
- the diff grows past about 400 changed lines outside tests, or spreads over more than one module;
- a check fails three times; or
- you change a contract another repo or service uses (API shape, job states, CLI flags).
Keep your model and add the critical end gate. If you also need a stronger model, send `REPORT blocked` as an
escalation (kit: `ESCALATE`; hub: flag devops) and stop.

## Critical end gate
After the last step, the default branch merged in and the full checks green:
1. **Two fresh reviewers in parallel, in one message:** kit-code:reviewer (correctness, security, error handling,
   a silent-failure lens, and tests against the AC lines: missing, vacuous or hard-coded tests) and
   kit-code:simplicity-reviewer (scope, one-caller abstractions, reuse, dependencies, comments against the
   keep-list, suppressions). Each gets ONLY the diff `<base>..HEAD`, the AC lines, the must-NOTs and the
   check-diff output, plus the `Improved` text, marked as a claim to check. Never your reasoning or plan. Both preload code-principles or ponytail-review.
2. **Triage.** Fix every blocker. Fix a major only when it names a concrete failing case or a broken principle;
   otherwise leave it. Minors stay out of the code. File each unfixed major and minor that is a real problem with
   `REPORT followup`, and link it in the PR. Only blockers are re-reviewed (one fresh reviewer,
   the new diff and the blocker lines). The same blockers twice: stop and report blocked.
3. Record the review gate at HEAD (kit: `report review=PASS review_sha=<HEAD>`).
4. **Independent verifier** (kit-code:verifier, in its own worktree at the final sha): re-runs the checks, reads the
   whole diff and the run file, checks the evidence report's claims and the `Improved` text (a claim to check); replies `VERDICT PASS` or `VERDICT FAIL`. On
   PASS record it at HEAD (kit: `report verdict=PASS verdict_sha=<HEAD>`). On FAIL fix, re-gate, verify again.
5. The merge needs both PASS at HEAD and CI green; code enforces it (kit guard; hub `opsctl job done`). Any commit
   after the gate (a merge of main, a CI fix) needs a fresh review and verdict for the new HEAD.
Hub: the gate is recorded with `opsctl job review --review ... --verdict ... --sha ... --pr ... --proof-file <file>`:
a JSON list (at most 10 items, 4000 characters) built from the reviewers' `Proof:` fields and the verifier's `RAN:`
lines (`{"kind": "cmd", "command", "exit", "excerpt"}`, `{"kind": "ref", "ref": "path:line", "excerpt"}`). A PASS
needs a `cmd` with exit 0, a FAIL a `ref` or a failing `cmd`; review refuses without it.
6. The evidence report adds: each reviewer finding and what was done with it, the verdict, the mutation-check
   results.
