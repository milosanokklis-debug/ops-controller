---
id: axe-target-size
title: axe rule target-size
source: https://dequeuniversity.com/rules/axe/4.10/target-size
license: MPL-2.0
copied: false
read_on: 2026-12-17
---

## When to use
Small controls and dense toolbars.

## Example
Own summary of the source, tokens only.
```css
a.action { min-width: var(--target-min); min-height: var(--target-min); }
```

## Adapt to another stack
Targets of 24 by 24 CSS px or enough spacing; same threshold as WCAG 2.5.8.

## Anti-patterns
Stacked 16 px icon buttons.

## Check
Rule: target-size. Owner: components.
