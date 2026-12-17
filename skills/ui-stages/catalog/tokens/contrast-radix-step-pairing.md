---
id: contrast-radix-step-pairing
title: Contrast by step: Radix step 11/12 text on step 1/2 backgrounds
source: https://www.radix-ui.com/colors/docs/palette-composition/understanding-the-scale
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
A palette already exists and the contrast of its text steps is needed fast.

## Example
Own summary of the Radix Colors docs: step 11 is low-contrast text and step 12 high-contrast text; both are designed to meet set contrast
levels on a step 2 background of the same scale. Steps 9 and 10 are solid fills (white text on most, dark text on Sky, Mint, Lime, Yellow and Amber).
So: `--foreground` = 12 on `--background` = 1/2, `--muted-foreground` = 11, `--primary` = 9 with `--primary-foreground` white (or dark for the five light hues).

## Adapt to another stack
Still run the contrast check on the actual values: the guarantee is for the same scale on step 2, not for a mix of scales or a custom surface.

## Anti-patterns
Step 11 text on a step 9 fill. Assuming the guarantee holds on a different scale's background.

## Check
Each listed pair passes `check`.
