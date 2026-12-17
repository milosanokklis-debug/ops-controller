---
id: axe-tabindex
title: axe rule tabindex
source: https://dequeuniversity.com/rules/axe/4.10/tabindex
license: MPL-2.0
copied: false
read_on: 2026-12-17
---

## When to use
Anything with a tabindex attribute.

## Example
Own summary of the source, tokens only.
```html
<div tabindex="0" role="region" aria-label="Log">
```

## Adapt to another stack
Use 0 or -1 only.

## Anti-patterns
tabindex="5" to fix tab order.

## Check
Rule: tabindex-positive. Owner: components.
