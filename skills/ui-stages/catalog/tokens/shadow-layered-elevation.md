---
id: shadow-layered-elevation
title: Shadow elevation: layered shadows from one light source
source: https://www.joshwcomeau.com/css/designing-shadows/
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Defining `--shadow-sm/md/lg` so cards, menus and dialogs look at different heights.

## Example
Own summary of Josh Comeau's article (all rights reserved, so nothing is copied): treat all elements as lit from one place, so every
shadow keeps the same x:y offset ratio; a higher element casts a farther, blurrier, fainter shadow; one `box-shadow` looks harsh, so
layer several whose offsets and blur roughly double; tint the shadow with the background's hue instead of pure black; define named
elevation levels and feed the color from a CSS variable. Layers cost paint time, so avoid animating them.

## Adapt to another stack
Store each level as a DTCG shadow array (see dtcg-composite-shadow) and join layers with commas into `--shadow-md`. Tailwind maps it to `shadow-md`.

## Anti-patterns
Pure black at 50% opacity. A different offset direction per component.

## Check
Three levels differ visibly and share one offset ratio; a dark theme still shows them (use a stronger alpha).
