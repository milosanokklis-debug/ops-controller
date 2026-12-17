---
id: shadcn-dialog
title: shadcn/ui Dialog: modal with title, description and close
source: https://ui.shadcn.com/docs/components/dialog
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A task that needs focus: edit a record, confirm details. Not for a destructive confirmation (use alert-dialog).

## Example
Own summary of the shadcn/ui Dialog docs (MIT): a Radix Dialog that traps focus, closes on Escape and needs a Title for its accessible name.
```tsx
const overlay = "fixed inset-0 z-50 bg-foreground/50"
const content = "fixed left-1/2 top-1/2 z-50 grid w-full max-w-lg -translate-x-1/2 -translate-y-1/2 gap-4 rounded-lg border border-border bg-background p-6 shadow-lg"
```

## Adapt to another stack
A native dialog element with showModal() gives the focus trap; keep the same classes.

## Anti-patterns
A dialog without a title; focus left behind the overlay.

## Check
Focus enters on open and returns to the trigger on close; Escape closes.
