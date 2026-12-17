---
id: axe-duplicate-id-aria
title: axe rule duplicate-id-aria
source: https://dequeuniversity.com/rules/axe/4.10/duplicate-id-aria
license: MPL-2.0
copied: false
read_on: 2026-12-17
---

## When to use
Components rendered many times, label targets.

## Example
Own summary of the source, tokens only.
```tsx
<input id={useId()} />
```

## Adapt to another stack
Generate ids per instance (useId); a repeated id breaks for and aria references.

## Anti-patterns
A hard-coded id inside a list item.

## Check
Rule: duplicate-id. Owner: components.
