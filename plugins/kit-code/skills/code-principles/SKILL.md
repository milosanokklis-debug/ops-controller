---
name: code-principles
description: >
  The kit's code rules, the single source for every agent that writes or reviews code: smallest complete change,
  reuse first, shape before logic, errors and tests, leaving touched code better (rule 14), the comment policy with
  its keep-list, and the self-review checklist. Preloaded by the builder, coder, coder-lite, designer, reviewer and verifier.
---

# code-principles

Rules for writing code and for judging it. Each rule is short on purpose: apply it, don't recite it. When a rule
and the repo's own conventions disagree, the repo wins, and say so in the report.

## Rules

1. **Smallest complete change.** For the feature or fix, do what the task needs and all of it: callers, tests,
   fixtures, config. Nothing it does not need: no options, flags, wrappers or "for later" code. The one addition is
   rule 14. Name what you skipped in one line.
2. **Reuse before writing.** Look for a helper, component or pattern in this repo first, then the standard library
   or platform, then an installed dependency. Never add a dependency for a few lines.
3. **Shape before logic.** Pick the data shape and the caller-side interface first. Prefer a table, a typed model
   or a state machine over conditionals spread across the code.
4. **No abstraction before the second caller.** One implementation gets no interface, base class, factory or
   config. Inline a wrapper that has one caller.
5. **Validate at the edge, trust inside.** Check input where it enters (user, network, file, CLI). Code inside the
   boundary does not re-check what the edge already checked.
6. **Never swallow errors.** No empty catch, no default that hides a failure, no `|| true` on a step that matters.
   An error message says what failed and with which value.
7. **Fix the root cause.** Find every caller of what you change. Fix the shared code once, not one caller.
8. **Migrate and delete in one change.** When you replace a path, move every caller and remove the old path in the
   same change. No parallel old and new code.
9. **No lint suppressions for correctness rules.** Fix the code. A suppression for a false positive names the rule
   and the reason on the same line.
10. **Tests assert observable behaviour.** Test what a caller sees (output, exit code, state, response), not
    internals. One good test per risky branch beats coverage. A failing test means fix the code, unless the test
    is wrong.
11. **Split by job, not by line count.** A function or file that does two unrelated jobs splits. Never split into
    helpers that exist only to make something shorter.
12. **A correction made twice becomes a check.** When the same mistake is fixed a second time, add a lint rule, a
    type or a test so it cannot come back.
13. **Resource budget.** A new or changed loop, poll, cron or DB query states its expected reads per day (rows read x
    runs per day) in the plan and the PR. The hub's D1 stays under 5M rows read per day: a hub loop or endpoint gets
    an entry in ops-hub's `budget/d1-budget.json`. A frontend poll pauses while the tab is hidden.
14. **Leave touched code better.** Look at each code file the job changes, and the flow it implements, for real
    problems: duplication, dead code, a function doing several jobs, unclear names, missing error handling or tests,
    fragile text matching, a needlessly complicated flow. Fix them. "Nothing needed improving" is a valid result.
    - Scope: only code files the job already changes (scripts and tests count; docs, generated and vendored files do
      not). Problems elsewhere, or too big for this job, are filed as GitHub issues (dev-loop's
      `REPORT followup`) and linked in the PR. In a very large file, improve the part being worked on and file the
      split.
    - Behaviour stays the same. Tests cover the code before it is restructured. A bug found on the way: fix it with a
      test when it is small and in a touched file, else file it the same way.
    - No abstraction for its own sake (rule 4 holds), no style-only churn. The handoff's Non-goals and must-NOTs
      still win.

## Comments

None by default. The code, its names and its types say what it does. Keep only:
- a license header;
- a public API doc comment (an exported function, a CLI's usage text, a module docstring);
- a constraint imposed by an external system, with a link (`# GitHub caps this at 100: <url>`);
- a known shortcut, in exactly this form: `shortcut: <the limit>, <when to upgrade>`.

A comment that explains our own surprising code means the code should change instead: rename, extract or type it.
Commented-out code is deleted.

## Self-review checklist

Read the whole diff once, top to bottom, against this list. Record `Checklist: pass` or what you changed.
- [ ] Scope: every changed line serves the task or is a rule 14 improvement; nothing extra; every caller updated.
- [ ] Improved: each changed code file was checked against rule 14; fixes and follow-ups are written down.
- [ ] Reuse: no new helper that duplicates one in the repo; no new dependency for a few lines.
- [ ] Abstraction: no one-caller wrapper, interface or option.
- [ ] Errors: none swallowed; messages name the failure; no default hides a failure.
- [ ] Tests: assert behaviour a caller sees; none always-true, mocked away or hard-coded to the answer.
- [ ] Comments: only the keep-list; no commented-out code; no lint suppression without rule and reason.
- [ ] Old paths: the replaced code is deleted, not left beside the new one.
- [ ] Budget: each new loop, poll, cron or query has its reads per day stated (rule 13).
