---
id: axe-meta-viewport
title: axe rule meta-viewport
source: https://dequeuniversity.com/rules/axe/4.10/meta-viewport
license: MPL-2.0
copied: false
read_on: 2026-12-17
---

## When to use
Every page head.

## Example
Own summary of the source, tokens only.
```html
<meta name="viewport" content="width=device-width, initial-scale=1">
```

## Adapt to another stack
Never disable zoom; a maximum-scale under 2 also fails.

## Anti-patterns
user-scalable=no; maximum-scale=1.

## Check
Rule: viewport-zoom. Owner: layout.
