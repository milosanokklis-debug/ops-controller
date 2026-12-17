---
id: tailwind-responsive-breakpoints
title: Tailwind responsive variants: mobile first, max-* and custom breakpoints
source: https://tailwindcss.com/docs/responsive-design
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Projects that use Tailwind and need a sidebar that shows from md and a stack below it.

## Example
Own summary of the source page, tokens only.
```tsx
// own summary of the Tailwind responsive design page
export function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid min-h-screen grid-cols-1 md:grid-cols-(--shell-cols)">
      <aside className="hidden md:block bg-sidebar p-4">{/* nav */}</aside>
      <main className="p-4 md:p-6">{children}</main>
    </div>
  )
}
```

## Adapt to another stack
Plain CSS: the same rules in min-width media queries from one breakpoint token set.

## Anti-patterns
Prefixing for mobile (sm: is not mobile); hard-coded breakpoint values in classes; ranges built from guesswork instead of md:max-lg.

## Check
Every md: class has a mobile base class, and the breakpoint names match the token file.
