# Minimal agent instructions: plan

Status: in use. The follow-ups F1 to F11 shorten the agent files. In AI-managed projects the Builder has no agent file: see "Base Claude and the role table".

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
1. Make the branch and open a draft PR (`gh pr create --draft`) before the first step.
   `opsctl job progress --text "PR opened" --pr-url <url>`.
2. Per step: write the failing test, change the code, run only that step's test, push to
   the draft, then `opsctl job progress --step i --of n` with its proof.
3. After the last step: merge the default branch, run the full build and the
   repo's full checks once, record the checklist.
4. `opsctl job done` marks the PR ready; the gate decides the merge. With QA Kevin:
   `opsctl job qa-request`, then done after his PASS.
5. Stuck on tooling, auth or CI after two tries:
   `opsctl job flag set --kind devops --reason "<exact error>"`, post progress, end.
   A question: `opsctl job ask --text "<question and your recommended answer>"`, end.
6. Resumed from devops (red CI) or QA FAIL: pull, fix on the same branch and PR, push.
How the hub works: `opsctl docs guide`.
```

This is a rewording of the loop the Builder runs today. No call, flag or order changes. Critical mode keeps its gate (reviewers, verifier, `opsctl job review`) as a short section after the loop.

## Base Claude and the role table

Owner's decision (2026-12-26): "Base Claude is goated, ensure that in the new build base Claude is the builder with minimal instructions. In fact all agents should have minimal instructions and instead different sets of tasks, managed permissions to do different things."

So in AI-managed projects (`mode: managed`) a role is plain Claude Code: no agent file, no forced skills, no changed system prompt. Two things set it apart, its task and its permissions, and both are one entry in `opsctl/roles.json`. Where a later section of the managed-mode project says "a new agent file", it means an entry in this table. Classic projects still start the agent files.

| Field | Holds |
|---|---|
| `modes` | Where the listener starts the role from the table: `["managed"]` (`pm`: also on standing boards), or `[]` for not yet |
| `task` | What the role is given and what it must hand back |
| `model` | `null` for the job's tier, or `sonnet`, `opus` |
| `tools` | `null` for all built-in tools, or the list of built-in tools it gets |
| `allow` | `null` for every command, or the only rules that pass (the session then runs in `dontAsk`, because `bypassPermissions` ignores an allow list) |
| `deny` | Names of deny groups (`DENY_GROUPS` in `opsctl/agents.py`) and raw permission rules |

To add a role:
1. Add the entry. A missing field, an unknown field or an unknown deny group stops `opsctl` at start with the role's name.
2. Add its word cap as `role:<name>=<words>` in `scripts/verify.sh`. A role without a cap fails the check.
3. Leave `modes` empty until the listener can start it. The Builder and the project manager (`pm`, from `_launch_aux`) start from the table now; the other auxiliary roles still start their agent files, and the section that builds a role connects it.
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
