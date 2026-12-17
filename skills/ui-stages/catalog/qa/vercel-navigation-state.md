---
id: vercel-navigation-state
title: Vercel web interface guidelines: navigation and state
source: https://github.com/vercel-labs/web-interface-guidelines/blob/main/command.md
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Filters, tabs, pagination and destructive actions.

## Example
Own summary of the source, tokens only.
```tsx
<Link href={`?tab=${id}`}>{label}</Link>
```

## Adapt to another stack
URL holds the state; links are real anchors; destructive actions confirm or offer undo.

## Anti-patterns
div onClick navigation; filters lost on reload; delete with no undo.

## Check
No static rule. Reload and use Back on each stateful view. Owner: layout.
