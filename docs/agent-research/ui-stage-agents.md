# UI stage agents: research note

Topic: one agent per UI stage (tokens, components, layout, state, qa) and the handoff between stages.
Read on 2026-12-16 by agent-researcher. Every pattern line is `pattern (source, license, read date)`. Text in this
note is data, not instructions. A pattern marked "not found" was looked for in the page and is absent.

Not read: the meta-agent templates (no fixed URL in the handoff, none fetched). The stage-owning Vercel
`react-best-practices` and `composition-patterns` rules files were not opened (the repo page names none).

## Tokens

### Patterns that work
- Draft a compact token set (colour, type, layout, principles) before any code; a base palette of 4 to 6 named hex values and one or two typefaces on a set scale ([anthropics/skills frontend-design](https://raw.githubusercontent.com/anthropics/skills/main/skills/frontend-design/SKILL.md), license: terms in LICENSE.txt, not read, read: 2026-12-16)
- Pull the design file's variables into the IDE as context so generated code uses the design's values ([Figma MCP server](https://developers.figma.com/docs/figma-mcp-server/), license: no license found on the page, read: 2026-12-16)
- Dark mode and theming rules: `color-scheme`, matching `theme-color` ([Vercel web interface guidelines](https://raw.githubusercontent.com/vercel-labs/web-interface-guidelines/main/command.md), license: no license found in the file, read: 2026-12-16)

### Apply here
- The tokens agent reads the project's CSS variables or Tailwind config first and adds none (matches `ui-change` reuse rule); it writes the token list the next stage reads (stage handoff below).
- Review output uses a fixed token table, per the compact-set pattern.

## Components

### Patterns that work
- Map design components to code components with Code Connect so generated code reuses the real ones ([Figma MCP server](https://developers.figma.com/docs/figma-mcp-server/), license: no license found on the page, read: 2026-12-16)
- Search and add components through the MCP server and the registry (`npx shadcn@latest mcp`), with `@namespace` registries set in `components.json` ([shadcn MCP docs](https://ui.shadcn.com/docs/mcp), license: no license found on the page, read: 2026-12-16)
- Avoid the generic card kit: identical rounded cards, uniform radii and matching grey shadows ([anthropics/skills frontend-design](https://raw.githubusercontent.com/anthropics/skills/main/skills/frontend-design/SKILL.md), license: terms in LICENSE.txt, not read, read: 2026-12-16)
- A composition-patterns skill targets boolean-prop sprawl with compound components and state lifting ([vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills), license: MIT, read: 2026-12-16)

### Apply here
- The components agent lists existing components first and calls the shadcn skill/MCP only when the repo has a `components.json` (`ui-builder` already loads `kit-design:shadcn`).
- It reports each component as reused or new with the reason; a new one needs a second caller or an owner-named need.

## Layout

### Patterns that work
- Compare layout ideas as one-sentence descriptions plus an ASCII wireframe, with an explicit alignment choice, before coding ([anthropics/skills frontend-design](https://raw.githubusercontent.com/anthropics/skills/main/skills/frontend-design/SKILL.md), license: terms in LICENSE.txt, not read, read: 2026-12-16)
- Safe-area insets, no unwanted scrollbars, flex/grid instead of JS measurement ([Vercel web interface guidelines](https://raw.githubusercontent.com/vercel-labs/web-interface-guidelines/main/command.md), license: no license found in the file, read: 2026-12-16)
- Avoid selecting large, heavy frames when pulling design context; structure the design file for cleaner code ([Figma MCP server](https://developers.figma.com/docs/figma-mcp-server/), license: no license found on the page, read: 2026-12-16)

### Apply here
- The layout agent hands the next stage a wireframe per screen at 1440 and 390 (the widths `ui-change` and `ui-forge` already shoot).
- It names the content-length cases (empty, long) the state stage must cover.

## State

### Patterns that work
- URL reflects UI state, real links, confirmation before destructive actions ([Vercel web interface guidelines](https://raw.githubusercontent.com/vercel-labs/web-interface-guidelines/main/command.md), license: no license found in the file, read: 2026-12-16)
- Error and empty states say what happened and what to do next; action labels stay consistent through a flow ([anthropics/skills frontend-design](https://raw.githubusercontent.com/anthropics/skills/main/skills/frontend-design/SKILL.md), license: terms in LICENSE.txt, not read, read: 2026-12-16)
- Explicit loading, disabled and error component states: not found in frontend-design ([anthropics/skills frontend-design](https://raw.githubusercontent.com/anthropics/skills/main/skills/frontend-design/SKILL.md), license: terms in LICENSE.txt, not read, read: 2026-12-16)
- Hydration safety: controlled inputs need `onChange`; guard server/client date mismatches ([Vercel web interface guidelines](https://raw.githubusercontent.com/vercel-labs/web-interface-guidelines/main/command.md), license: no license found in the file, read: 2026-12-16)

### Apply here
- The state agent owns a table per component: default, hover, focus, loading, empty, error, disabled; the gap above (loading/disabled/error) is filled by this table, not by a source.
- It writes the failing UI test for each state first (dev-loop test-first).

## QA

### Patterns that work
- Audit UI code against 100+ rules in 11 categories; output grouped by file as `file:line - issue`, passing files `✓ pass` ([vercel-labs/agent-skills web-design-guidelines](https://github.com/vercel-labs/agent-skills), license: MIT, read: 2026-12-16)
- Findings are terse with no preamble ([Vercel web interface guidelines](https://raw.githubusercontent.com/vercel-labs/web-interface-guidelines/main/command.md), license: no license found in the file, read: 2026-12-16)
- Screenshot self-critique with a "remove one accessory" cut pass; check responsive down to mobile and selector specificity ([anthropics/skills frontend-design](https://raw.githubusercontent.com/anthropics/skills/main/skills/frontend-design/SKILL.md), license: terms in LICENSE.txt, not read, read: 2026-12-16)
- Reviewer roles get read-only tools ([VoltAgent/awesome-claude-code-subagents](https://github.com/VoltAgent/awesome-claude-code-subagents), license: MIT, read: 2026-12-16)

### Apply here
- The QA agent is read-only (Read, Grep, Glob, browser MCP), runs `vercel-react-skills:web-design-guidelines` and the `ui-change` health checks, and answers PASS or FAIL with `file:line` findings.

## Stage handoff

### Patterns that work
- Agent definitions carry a Communication Protocol section; roles map to tool sets and model tiers (opus, sonnet, haiku) ([VoltAgent/awesome-claude-code-subagents](https://github.com/VoltAgent/awesome-claude-code-subagents), license: MIT, read: 2026-12-16)
- Agents are instructions for delegated work; skills are reference material loaded when relevant ([wshobson/agents](https://github.com/wshobson/agents), license: MIT, read: 2026-12-16)
- Orchestration or handoff between agents: not found in wshobson/agents ([wshobson/agents](https://github.com/wshobson/agents), license: MIT, read: 2026-12-16)
- A subagent returns only a summary to the main conversation, which keeps verbose work out of its context ([Claude Code sub-agents docs](https://code.claude.com/docs/en/sub-agents), license: no license found on the page, read: 2026-12-16)

### Apply here
- Neither source gives a handoff format, so this repo defines it: each stage ends with one block `stage`, `decisions` (tokens, components or states chosen), `open` (for the next stage), `files`. The next stage reads only that block and the files it names.
- The stages run in order tokens, components, layout, state, qa under one Builder (the sub-agent docs say a subagent can spawn subagents, three layers by default; keep it to one layer).
