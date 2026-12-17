---
id: radix-accessibility-overview
title: Radix accessibility: what the primitives already do
source: https://www.radix-ui.com/primitives/docs/overview/accessibility
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Deciding whether to build a control from scratch. Start from a primitive.

## Example
Own summary of the Radix Primitives accessibility overview (MIT): keyboard interaction and WAI-ARIA design patterns are built in.
```tsx
.trigger:focus-visible { outline: none; box-shadow: 0 0 0 var(--ring-width) var(--ring); }
```

## Adapt to another stack
In another stack follow the matching APG pattern and test the keyboard.

## Anti-patterns
Overriding roles or tab order; removing the focus outline without a replacement.

## Check
Each interactive part has a visible focus-visible style and the documented keys work.
