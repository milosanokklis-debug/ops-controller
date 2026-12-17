---
id: shadcn-table
title: shadcn/ui Table: semantic table parts styled from tokens
source: https://ui.shadcn.com/docs/components/table
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Tabular data with rows and columns that compare. Not for layout.

## Example
Own summary of the shadcn/ui Table docs (MIT): a responsive table component made of the standard table parts.
```tsx
const row = "border-b border-border transition-colors hover:bg-muted/50 data-[state=selected]:bg-muted"
const head = "h-10 px-2 text-left align-middle font-medium text-muted-foreground"
const cell = "p-2 align-middle"
```

## Adapt to another stack
Keep real table elements in every stack; style with the same token classes.

## Anti-patterns
Div grids for tabular data; no caption or header cells.

## Check
Header cells use th with scope; the row hover and selected states are in the matrix.
