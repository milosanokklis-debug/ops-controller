---
id: shadcn-toggle
title: shadcn/ui Toggle: a pressed or not pressed button
source: https://ui.shadcn.com/docs/components/toggle
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A tool button that stays pressed: bold, filter, view mode.

## Example
Own summary of the shadcn/ui Toggle docs (MIT): a two-state button.
```tsx
const toggle = "inline-flex items-center justify-center gap-2 rounded-md px-3 text-sm font-medium hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50 data-[state=on]:bg-accent data-[state=on]:text-accent-foreground"
```

## Adapt to another stack
A button with aria-pressed gives the same semantics.

## Anti-patterns
A toggle that changes its own label; pressed shown only by colour.

## Check
aria-pressed matches the visual state; Space and Enter flip it.
