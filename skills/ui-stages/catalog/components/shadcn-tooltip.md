---
id: shadcn-tooltip
title: shadcn/ui Tooltip: a short hint on hover and focus
source: https://ui.shadcn.com/docs/components/tooltip
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Naming an icon button, or one short extra fact.

## Example
Own summary of the shadcn/ui Tooltip docs (MIT): a popup with information related to an element when it gets focus or the pointer is over it.
```tsx
const tip = "z-50 rounded-md bg-primary px-3 py-1.5 text-xs text-primary-foreground animate-in fade-in-0"
```

## Adapt to another stack
Use aria-describedby from the trigger to the tip element.

## Anti-patterns
Essential information only in a tooltip; no touch alternative.

## Check
Shows on focus as well as hover; Escape hides it.
