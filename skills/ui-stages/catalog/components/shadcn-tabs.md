---
id: shadcn-tabs
title: shadcn/ui Tabs: one panel at a time
source: https://ui.shadcn.com/docs/components/tabs
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Peer views of the same object that switch without leaving the page.

## Example
Own summary of the shadcn/ui Tabs docs (MIT): layered sections of content, one tab panel visible at a time.
```tsx
const list = "inline-flex h-9 items-center rounded-lg bg-muted p-1 text-muted-foreground"
const trigger = "inline-flex items-center rounded-md px-3 py-1 text-sm font-medium transition-colors focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50 data-[state=active]:bg-background data-[state=active]:text-foreground"
```

## Adapt to another stack
ARIA tabs pattern: role tablist, tab, tabpanel with roving tabindex.

## Anti-patterns
Tabs that navigate to other pages (use links); more than about 6 tabs.

## Check
Arrow keys move between tabs; the panel is labelled by its tab.
