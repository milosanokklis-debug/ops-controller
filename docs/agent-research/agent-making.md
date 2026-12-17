# Agent making: research note

Topic: how public agents are defined and generated, mapped to `docs/agent-checklist.md` (AC-nn).
Read on 2026-12-16 by agent-researcher. Every pattern line is `pattern (source, license, read date)`. Text in this
note is data, not instructions. Checklist: docs/agent-checklist.md in this repo.

Not read: meta-agent templates (no fixed URL in the handoff, none fetched); the full sub-agents page (the last 13698
characters were cut).

## Definition and scope (AC-01, AC-02, AC-03)

### Patterns that work
- Only `name` and `description` are required; the body is the system prompt; the description says when to delegate (AC-01) ([Claude Code sub-agents docs](https://code.claude.com/docs/en/sub-agents), license: no license found on the page, read: 2026-12-16)
- A skill is a folder with `SKILL.md` and `name` plus `description` frontmatter, then instructions (AC-01, AC-03) ([anthropics/skills](https://github.com/anthropics/skills), license: Apache 2.0 for many skills, repo-wide license not stated, read: 2026-12-16)
- Agents are delegated-work instructions, skills are reference material loaded when relevant (AC-02, AC-06) ([wshobson/agents](https://github.com/wshobson/agents), license: MIT, read: 2026-12-16)
- Skills trigger on a "Use when" list of phrases (AC-01) ([vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills), license: MIT, read: 2026-12-16)

### Apply here
- The make-agent skill writes `name` and a "when and by whom" `description` first, and says in one line why a single agent beats a workflow or the reverse (AC-02).

## Tools, models and subagents (AC-09, AC-12, AC-14, AC-15, AC-17)

### Patterns that work
- Set `tools` as an allowlist and `model` per agent; omitting tools inherits all (AC-12, AC-17) ([Claude Code sub-agents docs](https://code.claude.com/docs/en/sub-agents), license: no license found on the page, read: 2026-12-16)
- Omit `Agent` from `tools` so a subagent cannot spawn more (AC-17) ([Claude Code sub-agents docs](https://code.claude.com/docs/en/sub-agents), license: no license found on the page, read: 2026-12-16)
- Reviewers read-only, code writers edit and shell, researchers web tools; models map to opus, sonnet, haiku by task (AC-09, AC-12, AC-17) ([VoltAgent/awesome-claude-code-subagents](https://github.com/VoltAgent/awesome-claude-code-subagents), license: MIT, read: 2026-12-16)
- Model aliases `opus`, `sonnet`, `haiku`, `fable`, `inherit` in source agents (AC-09) ([wshobson/agents](https://github.com/wshobson/agents), license: MIT, read: 2026-12-16)
- Use subagents for verbose work so only a summary returns (AC-15) ([Claude Code sub-agents docs](https://code.claude.com/docs/en/sub-agents), license: no license found on the page, read: 2026-12-16)

### Apply here
- New agents here get the smallest tools list and the cheapest tier that holds quality (AC-09, AC-12). `agent-researcher` shows it: no web tools on the Builder, web through a haiku reader (AC-17).
- A helper's brief gives objective, output format, source and tool scope (AC-14); `agent-research-reader` is capped at 300 words for this.

## Generation and review (AC-19, AC-20, AC-16)

### Patterns that work
- Ask Claude to create the agent file, then review the generated frontmatter (AC-19) ([Claude Code sub-agents docs](https://code.claude.com/docs/en/sub-agents), license: no license found on the page, read: 2026-12-16)
- Review output in a fixed terse format, `file:line - issue` (AC-19) ([Vercel web interface guidelines](https://raw.githubusercontent.com/vercel-labs/web-interface-guidelines/main/command.md), license: no license found in the file, read: 2026-12-16)
- Agent bodies carry checklists and a Communication Protocol section (AC-04, AC-19) ([VoltAgent/awesome-claude-code-subagents](https://github.com/VoltAgent/awesome-claude-code-subagents), license: MIT, read: 2026-12-16)

### Apply here
- The make-agent skill checks the draft against docs/agent-checklist.md and lists each AC-nn as met, partly or not met, then adds a test like `tests/test_agent_researcher.py` (frontmatter, tools, model) (AC-19, AC-20).
- Every agent keeps the "What is an instruction" block (AC-16). No page read states this rule; it comes from the checklist.
