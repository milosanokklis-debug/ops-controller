# The handoff template

The Qualifier writes every hub job's handoff in this template, and the Builder (any of them: ops-builder, ui-builder,
local-builder, or a later one) works from it. `agents/qualifier.md` embeds the block below word for word, because the
Qualifier runs from the installed copy and cannot read this file. `tests/test_qualifier_handoff.py` keeps the two
identical, and `tests/handoff_check.py` reads the required sections from this block:

    python3 tests/handoff_check.py <handoff.md>    # exit 0 = it follows the template, else it lists the problems

## Template

<!-- handoff-template:start -->
```markdown
# <Job title>

## Goal
<One or two sentences: what is different for the owner when this is done.>

## Non-goals
- <What this job does not do, so the builder does not drift into it.>

## Context
- Repo: <owner/name>; related repos: <owner/name, or none>
- Files: `<path>`: <what it does and how it fits the change>
- Attachments: `$OPSCTL_ATTACHMENTS/<name>`: <what it shows> (or none)
- Overlapping jobs: <job id: state, title, what overlaps> (or none)
- Estimate: <S|M|L|XL>: <one-line reason> (based on <job ids>, or low confidence)
- Infra estimate: <work lane only, else drop the line> cost <n> $/month; Grafana <queries/day>, <active series>, <logs GB/month>, <traces GB/month>; storage <MB/month>; latency p95 <ms>: <one-line basis for each>
- Budget: <expected reads per day of each new or changed loop, poll, cron or query> (or none)
- Evidence: <what shows the problem or the need today: a file:line such as `src/prefs.ts:42`, or a command and what it prints such as `$ npm test -- prefs`>

## Constraints
- No secrets in the repo, no pushes to main, no questions to the owner (ask BigBossSteven with `opsctl job ask`).
- <Task limits: APIs or behaviour to keep, conventions to follow, what must not change.>
- Do not undo: <job id or PR>: <what it fixed and why> (or none)
- Carry forward: <job id or PR>: <the earlier change a rewrite must keep, and its test> (or none)

## Steps
1. **<Step goal: one change the builder can finish, test and push on its own>**
   Files: `<path>`, `<path>`
   Check: <the test written first, e.g. new test in `tests/test_prefs.py`: given a stored dark theme, when the page loads, then the toggle is on; it fails before the change.>
   Proof: <the exact command whose run records the step's proof, e.g. `python3 -m unittest tests.test_prefs`>
2. **<Next step goal>**
   Files: `<every file the step changes>`
   Check: <one test (or, for a local-builder, one command or look) in the same given / when / then form>
   Proof: <the command (or, for a screenshot or file, the link) the builder records for this step>

## Done when
- [ ] <An observable result> (proof: <the command or link that shows it>)
- [ ] The repo's checks pass (proof: `<the full checks command from the repo's CLAUDE.md; when it has none, the one you found in the repo>`)

## Risks
- <What could break or is uncertain, and what the builder does about it> (or none)

## Open questions
- <What is still unsettled, with the default the builder takes> (or none)
```
<!-- handoff-template:end -->

## Rules the checker enforces
- The eight `## ` sections above, each once, in that order, under one `# ` title.
- Steps numbered 1..n with no gaps, each with a `Check:` line (the builder posts `progress --step i --of n`) and a
  `Proof:` line: the command whose run the builder records with `opsctl job proof run --step i` (hub v3.78). A job
  whose handoff has `Proof:` lines merges only when every step, every Done-when item (`done:j`, in order) and one
  simplicity check has a proof at the PR head.
- Context has a `- Evidence:` line with a file:line (`path:12` or `path:12-30`) or a `` `$ command` ``: what shows
  the problem or the need today, so the job starts from a proof, not a claim.
- Done when has at least one `- [ ]` item.
- An empty section says "None." rather than being left out.

## A good and a bad Check
- Good: the step 1 example in the block. It names the test file, the setup, the action, the result, and that it
  fails before the change, so the builder knows what to write and when the step is done.
- Bad: "Check: it works" or "tests pass". Neither says what to write first nor what proves this step.

## The Estimate line
Every handoff carries the Qualifier's size of the job against past done jobs (`opsctl job history`): the bucket
(S bottom quarter of their minutes .. XL top quarter), one line on which jobs it is like, and their ids, or "low
confidence" under 5 comparable jobs. The same goes to the hub with `opsctl job qualify --estimate`. A project's
planning job sizes the whole project and adds about how many sections and a short per-section guess.

## The Infra estimate line
Work lane only. The Qualifier's estimate of what the change adds to running costs: cost in dollars a month, Grafana
(queries a day, active series, logs and traces GB a month), storage MB a month and p95 latency in ms, each group with
a one-line basis ("None expected: <why>" for a 0). The same numbers go to the hub with `opsctl job qualify --infra-*`.
Cost over 25 dollars a month needs the owner's approval, given from qualifying on; Grafana must stay within the free
plan with every live work-lane job combined, and that cannot be approved. QA Kevin checks the final numbers against
it before the merge.

## Filling it per builder
- ops-builder: each `Check:` is a test written first that fails before the change.
- ui-builder: Context also names the dev-server command, the design token and theme files, and the screens to
  capture (before and after, desktop and phone); each `Check:` is a component or e2e test written first.
- local-builder (no repo change, no PR): Constraints lists the paths it may touch and what its report must contain
  (what was done, where things are now, commands run, how it was checked, what is left); each `Check:` is the
  command or look that confirms the step worked.

## Sources
Base: Claude Code best practices, https://code.claude.com/docs/en/best-practices (read 2026-11-30). It says a
build session should start from a written spec with a definition of done and "something it can run that comes back
pass or fail", and that file paths and the success condition belong in the prompt up front. That is the core of an
agent-ready handoff, so Goal, Context (with paths), Done when and the per-step `Check:` come from it.

Also used:
- GitHub spec-kit, https://github.com/github/spec-kit (templates/spec-template.md, plan-template.md,
  tasks-template.md). Kept: tests written first and seen failing before the code, measurable success criteria
  (Done when), and assumptions written down (Open questions with the default taken). Not kept: user-story phases and
  `T001` task ids, which would break the builder's flat `--step i --of n`, and the separate spec/plan/tasks files,
  which are too long for a Sonnet builder to hold.
- The earlier qualifier.md format (Goal, Context, Build steps, Done when, Risky areas, Limits): its names stay where
  other agents already refer to them ("the handoff's goal and Done-when list", "Attachments in the handoff").
  Non-goals is new, to stop scope drift; Limits became Constraints.
