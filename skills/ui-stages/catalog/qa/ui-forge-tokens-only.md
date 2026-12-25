---
id: ui-forge-tokens-only
title: ui-forge craft: tokens only, no hard-coded values
source: https://github.com/milosanokklis-debug/ops-controller/blob/6566a4e773b01eb9b011c8f34deb66a8082d1b68/skills/ui-forge/references/rubric.md
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Every stylesheet and component of a UI stage project.

## Example
Own summary of the source, tokens only.
```css
.card { padding: var(--space-4); border-radius: var(--radius); }
```

## Adapt to another stack
Colours, lengths and durations come from var(--token); arbitrary values go to tokens first. Described, not copied.

## Anti-patterns
padding: 13px; color: #777; an arbitrary bracket class.

## Check
Rule: hard-coded-value (via ui_components check_source). Owner: tokens.
