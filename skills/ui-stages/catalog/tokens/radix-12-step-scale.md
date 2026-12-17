---
id: radix-12-step-scale
title: Radix Colors 12-step scale: what each step is for
source: https://www.radix-ui.com/colors/docs/palette-composition/understanding-the-scale
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Choosing which palette step goes to which role instead of eyeballing.

## Example
Own summary of the Radix Colors docs:
- 1-2: app and subtle backgrounds (cards, sidebars, striped rows).
- 3 / 4 / 5: a component's normal, hover and pressed/selected background.
- 6 / 7 / 8: subtle border, interactive border, strong border and focus ring.
- 9 / 10: solid backgrounds (the purest color) and its hover. Most step 9 colors take white text; Sky, Mint, Lime, Yellow, Amber take dark text.
- 11 / 12: low- and high-contrast text, designed to pass contrast on a step 2 background of the same scale.

## Adapt to another stack
Map the roles to semantic names once: `--background` = 1, `--surface` = 2, `--primary` = 9, `--muted-foreground` = 11, `--foreground` = 12. Our generated 11-step ramp (`50..950`) follows the same idea: pick steps by role.

## Anti-patterns
Using step 9 for body text. Mixing steps from two scales for one component.

## Check
A role-to-step table exists in `design/tokens.json` or the STAGES.md line, and text pairs pass `check`.
