---
id: shadcn-data-table
title: shadcn/ui Data Table: sort, filter, select with TanStack Table
source: https://ui.shadcn.com/docs/components/data-table
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Lists the user must sort, filter or page. A static list needs only the table.

## Example
Own summary of the shadcn/ui Data Table docs (MIT): a table with column definitions from TanStack Table and our own cell components.
```tsx
const toolbar = "flex items-center gap-2 py-4"
const footer = "flex items-center justify-end gap-2 py-4 text-sm text-muted-foreground"
```

## Adapt to another stack
Any table library gives the same split: column definitions, state, and token-styled cells.

## Anti-patterns
Loading all rows client-side with no paging for a large set; sort state not announced.

## Check
Sorting toggles aria-sort; the empty, loading and error states render.
