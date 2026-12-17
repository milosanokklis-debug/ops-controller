---
id: shadcn-context-menu
title: shadcn/ui Context Menu: right-click actions
source: https://ui.shadcn.com/docs/components/context-menu
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Secondary actions on a surface; never the only way to reach an action.

## Example
Own summary of the shadcn/ui Context Menu docs (MIT): a menu of actions triggered by a right click.
```tsx
const content = "z-50 min-w-32 rounded-md border border-border bg-popover p-1 text-popover-foreground shadow-md"
const item = "flex cursor-default select-none items-center rounded-sm px-2 py-1.5 text-sm outline-none data-[highlighted]:bg-accent"
```

## Adapt to another stack
Reuse the dropdown classes; listen for contextmenu and the keyboard menu key.

## Anti-patterns
The only path to a feature; a menu with no keyboard route.

## Check
The same action is reachable from a visible control.
