---
id: ui-forge-rubric-craft
title: ui-forge rubric: craft and function
source: https://github.com/milosanokklis-debug/ops-controller/blob/6566a4e773b01eb9b011c8f34deb66a8082d1b68/skills/ui-forge/references/rubric.md
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Final review of a screen at 1440 and 390 and the wide widths.

## Example
Own summary of the source, tokens only.
```css
.page { max-inline-size: var(--page-max); margin-inline: auto; }
```

## Adapt to another stack
The critic scores craft: wide widths with no dead band, mobile at 390, focus states, contrast over imagery, reduced motion. Described, not copied.

## Anti-patterns
Scoring from the code; a floating clipped element; shipping with unshot widths.

## Check
No static rule. Use the browser shots at 1440 and 390 and the rule ids for the rest. Owner: layout.
