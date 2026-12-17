---
id: shadcn-popover
title: shadcn/ui Popover: rich content next to its trigger
source: https://ui.shadcn.com/docs/components/popover
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Small interactive content: a date picker, a short form, a set of options.

## Example
Own summary of the shadcn/ui Popover docs (MIT): rich content in a portal, opened from a button.
```tsx
const content = "z-50 w-72 rounded-md border border-border bg-popover p-4 text-popover-foreground shadow-md outline-none"
```

## Adapt to another stack
The HTML popover attribute is the stack-free base; the classes are unchanged.

## Anti-patterns
Putting a tooltip-sized hint in a popover; no focus management.

## Check
Opens on click or Enter, Escape closes, focus returns to the trigger.
