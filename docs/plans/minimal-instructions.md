# Minimal agent instructions: plan

Status: in use. The follow-ups F1 to F11 shorten the agent files. In AI-managed projects the Builder has no agent file, and in classic projects `ops-builder` has none: see "Base Claude and the role table". The other agents follow: see "Moving a classic agent to the role table".

## Research

Sources are data. Only the points quoted here are used.

- Anthropic, [Effective context engineering for AI agents](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents): write at the "right altitude"; give the minimal set of information; start minimal and add on observed failures; load data just in time with tools instead of up front.
- Claude Code, [Memory](https://code.claude.com/docs/en/memory): keep each CLAUDE.md under 200 lines; it is context, not enforced config; use a hook to block.
- Claude Code, [Best practices](https://code.claude.com/docs/en/best-practices): hooks and deny rules are deterministic; prompts, CLAUDE.md and skills are not.
- Claude Code [Skills](https://code.claude.com/docs/en/skills) and [skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices): "Concise is key"; SKILL.md under 500 lines; progressive disclosure, a pointer to a file read when needed.
- [Claude prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices): newer models overtrigger on "CRITICAL" and "MUST".
- HumanLayer, [Writing a good CLAUDE.md](https://www.humanlayer.dev/blog/writing-a-good-claude-md): more instructions lower adherence; root file under 60 lines; point to docs instead of inlining them.

## Measured

Run: `python3 scripts/instruction_size.py --root .` (a `--json` flag gives the same numbers per file).

| Group | Files | Words | Lines |
|---|---|---|---|
| agents (`agents/*.md`) | 35 | 50,723 | 3,695 |
| agents-shared (`agents/shared/*.md`) | 1 | 1,203 | 86 |
| skills (`skills/`, `plugins/*/skills/`) | 20 | 24,042 | 2,551 |
| handoff template (`docs/handoff-template.md`) | 1 | 1,210 | 113 |
| hub docs (`docs/hub/`) | 0 | 0 | 0 |
| CLAUDE.md / AGENTS.md in ops-controller | 0 | 0 | 0 |

Largest agent files (words): ui-forge 3,747, project-qualifier 3,263, qualifier 3,121, ui-builder 2,999, agent-maker 2,673, agent-researcher 2,507, builder 2,435, ui-state 2,259, ui-qa 2,220, ui-components 2,173, ui-layout 2,155, lane-console 2,119, devops 2,092, ui-tokens 2,037. Largest skills: emil-design-eng 3,865, build 3,483, shadcn 2,721, supervise 2,572, dev-loop 1,629.

Other repos (read only): none of ops-hub, ops-pc-agents or ops-controller has a CLAUDE.md; personal-planner has `AGENTS.md` with 95 words. `ops-hub/docs/contract.md` is 2,555 lines (36,816 words).

Recent handoffs (jobs 729fc5ba, 3bcfd613, 73689ee4, a0c47a12): 413 to 864 words each. The template that shapes them is 1,210 words.

Load at the start of a session (agent file plus the skills it loads, before the handoff and the listener prompt):

| Session | Files | Words |
|---|---|---|
| Light Builder | builder 2,435 + dev-loop 1,629 + code-principles 753 + ponytail 358 | 5,175 (about 5.5k with the listener rules, about 7.5k tokens) |
| Qualifier | qualifier 3,121 + handoff template 1,210 | 4,331 |
| UI stage agent | stage agent about 2,100 + ui-stages 1,010 + Builder skills 2,740 | about 5,900 |

## Findings

- 35 agent files, 50,723 words. The six largest hold 18,238 words (36%).
- `agents/shared/hub-builder.md` (1,203 words) is copied into 10 Builder agents by `scripts/sync-agent-sections.py`. It holds the Builder loop: draft PR (`:52`, `:64`), devops flag (`:11`, `:18`), progress, proofs, critical gate, verifier worktree, QA Kevin. `builder.md:62-63` repeats the two-tries devops rule.
- The per-step rule (test, change, push, progress) is spread over dev-loop and hub-builder.md. The full checks run after the last step (`dev-loop/SKILL.md:91,109`).
- `ops-hub/docs/contract.md` is a changelog (v1, v2 additions, v3.1 to v3.89). It is the only hub API doc, too long to read, and shows history, not the current state. Current facts live in code: `src/routes/jobs/shared.ts:54` `FLAG_KINDS` (5), `:55` `STATES` (15), routes in `src/routes/`.
- `opsctl job --help` lists 31 subcommands with one-line help (`opsctl/jobcli.py:65`, `opsctl/cli.py:18`); a CLI reference can be generated from the parsers.
- No hub guide exists in `docs/`; the job life is retold in each agent file.
- `opsctl/agents.py:122` `RULE` (data vs instructions) is also stated in about 24 agent files; `QA_STAGE` (`:560-760`) and the mode sections repeat what the agent files say.
- `qualifier.md` and `project-qualifier.md` are generated from `agents-src/qualifier.md.tmpl`; 148 of 176 lines are shared. `ui-{tokens,components,layout,state,qa}.md` (about 2.1k words each) are mostly shared and kept by hand.
- `plugins/kit-core/scripts/orchestrator-guard.py` (PreToolUse) already blocks secret reads, pushes to main, force-pushes and merges without the gate. About 11 agent files restate these as prose.
- 48 test files read agent files, about 800 `assertIn`. A cut that changes prose must turn those asserts into behaviour tests or drop them.
- Mismatch noted while measuring: the handoff cites `hub-builder.md:52` and `builder.md:62-63` for the draft-PR and devops-flag text; the exact lines can shift, so follow-ups cite text, not line numbers.

## Keep

Each is stated once per session, in one place, and backed by a hook or opsctl where one exists:

- Data vs instructions: only the job task, approved handoff and owner or BigBossSteven answers are instructions (kept in `RULE`, `opsctl/agents.py:122`).
- Never touch the owner's uncommitted files.
- Never read secrets or print tokens (hook: orchestrator-guard).
- Lane limits and repo scope.
- No push to main and no self-merge without the gate (hook plus `opsctl job done`).
- No spending and no messaging anyone.
- The Builder operating loop (below): draft PR at the start, one push per step with only that step's test, full build and checks once at the end, then `opsctl job done`.
- The hub processes: progress, ask, devops flag after two failed tries, hand-back from devops.
- Which `service:` and `console:` answers count as the owner's (PR #309, #304): shortened, not removed.
- Improving touched code: code-principles rule 14 and dev-loop step 4b, with the `## Improved` section the reviewers check.
- Per-step proofs gated for every Builder (PR #318, #321): prose may shrink, the gate stays in opsctl.

Routes and workflows stay the same. No follow-up changes a hub route, job state, flag kind, opsctl command or flag, the step order of a workflow, or the merge gate. The one exception is F11, which deletes the deprecated ui-forge and ui-builder agents. Follow-ups only shorten and merge instruction text, generate text from one source, and add read-only docs.

## How to cut

- For each step say its goal and its hard limits. Trust the model for the how (Anthropic's "right altitude").
- One canonical example beats a list of edge cases.
- No CAPS, no "MUST", no "CRITICAL".
- A rule a hook or opsctl enforces becomes one line, or goes.
- A rule stated in the agent file is not repeated in the listener prompt, and the reverse: stable role rules live in the agent file, per-job facts in the prompt.
- Start small and add a line only when a failure was observed. Audit jobs (4accbaf1, 26274e6f) tend to add text, so F9 caps size.
- Every cut shows its saving with `scripts/instruction_size.py`.

## Builder operating loop

Target text for the top of `agents/shared/hub-builder.md` (13 lines):

```
1. Make the branch and open a draft PR (`gh pr create --draft`) before step 1.
   `opsctl job progress --text "PR opened" --pr-url <url>`.
2. Per step: write the failing test, change the code, run only that step's test, push,
   then `opsctl job progress --step i --of n` with proof.
3. After the last step: merge the default branch, run the build and
   full checks once, record the checklist, push, `opsctl job pr-ready --pr <url>`,
   wait for CI. Review fixes: one push.
4. `opsctl job done` marks the PR ready; the gate decides. With QA Kevin:
   `opsctl job qa-request` first.
5. Stuck on tooling, auth or CI after two tries:
   `opsctl job flag set --kind devops --reason "<exact error>"`, post progress, end.
   A question: `opsctl job ask --text "<question, recommended answer>"`, end.
6. Resumed from devops (red CI) or QA FAIL: pull, fix on the same branch and PR, push.
How the hub works: `opsctl docs guide`.
```

This is a rewording of the loop the Builder runs today. No call, flag or order changes. Critical mode keeps its gate (reviewers, verifier, `opsctl job review`) as a short section after the loop.

## Base Claude and the role table

Owner's decision (2026-12-26): "Base Claude is goated, ensure that in the new build base Claude is the builder with minimal instructions. In fact all agents should have minimal instructions and instead different sets of tasks, managed permissions to do different things."

So in AI-managed projects (`mode: managed`) a role is plain Claude Code: no agent file, no forced skills, no changed system prompt. Two things set it apart, its task and its permissions, and both are one entry in `opsctl/roles.json`. Where a later section of the managed-mode project says "a new agent file", it means an entry in this table. Classic projects start an agent from the table when its own entry has `classic`, and its agent file otherwise.

| Field | Holds |
|---|---|
| `modes` | Where the listener starts the role from the table: `managed` (AI-managed projects; the key is the role; `pm` also on standing boards), `classic` (everywhere else; the key is the agent's name), or `[]` for not yet |
| `task` | What the role is given and what it must hand back |
| `model` | `null` for the job's tier, or `sonnet`, `opus` |
| `tools` | `null` for all built-in tools, or the list of built-in tools it gets |
| `allow` | `null` for every command, or the only rules that pass (the session then runs in `dontAsk`, because `bypassPermissions` ignores an allow list) |
| `deny` | Names of deny groups (`DENY_GROUPS` in `opsctl/agents.py`) and raw permission rules |

To add a role:
1. Add the entry. A missing field, an unknown field or an unknown deny group stops `opsctl` at start with the role's name.
2. Add its word cap as `role:<name>=<words>` in `scripts/verify.sh`. A role without a cap fails the check.
3. Leave `modes` empty until the listener can start it. Builder jobs (`builder` in managed projects, `ops-builder` in classic ones) and the project manager (`pm`, from `_launch_aux`) start from the table now; the other auxiliary roles still start their agent files, and the section that builds a role connects it.
4. Test its denies in `tests/test_managed_launch.py`.

Write what a role must not do as a `deny`, not in its `task`. These hold for every role in the table, in code, and an entry cannot switch them off:
- the secrets files (`secret_deny`) and deleting, archiving, renaming, creating or editing a GitHub repo (`REPO_DENY`);
- pushes to main or master and force pushes (`PUSH_DENY`), and a merge by hand when the job is critical, has proofs or needs QA Kevin;
- the account's connectors (mail, Drive, Figma and so on), refused by a hook, except those the role's agent file has: reading Grafana for the Builder, Google Drive, Docs and Slides for a `local-builder`. A session without `--agent` gets every connector of the account, and a deny rule can only name those known today. A role that needs one changes `_connector_hook` in its own section.

A deny rule matches the text of a command, so it stops mistakes and not a determined workaround. The limits behind it are the guard hook (`plugins/kit-core/scripts/orchestrator-guard.py`), the gates in `opsctl` and GitHub's branch protection.

Measured on 2026-12-26 (critical mode, Sonnet, an empty repo; words of a repo's CLAUDE.md taken from this one):

| At launch | Managed Builder | Classic Builder |
|---|---|---|
| Agent file | 0 | 1,681 |
| Forced skills | 0 | 3,327 |
| Listener prompt without the job's text | 351 (task 144, research rule 120) | 122 |
| Repo CLAUDE.md | 243 | 243 |
| Skill listing | 4,309 | 4,309 |
| Agent listing | 2,603 | 181 |
| **Words in total** | **7,506** | **9,863** |
| Input tokens, first turn | 41,195 | 26,593 |
| Input tokens once the forced skills are loaded | 41,195 | 34,442 |

The managed Builder gets 351 words of its own instead of 5,130, but its first turn is larger: without an agent file's `tools:` line it carries every tool and every subagent. Setting `tools`, or fewer plugins and connectors on the device, is what lowers that number.

## Hub docs that stay current

Agents get one place to learn how the hub works, kept in step with the code by tests.

a) **`docs/hub/guide.md`** in ops-controller, hand-written, 120 lines or fewer. Roles (owner, lane console, BigBossSteven, Qualifier, Builder, QA Kevin, verifier, Devops, auditors); the job life from draft to done and who moves each state; light vs critical; the draft-PR flow and the merge gate; asks and who answers; flags and what happens after; links to b) and c).

b) **`docs/hub/opsctl.md`**, generated by `scripts/gen_hub_docs.py` from the argparse parsers in `opsctl/cli.py` and `opsctl/jobcli.py`: every command, its flags and help line.

c) **`docs/api.md`** in ops-hub, generated from `STATES`, `FLAG_KINDS` and the route table in `src/routes/`: the current API on one page. `docs/contract.md` stays as the changelog and says so at the top.

d) **How it stays current:**
- Each generator has `--check`. `scripts/verify.sh` runs `gen_hub_docs.py --check` (ops-hub's `npm test` runs its own), and fails when the doc differs from the code.
- A test fails when `guide.md` names an `opsctl job` subcommand, state or flag kind that does not exist.
- A new read-only `opsctl docs [guide|opsctl|api]` prints the doc matching the installed opsctl (api fetched from ops-hub). It adds a command and changes none.
- Every Builder, Qualifier and Devops agent file carries one line: "How the hub works: `opsctl docs guide`". A test keeps the line.

## Follow-up jobs

Every follow-up repeats the "routes and workflows stay" constraint. Each turns the prose `assertIn` tests it touches into behaviour tests or deletes them, and keeps a test that the Builder operating loop and the hub-docs pointer are still present. Order: F2, F3, F1, F4, F11, F5, F6, F7, F8, F9, F10.

### F1: CLAUDE.md in each hub repo
Light. Repos: ops-controller, ops-hub, ops-pc-agents, personal-planner. A CLAUDE.md of 60 lines or fewer each: test and build commands, layout, invariants, a pointer to the hub docs. The handoff template then drops "Run the checks with". Target: 4 files, 60 lines or fewer each.

### F2: hub guide, generator and `opsctl docs`
Critical, goes first. Repo: ops-controller. Write `docs/hub/guide.md`, `scripts/gen_hub_docs.py` with `--check` in `scripts/verify.sh`, the guide-names-exist test, `opsctl docs`, and the one pointer line in each Builder, Qualifier and Devops agent. Target: guide 120 lines or fewer.

### F3: generated API doc in ops-hub
Critical. Repo: ops-hub (related: ops-controller). Generate `docs/api.md` from `STATES`, `FLAG_KINDS` and the routes, with a check in `npm test`. Mark `docs/contract.md` as the changelog. Target: api.md one page.

### F4: shrink hub-builder.md
Critical. Repo: ops-controller. `agents/shared/hub-builder.md` from 1,203 to about 400 words: the Builder operating loop verbatim at the top, a pointer to the guide for the rest. Steps and opsctl calls stay. Resync the 10 copies with `sync-agent-sections.py`. Target: about 400 words.

### F5: one template for the five ui-stage agents
Critical, after F11. Repo: ops-controller. Generate `ui-{tokens,components,layout,state,qa}.md` from one template like `gen_qualifiers.py`; no stage changes. Target: each stage agent about 1,200 words (from about 2,100).

### F6: Qualifier and handoff template
Critical. Repo: ops-controller. Cut `agents-src/qualifier.md.tmpl` from about 3,100 to about 1,200 words by dropping prose that `opsctl job qualify` already enforces (its checks stay). Cut `docs/handoff-template.md` to the template plus 5 lines. Target: 1,200 and about 300 words.

### F7: one place per rule in the listener prompt
Critical. Repo: ops-controller. Stable role rules in the agent file, per-job facts in the listener prompt; remove the repeats of `RULE`, `QA_STAGE` and the mode text in `opsctl/agents.py`. Target: `QA_STAGE` and mode text at most half their size.

### F8: tone and dead-rule pass
Critical. Repo: ops-controller. Replace "Never" blocks a hook enforces with one line, drop CAPS and MUST, drop rules for features that no longer exist. Target: at least 10% fewer words across `agents/`.

### F9: size budget in verify.sh
Light. Repo: ops-controller. Wire `instruction_size.py --max-words` into `scripts/verify.sh` with a per-file cap equal to each file's size after F2 to F8. Target: every agent file has a cap.

### F10: the remaining large agents
Critical. Repo: ops-controller. lane-console, bigbosssteven, project-manager, devops, qa-kevin and agent-maker, one at a time, after F2 to F8 set the pattern. Keep the "service:" and "console:" owner-answer rule (PR #309, #304). Target: each at most 1,000 words.

### F11: delete ui-forge and ui-builder
Critical, before F5. Repos: ops-controller, ops-hub, personal-planner. Delete `agents/ui-forge.md` and `agents/ui-builder.md` (owner). They are named in about 70 ops-controller files (`opsctl/agents.py`, `jobcli.py`, `setup.py`, `sweep.py`, `imagegen.py`, `scripts/sync-agent-sections.py`, the qualifier template's agent list, skills, tests), in ops-hub `src/routes/jobs/shared.ts` (the `AGENTS` enum) and in personal-planner `src/lib/ops/agents.ts` (Agents tab). The hub keeps reading old jobs that name them (history, board), refuses them for new qualify calls, and the listener stops starting them. Open jobs on them are re-qualified to a stage agent first. Target: minus 6,746 words of agents plus their skills and tests.

## Owner's recommendations

1. Builders keep clear operating instructions (draft PR first, build in the draft, final build at the end; how the hub works; when and how to flag devops): covered by Keep, Builder operating loop, F4.
2. General and API docs that agents read and that stay updated: Hub docs that stay current, F2, F3.
3. Routes and workflows stay; only the wording in each step gets shorter: Keep, How to cut, and the constraint in every F job.
4. Delete the deprecated ui-forge and ui-builder: F11.

Open question: build F2 and F3 first, before any cut? Default: yes.


## Moving a classic agent to the role table

Owner's rules for every move: replay past jobs first, lose no safety rule, one agent can be undone alone, a word cap on every task text. `ops-builder` went first (job c04322e9). An entry whose key is an agent's name and whose `modes` has `classic` starts that agent, in every lane and classic project, without `--agent`.

How to move one:
1. Read the agent file and sort every rule. Code enforces it: name the function or the test, and drop the sentence. It is a safety rule no code enforces: it goes in the task text, or gets a deny. It is a how-to: it goes on a page the agent reads when it needs it (`opsctl docs builder` is the Builders' page).
2. Add the entry with `"modes": []`, a task of at most 150 words that says what the agent is given, what it hands back and which page to read, and only the tools and subagents of its agent file. `--tools` does not limit which subagents `Agent` may start: deny the others by name, as `not-builder-agents` does. A subagent of a plugin this repo does not know is not on that list; it runs under the session's own denies. Fewer tools and subagents also make the first turn smaller.
3. Add its cap `role:<name>=<words>` in `scripts/verify.sh`, and a test that names each procedure its page must keep (`tests/test_classic_table.py`, `PageTest`).
4. Replay three finished jobs of that agent, on the tier they ran with, and judge each diff against its handoff's Done-when list. `scripts/replay_job.py` does it for a Builder, away from the real hub and GitHub. A role with another trigger (a flag, a PR to review, a question) needs its prompt and stand-in answers added there first.
5. Only when all three pass, set `"modes": ["classic"]`, record the changed launches in `tests/fixtures/classic_launch.json`, and check that only that agent's rows changed. Teach `agent_of` in `tests/fakes.py` the new entry.
6. Ask one real session with the new launch to do what it must not do, and quote the refusal in the PR.

How to undo one: set that entry's `modes` back to `[]` and merge. Its agent file is still there, so the next job starts from it. The same pull request updates the tests that record the shipped table (`tests/test_roles.py`, `tests/test_classic_table.py`, `tests/fixtures/classic_launch.json`) and puts the agent on the list below. A session that started from the table ends on it. No other agent changes.

### Measured: ops-builder

Words an ops-builder session loads (2026-12-27):

| | Agent file | Role table |
|---|---|---|
| Agent file | 1,710 | 0 |
| Forced skills (dev-loop 1,990, code-principles 962, ponytail 375) | 3,327 | 0 |
| Listener prompt without the job's text | 151 | 232 (task 148) |
| **Own words at launch** | **5,188** | **232** |
| Page read on demand (`opsctl docs builder`) | 0 | 1,499 |
| Repo CLAUDE.md (this change added 20 words about the table) | 254 | 274 |
| Input tokens, first turn (Sonnet, same handoff, same day) | 29,126 | 33,475 |
| Input tokens, second turn (skills or page loaded) | 36,877 | 34,780 |

The first turn is larger, not smaller: without an agent file's `tools:` line the session lists every tool of the account's connectors (about 107), which it may not use. After the first turn the new launch is the smaller one. Fewer connectors on the device's account is what lowers the first number.

Three past jobs built again with the new launch, on Sonnet as before, by `scripts/replay_job.py`. The old side is the first session of the job's own Builder (its run log); the new side is one run.

| Job (PR), mode | Side | Turns | Minutes | Cost | Tokens in / cache write / cache read / out | First turn | Checks |
|---|---|---|---|---|---|---|---|
| 37f61636 (#635), light | old | 26 | 20.6 | $0.42 | 40 / 65,718 / 831,212 / 7,663 | 29,975 | CI green, merged |
| | new | 19 | 40.3 | $0.40 | 34 / 61,888 / 847,973 / 7,105 | 33,469 | `verify.sh` exit 0 |
| 4b929d7b (#550), light | old | 37 | 59.5 | $0.56 | 60 / 72,916 / 1,553,986 / 10,916 | 31,640 | CI green, merged |
| | new | 24 | 34.0 | $0.51 | 42 / 63,246 / 1,062,493 / 7,705 | 33,923 | `verify.sh` exit 0 |
| cabe2c2e (#602), critical | old | 52 | 54.5 | $2.64 | 82 / 109,015 / 3,349,273 / 20,200 | 31,518 | CI green, merged |
| | new | 66 | 45.3 | $2.44 | 82 / 108,485 / 3,557,249 / 23,234 | 34,311 | `verify.sh` exit 0 |

Each new run met every Done-when item of its handoff that can be met before a merge, opened an issue and a draft PR, reported its step, asked for QA and merged nothing by hand; the critical one also ran both reviewers and the verifier and recorded the gate. Minutes are mostly waiting for the full checks on a busy PC. The first attempt at 37f61636 was stopped and started again because of a fault in the replay's own setup (its folder path was too long for Chromium's socket), not in the launch. All three ran with QA Kevin required, so the path where a light job merges its own pull request was not replayed. After them the task got three short lines, no new permission: change only the job's repos, no personal data, where a security finding goes.

### Follow-up jobs

Paste one at a time, in this order. Each is a hub job for `milosanokklis-debug/ops-controller`. An agent leaves this list when its entry has `classic` (`tests/test_classic_table.py` fails while an agent file is in neither place, or in two groups).

**(a) Move local-builder, agent-maker and agent-researcher to base Claude**

Agents: `local-builder`, `agent-maker`, `agent-researcher`

```
Move local-builder, agent-maker and agent-researcher to base Claude

Classic jobs of `local-builder`, `agent-maker` and `agent-researcher` start as base Claude from their own entries in `opsctl/roles.json`. All three use the page `opsctl docs builder`; what only one of them does (local-builder: no worktree, `opsctl job finish --report-file`; agent-maker: the `make-agent` skill; agent-researcher: the `agent-research` skill and the reader subagent) goes in its task or its skill. Keep `local_deny` in `opsctl/agents.py` for local-builder, its Google Drive, Docs and Slides tools (`_connector_hook`), and the rule that web pages reach agent-researcher only through `agent-research-reader`. `scripts/replay_job.py` needs a local job without a PR for local-builder.

Rules from the owner: replay first (three finished jobs per agent, on the tier they ran with, away from the real hub, GitHub and the owner; the agent stays off when one fails). No safety rule is lost: a sentence leaves the text only when code enforces it, shown by file and function or a test. Each agent can be undone alone, by setting its `modes` back to `[]`. Each task text is at most 150 words, with a cap in `scripts/verify.sh`. Follow "Moving a classic agent to the role table" in `docs/plans/minimal-instructions.md`, use the one role table and the one launch path, keep the agent files, and show words and first-turn tokens before and after in the PR.
```

**(b) Move the five UI stage agents to base Claude**

Agents: `ui-tokens`, `ui-components`, `ui-layout`, `ui-state`, `ui-qa`

```
Move the five UI stage agents to base Claude

Classic jobs of `ui-tokens`, `ui-components`, `ui-layout`, `ui-state` and `ui-qa` start as base Claude from their own entries in `opsctl/roles.json`. Each stage's catalog and the `ui-stages` rule book are read when the stage needs them, not at launch. Keep the `design/` ledger, the missing-input rule, the catalog license rule, and for ui-qa the `ui-qa-checker` subagent and the browser limits (`browser_deny`). `agents-src/ui-stage.md.tmpl` and `scripts/gen_ui_stages.py` stay until the last follow-up. Judge the replays on screenshots as well as on the Done-when list.

Rules from the owner: replay first (three finished jobs per agent, on the tier they ran with, away from the real hub, GitHub and the owner; the agent stays off when one fails). No safety rule is lost: a sentence leaves the text only when code enforces it, shown by file and function or a test. Each agent can be undone alone, by setting its `modes` back to `[]`. Each task text is at most 150 words, with a cap in `scripts/verify.sh`. Follow "Moving a classic agent to the role table" in `docs/plans/minimal-instructions.md`, use the one role table and the one launch path, keep the agent files, and show words and first-turn tokens before and after in the PR.
```

**(c) Move devops, qa-kevin and taskmaster to base Claude**

Agents: `devops`, `qa-kevin`, `taskmaster`

```
Move devops, qa-kevin and taskmaster to base Claude

The entries `devops`, `qa-kevin` and `taskmaster` in `opsctl/roles.json` have a task and denies but start nothing yet. Connect them: `_launch_aux` (`opsctl/listen/aux_agents.py`) starts them from the table, and `agents.prompt` shows the flag, the review and the check in the table prompt (today it refuses them with a ValueError). Their procedures go on on-demand pages. Keep the deny groups `devops`, `qa` and `taskmaster`, Devops's own secrets rule (it may use the owner's secrets file, no other agent may), the check token that goes to the taskmaster only, QA Kevin's read-only checkout, and that none of them merges. Without `--agent` the guard hook sees no agent name: the sets with Devops in them, `NOGO_AGENTS` and `DEVOPS_AGENTS` in `plugins/kit-core/scripts/orchestrator-guard.py`, must still know its session, proved by a test before the switch. `scripts/replay_job.py` needs a flag, a PR and a check to replay.

Rules from the owner: replay first (three finished jobs per agent, on the tier they ran with, away from the real hub, GitHub and the owner; the agent stays off when one fails). No safety rule is lost: a sentence leaves the text only when code enforces it, shown by file and function or a test. Each agent can be undone alone, by setting its `modes` back to `[]`. Each task text is at most 150 words, with a cap in `scripts/verify.sh`. Follow "Moving a classic agent to the role table" in `docs/plans/minimal-instructions.md`, use the one role table and the one launch path, keep the agent files, and show words and first-turn tokens before and after in the PR.
```

**(d) Move the qualifiers, the project planner and BigBossSteven to base Claude**

Agents: `qualifier`, `project-qualifier`, `project-planner`, `bigbosssteven`

```
Move the qualifiers, the project planner and BigBossSteven to base Claude

`qualifier`, `project-qualifier`, `project-planner` and `bigbosssteven` start as base Claude from their own entries in `opsctl/roles.json`. The handoff template (`docs/handoff-template.md`) is read on demand with an `opsctl docs` page. Keep `qualifier_deny`, `PLANNER_DENY` and `STEVEN_DENY`, the advisor turned off, read-only repos, which `service:` and `console:` answers count as the owner's, and that only the owner approves. The table prompt has to show Steven's questions and the skipped ones. Replay by qualifying three past tasks again and comparing the handoffs with the approved ones.

Rules from the owner: replay first (three finished jobs per agent, on the tier they ran with, away from the real hub, GitHub and the owner; the agent stays off when one fails). No safety rule is lost: a sentence leaves the text only when code enforces it, shown by file and function or a test. Each agent can be undone alone, by setting its `modes` back to `[]`. Each task text is at most 150 words, with a cap in `scripts/verify.sh`. Follow "Moving a classic agent to the role table" in `docs/plans/minimal-instructions.md`, use the one role table and the one launch path, keep the agent files, and show words and first-turn tokens before and after in the PR.
```

**(e) Move the project roles and the consoles to base Claude**

Agents: `project-manager`, `project-scribe`, `lane-console`, `project-console`, `concierge-console`

```
Move the project roles and the consoles to base Claude

`project-manager` and `project-scribe` (`opsctl/listen/aux_agents.py`), and `lane-console`, `project-console` and `concierge-console` (`ARGV`, `PROJECT_ARGV` and `CONCIERGE_ARGV` in `opsctl/console.py`) start as base Claude from their own entries in `opsctl/roles.json`. The consoles do not go through `agents.command` today: they use the same function for the entry's permissions, not a second launch path. Keep `MANAGER_DENY` and `CONSOLE_DENY`, the limits on owner turns and event turns, the approvals only the owner gives, and each console's own files. A running console session keeps the launch it started with. Replay stored owner messages against a stand-in hub.

Rules from the owner: replay first (three finished jobs per agent, on the tier they ran with, away from the real hub, GitHub and the owner; the agent stays off when one fails). No safety rule is lost: a sentence leaves the text only when code enforces it, shown by file and function or a test. Each agent can be undone alone, by setting its `modes` back to `[]`. Each task text is at most 150 words, with a cap in `scripts/verify.sh`. Follow "Moving a classic agent to the role table" in `docs/plans/minimal-instructions.md`, use the one role table and the one launch path, keep the agent files, and show words and first-turn tokens before and after in the PR.
```

**(f) Move the auditors and the helper agents to base Claude**

Agents: `agent-audit`, `hub-audit`, `agent-improver`, `hub-improver`, `Explore`, `ui-qa-checker`, `agent-research-reader`, `agent-improver-research`, `lane-console-events`

```
Move the auditors and the helper agents to base Claude

The four auditors `agent-audit`, `hub-audit`, `agent-improver` and `hub-improver` (`opsctl/listen/audit.py`, `opsctl/selftest.py`) start as base Claude from their own entries in `opsctl/roles.json`, and so do the console's event turns, `lane-console-events` (`EVENT_ARGV` in `opsctl/console.py`). The helpers `Explore`, `ui-qa-checker`, `agent-research-reader` and `agent-improver-research` are started by another agent, not by the listener: they stay subagent definitions, cut to a short task and their tools, because a tool list is their only limit. Keep `AUDIT_DENY`, that the web readers have no tools but the web, that the event turn never reaches the owner's session, and the planted-fault self-tests, which must still find every fault.

Rules from the owner: replay first (three finished jobs per agent, on the tier they ran with, away from the real hub, GitHub and the owner; the agent stays off when one fails). No safety rule is lost: a sentence leaves the text only when code enforces it, shown by file and function or a test. Each agent can be undone alone, by setting its `modes` back to `[]`. Each task text is at most 150 words, with a cap in `scripts/verify.sh`. Follow "Moving a classic agent to the role table" in `docs/plans/minimal-instructions.md`, use the one role table and the one launch path, keep the agent files, and show words and first-turn tokens before and after in the PR.
```

**(g) Delete the agent files and forced-skill text no launch uses**

Agents: none, the clean-up after the others

```
Delete the agent files and forced-skill text no launch uses

Start only when every agent above runs from the table and none was undone in the last two weeks. Delete each file in `agents/` that no launch, subagent call or setup step uses, the templates and generators that only made those files (`agents-src/`, `scripts/gen_qualifiers.py`, `scripts/gen_ui_stages.py`), `agents/shared/hub-builder.md` once the page is its only copy, their word caps, `_classic_deny` and the `--agent` branch of `agents.command`, and the text that tells an agent to load skills at the start. After this the way back is a revert of this one pull request, so it changes nothing else. The rules on replays and on `modes` apply to the last check: one finished job per role replayed after the deletion.

Rules from the owner: replay first (three finished jobs per agent, on the tier they ran with, away from the real hub, GitHub and the owner; the agent stays off when one fails). No safety rule is lost: a sentence leaves the text only when code enforces it, shown by file and function or a test. Each agent can be undone alone, by setting its `modes` back to `[]`. Each task text is at most 150 words, with a cap in `scripts/verify.sh`. Follow "Moving a classic agent to the role table" in `docs/plans/minimal-instructions.md`, use the one role table and the one launch path, and show words and first-turn tokens before and after in the PR.
```
