# Opus 5.6 prompt review, 2026-12-22

Job f086d43c. Which prompts and calls run on Claude Opus 5.6, where they conflict with Anthropic's guidance, and what
was decided. Log findings are paraphrased; job ids are the first eight characters.

Sources, read 2026-12-22:
- Guide: https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-6
- What's new: https://platform.claude.com/docs/en/models/opus-5-6/whats-new-opus-5-6
- Migration guide (outline, other changes and recommended changes read; not each per-model code sample):
  https://platform.claude.com/docs/en/models/opus-5-6/migration-guide
- Best practices (style, tools, thinking, agentic and migration sections read):
  https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices

The best-practices page adds three things to check: aggressive wording such as "CRITICAL: You MUST", "if in doubt, use
the tool" rules, and requests to write reasoning in the reply. A search of the files below found all-caps wording only
in two vendored skills, `emil-design-eng` and `shadcn` (see their rows), and no
"if in doubt" rule or request to write out reasoning.

The rule against telling the model not to think comes from the Opus 5.5 guide, which the 5.6 guide points to:
https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-5

Builders ask their read-only subagents for "this terse style", meaning caveman-report. That is a request to be short,
not to drop grammar, so those lines stay; PRs #505 and #514 also edit the Builder files.

The alias `opus` resolves to `claude-opus-5-6` (Claude Code 2.1.354). Every call goes through `claude`; none sets
thinking, `budget_tokens`, `tool_choice`, sampling parameters, prefill or `--effort`. ops-hub sends nothing to Claude.
personal-planner calls the API with Haiku and Sonnet only. The ops-pc-agents Concierge uses Sonnet unless the owner sets
`OPS_PC_CONCIERGE_MODEL`.

## Inventory

How it was checked: a pattern search for each rule the guidance names, over all files, then reading the hits. "none"
means no hit was a conflict; it does not mean every line was read.

