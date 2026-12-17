---
id: shadcn-resizable-split-layout
title: shadcn/ui Resizable: draggable split panels
source: https://ui.shadcn.com/docs/components/resizable
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Editors and inspectors where the user sets the width of a list beside a detail pane.

## Example
Own summary of the source page, tokens only.
```tsx
// own summary of the Resizable docs (built on react-resizable-panels)
export function Split({ list, detail }: { list: React.ReactNode; detail: React.ReactNode }) {
  return (
    <ResizablePanelGroup orientation="horizontal" className="rounded-md border">
      <ResizablePanel defaultSize={30}>{list}</ResizablePanel>
      <ResizableHandle withHandle />
      <ResizablePanel defaultSize={70}>{detail}</ResizablePanel>
    </ResizablePanelGroup>
  )
}
```

## Adapt to another stack
Plain CSS: a grid with a resizable column through the resize property on a wrapper, or a split library of your stack. Stack the panels on small screens.

## Anti-patterns
A split on mobile widths; handles with no keyboard support; sizes saved in px.

## Check
The handle works by keyboard and the panels stack at 390 wide.
