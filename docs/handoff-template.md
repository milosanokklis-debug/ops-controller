# The handoff template

- The Qualifier writes each handoff in this template; the Builder works from it.
- Edit the block here and in `agents-src/qualifier.md.tmpl`: they stay identical.
- Check a file: `python3 tests/handoff_check.py <handoff.md>` (rules: `opsctl/handoff.py`).
- An empty section says "None."
- Good `Check:`: the step 1 example. Bad: "tests pass".

<!-- handoff-template:start -->
```markdown
# <Job title>

## Goal
<What is different for the owner when this is done.>

## Non-goals
- <What this job does not do.>

## Context
- Repo: <owner/name>; related repos: <owner/name, or none>
- Files: `<path>`: <its role in the change>
- Attachments: `$OPSCTL_ATTACHMENTS/<name>`: <what it shows> (or none)
- Overlapping jobs: <job id: state, title, what overlaps> (or none)
- Estimate: <S|M|L|XL>: <one-line reason> (based on <job ids>, or low confidence)
- Infra estimate: <work lane only, else drop the line> cost <n> $/month; Grafana <queries/day>, <active series>, <logs GB/month>, <traces GB/month>; storage <MB/month>; latency p95 <ms>: <one-line basis for each>
- Budget: <reads per day of each new or changed loop, poll, cron or query> (or none)
- Evidence: <what shows the need today: `src/prefs.ts:42`, or `$ npm test -- prefs` and its output>

## Constraints
- No secrets in the repo, no pushes to main, no questions to the owner (ask BigBossSteven with `opsctl job ask`).
- <Task limits: behaviour and conventions to keep.>
- Do not undo: <job id or PR>: <what it fixed and why> (or none)
- Carry forward: <job id or PR>: <the earlier change to keep, and its test> (or none)

## Steps
1. **<One change to finish, test and push on its own>**
   Files: `<path>`, `<path>`
   Check: <the test written first, e.g. new test in `tests/test_prefs.py`: given a stored dark theme, when the page loads, then the toggle is on; it fails before the change.>
   Proof: <the exact command, e.g. `python3 -m unittest tests.test_prefs`>
2. **<Next step goal>**
   Files: `<every file the step changes>`
   Check: <same form; for a local-builder, one command or look>
   Proof: <the command, or the link for a screenshot or file>

## Done when
- [ ] <An observable result> (proof: <the command or link that shows it>)
- [ ] The repo's checks pass (proof: `<the full checks command from the repo's CLAUDE.md; when it has none, the one you found in the repo>`)

## Risks
- <What could break, and what the builder does about it> (or none)

## Open questions
- <What is unsettled, with the default taken> (or none)
```
<!-- handoff-template:end -->
