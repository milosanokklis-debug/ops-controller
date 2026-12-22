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
the tool" rules, and requests to write reasoning in the reply. A search of the files below found none of them.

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
| `plugins/kit-code/agents/verifier.md` | always (`model: opus`) | `plugins/kit-code/agents/verifier.md:7` preloads caveman-report, so it read the rule above. Fixed there; this file is unchanged |
| `opsctl/agents.py` | prompts of every listener-started role | none |
| `opsctl/audit.py` | auditor session prompts | none |
| `opsctl/console.py` | console turn prompts | none |
| `ops-pc-agents: src/slides/plan.ts` | always (`model: "opus"`) | none; it has strict word limits, see Follow-ups |
| `ops-pc-agents: src/slides/review.ts` | always (`model: "opus"`) | none; same word limits |
| `skills/agent-research/SKILL.md` | loaded by its Opus role | none |
| `skills/make-agent/SKILL.md` | loaded by its Opus role | none |
| `skills/ui-change/SKILL.md` | loaded by its Opus role | none |
| `skills/ui-forge/SKILL.md` | loaded by its Opus role | none |
| `skills/ui-stages/SKILL.md` | loaded by its Opus role | none |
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
