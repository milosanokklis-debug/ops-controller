---
id: tailwind-content-max-width
title: Tailwind max-w and container: cap the line length of the content area
source: https://tailwindcss.com/docs/max-width
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
The main area of a page: readable text width, centered, with padding.

## Example
Own summary of the source page, tokens only.
```tsx
// own summary of the Tailwind max-width page
export function Content({ children }: { children: React.ReactNode }) {
  return <div className="mx-auto w-full max-w-(--size-content-max) px-4">{children}</div>
}
```

## Adapt to another stack
Plain CSS: max-width with a size token plus margin-inline: auto and padding-inline.

## Anti-patterns
A fixed pixel max-width; container with no padding; one wide cap for text and dashboards alike.

## Check
At 1440 the content has a cap and margins, at 390 it has side padding only.
