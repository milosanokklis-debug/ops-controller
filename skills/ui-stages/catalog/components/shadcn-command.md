---
id: shadcn-command
title: shadcn/ui Command: search and quick actions
source: https://ui.shadcn.com/docs/components/command
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A command palette or a searchable list.

## Example
Own summary of the shadcn/ui Command docs (MIT): a command menu for search and quick actions, built on cmdk.
```tsx
const item = "relative flex cursor-default select-none items-center gap-2 rounded-sm px-2 py-1.5 text-sm outline-none data-[selected=true]:bg-accent data-[selected=true]:text-accent-foreground data-[disabled=true]:opacity-50"
const input = "flex h-10 w-full bg-transparent py-3 text-sm outline-none placeholder:text-muted-foreground"
```

## Adapt to another stack
The ARIA combobox with listbox pattern gives the same behaviour without cmdk.

## Anti-patterns
A palette with no empty state; no visible shortcut hint.

## Check
Typing filters, arrows move, Enter runs, Escape closes.
