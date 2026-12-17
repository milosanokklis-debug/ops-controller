---
id: shadcn-blocks-page-template
title: shadcn/ui blocks: dashboard, sidebar and login blocks as page templates
source: https://ui.shadcn.com/blocks
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Starting a page from a proven template: dashboard with sidebar, chart and table; sidebar variants; login layouts.

## Example
Own summary of the source page, tokens only.
```tsx
// own summary: install with `npx shadcn add dashboard-01`, then keep only the layout skeleton
export default function Page() {
  return (
    <div className="flex flex-1 flex-col gap-4 p-4">
      <section className="grid gap-4 grid-cols-(--card-cols)">{/* stat cards */}</section>
      <section className="rounded-md bg-card p-4">{/* chart */}</section>
      <section className="rounded-md bg-card p-4">{/* data table */}</section>
    </div>
  )
}
```

## Adapt to another stack
Other component kits ship the same templates as example pages. Take the arrangement, not the markup.

## Anti-patterns
Keeping the sample data and colors; mixing two blocks that each bring a shell; leaving unused block files in the repo.

## Check
The page uses the project's components and tokens only, and each block region has a row in design/routes.md.
