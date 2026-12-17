---
id: shadcn-scroll-area-panel
title: shadcn/ui ScrollArea: a scrolling panel with fixed size
source: https://ui.shadcn.com/docs/components/scroll-area
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A sidebar list, a side panel or a table wrapper that scrolls inside the page instead of growing it.

## Example
Own summary of the source page, tokens only.
```tsx
// own summary of the ScrollArea docs
export function SidebarList({ children }: { children: React.ReactNode }) {
  return (
    <ScrollArea className="h-full rounded-md border p-2">
      {children}
      <ScrollBar orientation="vertical" />
    </ScrollArea>
  )
}
```

## Adapt to another stack
Plain CSS: overflow auto on a box with a height from the layout grid; style the scrollbar with scrollbar-color.

## Anti-patterns
Nested scroll areas; a scroll area with no height so it never scrolls; hiding the only scroll cue.

## Check
The panel scrolls on its own and the page header stays in view.
