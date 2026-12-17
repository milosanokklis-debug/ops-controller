---
id: contrast-ui-components-3-1
title: Contrast pair for UI parts: 3:1 for borders, icons and focus rings
source: https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Input borders, checkbox outlines, icons that carry meaning, and focus rings.

## Example
Own summary of WCAG 2.2 SC 1.4.11 (AA): visual cues needed to recognise a control or its state (selected, focused) must reach 3:1 against
adjacent colors; disabled controls are exempt; a focus indicator must reach 3:1; only the parts of a graphic needed to understand it count.
A border is not needed when text or an icon already identifies the control. 2.999 fails.

## Adapt to another stack
Add pairs such as `color.light.border` on `color.light.background` to `$extensions.ui-tokens.pairs` with a 3:1 limit; today `check` enforces 4.5 for listed pairs, so keep 3:1 pairs in the STAGES.md `open:` note or a separate list.

## Anti-patterns
A 1px `border-neutral-200` on white as the only sign of an input. Focus rings that rely on the browser default colour with no check.

## Check
The input border, icon and ring each measured at 3:1 or more in both themes.
