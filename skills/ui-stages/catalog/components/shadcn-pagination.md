---
id: shadcn-pagination
title: shadcn/ui Pagination: page links with previous and next
source: https://ui.shadcn.com/docs/components/pagination
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A list split into pages with a known page count.

## Example
Own summary of the shadcn/ui Pagination docs (MIT): page navigation with next and previous links.
```tsx
const link = "inline-flex size-9 items-center justify-center rounded-md text-sm hover:bg-accent aria-[current=page]:border aria-[current=page]:border-border"
```

## Adapt to another stack
A nav with aria-label and links; keep the same current-page rule.

## Anti-patterns
Pagination for a feed that should load more; links that are buttons.

## Check
Current page is marked with aria-current; previous is disabled on the first page.
