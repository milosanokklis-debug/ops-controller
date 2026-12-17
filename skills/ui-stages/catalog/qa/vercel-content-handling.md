---
id: vercel-content-handling
title: Vercel web interface guidelines: content handling
source: https://github.com/vercel-labs/web-interface-guidelines/blob/main/command.md
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Lists, cards and tables with user content.

## Example
Own summary of the source, tokens only.
```css
.title { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
```

## Adapt to another stack
Long, short and empty content all render; flex children get min-width 0.

## Anti-patterns
A layout that breaks on a 60 character name; blank space for empty arrays.

## Check
No static rule. Test with long and empty content at 390. Owner: state.
