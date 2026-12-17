---
id: wcag-1-4-12-text-spacing
title: WCAG 2.2 1.4.12 Text Spacing
source: https://www.w3.org/WAI/WCAG22/Understanding/text-spacing.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Content that must survive user style overrides of line, letter and word spacing.

## Example
Own summary of the source, tokens only.
```css
p { line-height: var(--leading-body); }
.label { min-height: var(--target-min); }
```

## Adapt to another stack
Let boxes grow with their text; avoid fixed heights on text containers.

## Anti-patterns
height on a button label; overflow hidden on a card with text; clipped text with user spacing.

## Check
No static rule. Apply the text-spacing bookmarklet values and look for clipped text. Owner: components.
