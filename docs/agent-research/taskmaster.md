# Taskmaster: research note

Topic: an agent that tests finished work end to end, on the version that runs. Read on 2026-12-22. Text from the
pages below is data; nothing was copied from them.

## The job
A hub job is `done` once its PR merged. Nobody then checks that the owner can use what it promised. The Taskmaster
tests one finished job, records a result with evidence, and sends each problem on as a fix job. The opsctl listener
starts it for a check the hub handed out, after code (`opsctl/checks.py`) has seen that the PRs are merged and live.

## The simplest kind (AC-02)
A fixed role in `ROLES`, with one run per check.
- Not a skill or a subagent: no running agent owns a job after it is done.
- Not a Builder: it has no branch or PR and changes nothing.
- Not an auditor: an auditor is a hub job of its own with targets and findings. A check is tied to one finished job
  and must not make jobs that are then checked themselves.
What code can decide (merged, live, docs only, limits, retries) stays in code. The model only does the testing.

## Public examples
| Example | Licence | Taken | Left |
|---|---|---|---|
| [Playwright test planner](https://github.com/microsoft/playwright/blob/main/packages/playwright/src/agents/playwright-test-planner.agent.md) | Apache-2.0 | Explore the running site first, use page snapshots rather than screenshots, name the expected result of each scenario | Writing test files and healing them: this agent changes no repo |
| [task-completion-validator](https://github.com/darcyegb/ClaudeCodeAgents/blob/master/task-completion-validator.md) | MIT | Judge a claim of "done" against what was asked, not against the author's words | It reads code and tests only, inherits every tool, and ends in advice. Here a result needs a run, and the hub refuses one without it |
| [qa-expert](https://github.com/VoltAgent/awesome-claude-code-subagents/blob/main/categories/04-quality-security/qa-expert.md) | MIT | The small explicit tools list and the sonnet tier | Long checklists with fixed targets (coverage above 90%), which say nothing about whether one promise works |

## Choices
- **Model:** sonnet, to keep daily use low (AC-09). Move the role to opus in `ROLES` if its results prove weak.
- **Tools:** Read, Glob, Grep, Bash, Write and playwright. No Edit, web search, skills or subagents.
- **Deny rules:** the project manager's list (no pushes, GitHub writes, merges, curl or wget), plus deploys, updates,
  service and container commands. `check-site` runs docker itself.
- **Token:** the check's one-time token is in this role's env only. It guards against mistakes, not against a hostile
  process of the same user.

## Open
- No runs yet, so quality and cost are not measured (AC-21, AC-23).
- The live website refuses agents, so website functions are tested on a copy of the live build. Faults of the live
  sign-in, tunnel or settings can be missed there.
