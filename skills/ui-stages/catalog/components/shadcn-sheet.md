---
id: shadcn-sheet
title: shadcn/ui Sheet: a dialog docked to an edge
source: https://ui.shadcn.com/docs/components/sheet
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Secondary panels: filters, a detail view, mobile navigation.

## Example
Own summary of the shadcn/ui Sheet docs (MIT): it extends Dialog to show content that complements the main screen.
```tsx
const side = "fixed inset-y-0 right-0 z-50 h-full w-3/4 max-w-sm border-l border-border bg-background p-6 shadow-lg transition-transform duration-300 data-[state=closed]:translate-x-full"
```

## Adapt to another stack
Use the same classes on any drawer element, and keep the dialog focus rules.

## Anti-patterns
A sheet that holds a long form that should be a page.

## Check
Opens from the named side, traps focus, closes on Escape.
