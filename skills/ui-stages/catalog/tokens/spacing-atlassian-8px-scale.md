---
id: spacing-atlassian-8px-scale
title: Spacing scale on an 8px base with a 4px half step
source: https://atlassian.design/foundations/spacing
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Deciding which spacing steps exist and what each is for.

## Example
Own summary of the Atlassian Design System spacing page: an 8px base unit (`space.100`), every other token a multiple
(`025` 2px, `050` 4px, `075` 6px, `100` 8px, `150` 12px, `200` 16px, `300` 24px, `400` 32px, `600` 48px, `800` 64px, `1000` 80px).
Use 0-8px inside compact controls, 12-24px for buttons and cards, 32-80px between page regions. Tokens, not raw values.

## Adapt to another stack
Map to Tailwind: `--spacing: 0.25rem` with steps 2 (8px), 4 (16px), 6 (24px), 8 (32px) as the common ones.

## Anti-patterns
Odd values (7px, 13px). Page-level gaps for inside-control spacing.

## Check
All padding and gaps in the diff are multiples of the base.
