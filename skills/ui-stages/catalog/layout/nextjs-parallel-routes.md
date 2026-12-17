---
id: nextjs-parallel-routes
title: Next.js parallel routes: @slots rendered side by side in one layout
source: https://nextjs.org/docs/app/api-reference/file-conventions/parallel-routes
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Dashboards with independent panels, tab groups inside a slot, role-based views, and modal routes with intercepting routes.

## Example
Own summary of the source page, tokens only.
```tsx
// app/dashboard/layout.tsx (own summary): slots @team and @analytics
export default function Layout({ children, team, analytics }: {
  children: React.ReactNode
  team: React.ReactNode
  analytics: React.ReactNode
}) {
  return (
    <div className="grid gap-4 grid-cols-(--panel-cols)">
      <section>{children}</section>
      <section>{team}</section>
      <section>{analytics}</section>
    </div>
  )
}
```

## Adapt to another stack
Other stacks: named outlets (Angular), or several nested routes rendered in one parent. The pieces to keep are independent loading and error states per panel.

## Anti-patterns
Slots are not URL segments; a slot with no default file fails the build; hiding a slot in the layout does not stop its fetch, so authorise inside the slot.

## Check
Every slot has a default file, and each panel can fail or load on its own.
