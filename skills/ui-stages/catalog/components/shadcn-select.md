---
id: shadcn-select
title: shadcn/ui Select: a listbox opened from a trigger
source: https://ui.shadcn.com/docs/components/select
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A choice from a fixed list of 5 or more options that must not be typed.

## Example
Own summary of the shadcn/ui Select docs (MIT): a trigger button opens a list of options built on the Radix Select primitive. Highlighted and selected items are styled through data attributes.
```tsx
const trigger = "flex h-9 w-full items-center justify-between rounded-md border border-input bg-transparent px-3 text-sm focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
const item = "relative flex cursor-default select-none items-center rounded-sm px-2 py-1.5 text-sm outline-none data-[highlighted]:bg-accent data-[highlighted]:text-accent-foreground data-[disabled]:opacity-50"
```

## Adapt to another stack
Without Radix use a native select styled with the Input classes, or an ARIA listbox with the same item classes.

## Anti-patterns
A div that looks like a select but has no listbox role or keyboard support.

## Check
Arrow keys move the highlight, Enter selects, Escape closes; trigger shows focus-visible.
