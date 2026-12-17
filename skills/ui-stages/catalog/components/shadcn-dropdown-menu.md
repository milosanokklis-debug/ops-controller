---
id: shadcn-dropdown-menu
title: shadcn/ui Dropdown Menu: actions from a button
source: https://ui.shadcn.com/docs/components/dropdown-menu
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A list of actions on one object (row actions, account menu).

## Example
Own summary of the shadcn/ui Dropdown Menu docs (MIT): a menu of actions opened by a button, built on the Radix Dropdown Menu.
```tsx
const item = "relative flex cursor-default select-none items-center gap-2 rounded-sm px-2 py-1.5 text-sm outline-none data-[highlighted]:bg-accent data-[highlighted]:text-accent-foreground data-[disabled]:opacity-50"
const content = "z-50 min-w-32 rounded-md border border-border bg-popover p-1 text-popover-foreground shadow-md"
```

## Adapt to another stack
ARIA menu button pattern: a button with aria-haspopup and a role=menu list.

## Anti-patterns
Navigation links in an action menu; icon-only items without names.

## Check
Arrow keys move, type-ahead jumps, Escape closes and returns focus.
