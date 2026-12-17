---
id: vercel-focus-states
title: Vercel web interface guidelines: focus states
source: https://github.com/vercel-labs/web-interface-guidelines/blob/main/command.md
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Every interactive element.

## Example
Own summary of the source, tokens only.
```css
a:focus-visible, button:focus-visible { outline: var(--focus-width) solid var(--color-accent); }
```

## Adapt to another stack
Visible focus, :focus-visible over :focus, sticky bars must not cover the focused item.

## Anti-patterns
outline none with no replacement.

## Check
Rule: focus-outline-removed. Owner: qa.
