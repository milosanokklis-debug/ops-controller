---
id: tailwind-grid-columns
title: Tailwind grid-cols: equal columns, subgrid and token columns
source: https://tailwindcss.com/docs/grid-template-columns
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Dashboards and forms laid out in equal columns that change with the breakpoint.

## Example
Own summary of the source page, tokens only.
```tsx
// own summary of the Tailwind grid-template-columns page
export function Stats({ children }: { children: React.ReactNode }) {
  return <div className="grid grid-cols-1 gap-4 md:grid-cols-(--stat-cols)">{children}</div>
}
```

## Adapt to another stack
Plain CSS: grid-template-columns with repeat() and a custom property for the count.

## Anti-patterns
Column counts written inline in many places; a grid with no gap token; subgrid on items that do not span columns.

## Check
The column count is read from one variable and the grid has one column at 390 wide.