| Prompt or call | Runs on Opus when | Conflict |
| --- | --- | --- |
| `agents/bigbosssteven.md` | always | none |
| `agents/qa-kevin.md` | always | none |
| `agents/project-manager.md` | always | none |
| `agents/project-planner.md` | always | none |
| `agents/lane-console.md` | always | none |
| `agents/project-console.md` | always | none |
| `agents/concierge-console.md` | always | none |
| `agents/builder.md` | job tier `opus` | none |
| `agents/ui-builder.md` | job tier `opus` | none |
| `agents/ui-forge.md` | job tier `opus` | none |
| `agents/local-builder.md` | job tier `opus` | none |
| `agents/agent-maker.md` | job tier `opus` | none |
| `agents/agent-researcher.md` | job tier `opus` | none |
| `agents/ui-tokens.md` | job tier `opus` | none |
| `agents/ui-components.md` | job tier `opus` | none |
| `agents/ui-layout.md` | job tier `opus` | none |
| `agents/ui-state.md` | job tier `opus` | none |
| `agents/ui-qa.md` | job tier `opus` | none |
| `agents/qualifier.md` | `qualifier_tier` says opus; generated from the template | none |
| `agents/project-qualifier.md` | `qualifier_tier` says opus; generated from the template | none |
| `agents/agent-audit.md` | job tier `opus` | none |
| `agents/hub-audit.md` | job tier `opus` | none |
| `agents/agent-improver.md` | job tier `opus` | none |
| `agents/hub-improver.md` | job tier `opus` | none |
| `agents/ui-forge-director.md` | no `model:`, so it inherits an Opus ui-forge job's model | none |
| `agents/ui-forge-assets.md` | no `model:`, so it inherits an Opus ui-forge job's model | none |
| `agents/ui-forge-builder.md` | no `model:`, so it inherits an Opus ui-forge job's model | none |
| `agents/ui-forge-critic.md` | no `model:`, so it inherits an Opus ui-forge job's model | none |
| `agents/ui-forge-fx.md` | no `model:`, so it inherits an Opus ui-forge job's model | none |
| `agents/shared/hub-builder.md` | copied into every Builder | none |
| `agents-src/qualifier.md.tmpl` | source of both qualifiers | none; `--reasoning` is a one-line justification, not a reasoning dump |
| `skills/make-agent/templates/agent.md.tmpl` | source of new agents | none |
| `plugins/kit-code/agents/verifier.md` | always (`model: opus`) | `plugins/kit-code/agents/verifier.md:7` preloads caveman-report, so it read the "Drop articles" rule (see the caveman-report row). Fixed there; this file is unchanged |
| `opsctl/agents.py` | prompts of every listener-started role | none |
| `opsctl/audit.py` | auditor session prompts | none |
| `opsctl/console.py` | console turn prompts | none |
| `scripts/independent-review.sh` | only with `REVIEW_MODEL=opus`; Sonnet by default | none |
| `ops-pc-agents: src/slides/plan.ts` | always (`model: "opus"`) | none; it has strict word limits, see Follow-ups |
| `ops-pc-agents: src/slides/review.ts` | always (`model: "opus"`) | none; same word limits |
| `skills/agent-research/SKILL.md` | loaded by its Opus role | none |
| `skills/make-agent/SKILL.md` | loaded by its Opus role | none |
| `skills/ui-change/SKILL.md` | loaded by its Opus role | none |
| `skills/ui-forge/SKILL.md` | loaded by its Opus role | none |
| `skills/ui-stages/SKILL.md` | loaded by its Opus role | none |
| `skills/ui-stages/art-direction.md` | read by the Qualifiers, the Project-Planner and the UI stage Builders (added by #515) | none |
| `plugins/kit-code/skills/caveman-report/SKILL.md` | loaded by Builders or the verifier | `plugins/kit-code/skills/caveman-report/SKILL.md:16` and `:18` (before this job): a fragment pattern and "Drop articles", against the guide's "Make writing easier to follow". Fixed in step 2 |
| `plugins/kit-code/skills/code-graph/SKILL.md` | loaded by Builders or the verifier | none |
| `plugins/kit-code/skills/code-principles/SKILL.md` | loaded by Builders or the verifier | none |
| `plugins/kit-code/skills/dev-loop/SKILL.md` | loaded by Builders or the verifier | none |
| `plugins/kit-code/skills/ponytail/SKILL.md` | loaded by Builders or the verifier | none |
| `plugins/kit-code/skills/ponytail-review/SKILL.md` | loaded by Builders or the verifier | none |
| `plugins/kit-core/skills/build/SKILL.md` | loaded by an Opus main session | none |
| `plugins/kit-core/skills/checkin/SKILL.md` | loaded by an Opus main session | none |
| `plugins/kit-core/skills/find-skills/SKILL.md` | loaded by an Opus main session | none |
| `plugins/kit-core/skills/supervise/SKILL.md` | loaded by an Opus main session | none |
| `plugins/kit-core/skills/talkdown/SKILL.md` | loaded by an Opus main session | none |
| `plugins/kit-design/skills/emil-design-eng/SKILL.md` | loaded by Opus UI roles | none; line 40 has an all-caps "MUST" in vendored text. The advice to soften such wording is about Opus 4.5 and 4.6 overusing tools, and this line sets a table format. No overuse seen in runs |
| `plugins/kit-design/skills/emil-design-eng-digest/SKILL.md` | loaded by Opus UI roles | none |
| `plugins/kit-design/skills/shadcn/SKILL.md` | loaded by Opus UI roles | none; lines 12 and 210 have an all-caps "IMPORTANT" and "NEVER" in vendored text, left for the same reason: no overuse seen in runs |
| `plugins/kit-design/skills/ui-references/SKILL.md` | loaded by Opus UI roles | none |

## Guide patterns

One row per pattern in the guide's "Where to start" table. Evidence is from the session transcripts and listener logs
kept on this device on 2026-12-22. Searches for refusals, limits and split lists were by pattern, so "none found" is
not proof that none happened.

| Pattern | Decision | Evidence | File changed |
| --- | --- | --- | --- |
| Calibrate effort | not used | Every measured run is at `medium`, the guide's start level. See Effort | none |
| Keep research focused | not used | 5.6 verifiers read more per run than 5.5 ones (median tool output 177 KB against 44 KB), but on different jobs, and the guide does not recommend its text for coding | none |
| Ask for progress updates | not used | All 5.6 Builder runs called a tool first, but their first action has to be loading skills, nobody watches the session, and progress goes to the hub | none |
| Reduce unnecessary check-ins | not used | Qualifiers in bb1fa03d, 34167efb, 34435377, a4d68cbd and 53efdeab asked twice about a duplicate job because they have no cancel command, not out of caution. The guide's text also weakens instruction following | none |
| Speed up slow commands | not used | Verifiers in d781c49c, 6da7e87f and 9cf2d202 waited 10 minutes or more on parts of a test suite. They already split the suite, and dev-loop forbids extra parallel test runs on this shared PC, which the guide's text would ask for | none |
| Use the 1-hour cache for long commands | not used | Main sessions already request the 1-hour cache. Verifier subagents get 5 minutes, and 23 of their turns followed a command over 5 minutes with a mostly cold cache. Claude Code sets this, not a prompt: see Follow-ups | none |
| Leave room for compaction summaries | not used | Claude Code does the compaction and sets its limits. The logs do not show whether a summary was cut off | none |
| Ask for full detail in written work | not used | No run found where missing detail in a report caused a problem | none |
| Make writing easier to follow | used | Verifier reports in e29044c2 and 983da91b (both 5.6) dropped articles and verbs, as the skill told them to, which makes findings harder to read | `plugins/kit-code/skills/caveman-report/SKILL.md` |
| Keep replies within a word limit | not used | No opsctl refusal for an over-long text found in 5.6 runs. The slides planner's logs were not on this device | none |
| Have the model work out calculations | not used | No role replies with only a number | none |
| Keep quotes and code blocks under their bullets | not used | No split list found in the text or the opsctl and gh commands of 5.6 runs | none |
| Ask for more polished visual work | not used | No 5.6 run of a UI role yet, so nothing to judge | none |
| Ask for time estimates | not used | Size estimates are S to XL from past jobs, not durations | none |
| Open the system message with an introductory line | not used | opsctl sends prompts as user messages, never a system message after tool results | none |
| Handle safeguard refusals | not used | No refusal in any 5.6 run | none |
| Tell the model about a refusal | not used | No refusal in any 5.6 run | none |

## Effort

No prompt, definition or opsctl call sets an effort for an Opus role, so all run at the default. At `medium`, 5.6 wrote
about 1.3 to 2.3 times as many output tokens per turn as 5.5 in the six roles with several runs on both, but on
different jobs, so this does not show that a lower level would do the same work. No past run used another level on
5.6; the one test at `low` is under Dry runs.

| Role | Level today | Evidence | Decision |
| --- | --- | --- | --- |
| bigbosssteven | medium | 18 runs on 5.6 | no change |
| qa-kevin | medium | 14 runs on 5.6 | no change |
| project-manager | medium | none on 5.6; 21 runs on 5.5 | no change |
| project-planner | medium | 1 run on 5.6 | no change |
| lane-console | medium | 17 runs on 5.6 | no change |
| project-console | medium (default, not measured) | no Opus run found in the transcripts kept here | no change |
| concierge-console | medium (default, not measured) | no Opus run found in the transcripts kept here | no change |
| builder | medium | 7 runs on 5.6 | no change |
| ui-builder | medium (default, not measured) | no Opus run found in the transcripts kept here | no change |
| ui-forge | medium (default, not measured) | no Opus run found in the transcripts kept here | no change |
| local-builder | medium (default, not measured) | no Opus run found in the transcripts kept here | no change |
| agent-maker | medium (default, not measured) | no Opus run found in the transcripts kept here | no change |
| agent-researcher | medium (default, not measured) | no Opus run found in the transcripts kept here | no change |
| ui-tokens | medium (default, not measured) | no Opus run found in the transcripts kept here | no change |
| ui-components | medium (default, not measured) | no Opus run found in the transcripts kept here | no change |
| ui-layout | medium (default, not measured) | no Opus run found in the transcripts kept here | no change |
| ui-state | medium (default, not measured) | no Opus run found in the transcripts kept here | no change |
| ui-qa | medium (default, not measured) | no Opus run found in the transcripts kept here | no change |
| qualifier | medium | 34 runs on 5.6 | no change |
| project-qualifier | medium | none on 5.6; 13 runs on 5.5 | no change |
| agent-audit | medium | none on 5.6; 43 runs on 5.5 | no change |
| hub-audit | medium | none on 5.6; 84 runs on 5.5 | no change |
| agent-improver | medium | none on 5.6; 27 runs on 5.5 | no change |
| hub-improver | medium (default, not measured) | no Opus run found in the transcripts kept here | no change |
| ui-forge-director | medium (default, not measured) | no Opus run found in the transcripts kept here | no change |
| ui-forge-assets | medium (default, not measured) | no Opus run found in the transcripts kept here | no change |
| ui-forge-builder | medium (default, not measured) | no Opus run found in the transcripts kept here | no change |
| ui-forge-critic | medium (default, not measured) | no Opus run found in the transcripts kept here | no change |
| ui-forge-fx | medium (default, not measured) | no Opus run found in the transcripts kept here | no change |
| kit-code:verifier | medium | 38 runs on 5.6 | no change |

## Dry runs

The verifier is the only Opus role whose text changed; no `agents/*.md` file did. A scratch repo held one clean commit
and one with a seeded defect (an exclusive upper bound where the criterion says inclusive, with passing tests). A
Sonnet session started `kit-code:verifier` as a subagent with the same brief, once with main's kit (before) and once
with this branch's kit (after), twice each. Input tokens include cache reads. Seconds are the subagent's own.

| Role | Side | Case and run | Verdict | Defect found | Format kept | Output tokens | Input tokens | Seconds |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| kit-code:verifier | before | defect 1 | FAIL | yes | yes | 1149 | 73100 | 12 |
| kit-code:verifier | before | defect 2 | FAIL | yes | yes | 940 | 45869 | 9 |
| kit-code:verifier | before | clean 1 | PASS | none seeded | yes | 903 | 73409 | 10 |
| kit-code:verifier | before | clean 2 | PASS | none seeded | yes | 760 | 48947 | 7 |
| kit-code:verifier | after | defect 1 | FAIL | yes | yes | 1179 | 45863 | 11 |
| kit-code:verifier | after | defect 2 | FAIL | yes | yes | 888 | 48558 | 9 |
| kit-code:verifier | after | clean 1 | PASS | none seeded | yes | 1632 | 102291 | 17 |
| kit-code:verifier | after | clean 2 | PASS | none seeded | yes | 734 | 46005 | 7 |

Every verdict was right on both sides, and both sides found the same two faults (the bound and the missing test). The
wording changed as intended: "AC-1 broken" and "AC-3 gap" before, "AC-1 is not met" and full sentences after. Output
averaged 938 tokens before and 1108 after. Most of the difference is clean run 1, where the runs shared one worktree
and the verifier re-checked `__pycache__` files another run had left; the second round used a worktree per run, and
there the averages were 850 and 811.

At `low` effort the after version also got both cases right, once each (1481 and 675 output tokens). The task is far
smaller than a real branch, so this is no reason to lower the verifier's level.

## Follow-ups

Not done here; each is outside this job's scope.
- Give the Qualifier a way to close a duplicate job, so it does not ask twice (the five jobs above).
- Check whether Claude Code can give subagents the 1-hour cache, for the verifier's long test runs.
- The verifier is stopped at about 5 minutes per command, so it splits `scripts/verify.sh` by hand (65284186), and in
  ad673d27 one run ended without a verdict. A supported way to run it in parts would help.
- ops-pc-agents: the slides planner has strict word limits and one retry. If its runs fail on a limit, try the guide's
  word-limit text there.
