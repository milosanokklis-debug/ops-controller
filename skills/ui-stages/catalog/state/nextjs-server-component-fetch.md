---
id: nextjs-server-component-fetch
title: Next.js: fetch data in an async Server Component
source: https://nextjs.org/docs/app/getting-started/fetching-data
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A screen whose data is known at request time: lists, detail pages, dashboards. The default source for read data.

## Example
Own summary of the source page, tokens only.
```tsx
// app/projects/page.tsx (own summary)
export default async function Page() {
  const res = await fetch(PROJECTS_URL)
  if (!res.ok) throw new Error("projects: " + res.status)
  const projects = await res.json()
  if (projects.length === 0) return <EmptyProjects />
  return (
    <ul className="grid gap-(--space-3)">
      {projects.map((p) => <li key={p.id}>{p.title}</li>)}
    </ul>
  )
}
```

## Adapt to another stack
Any server-rendering framework: load in the route handler or loader and pass plain data to the view. Without a server, use a client query (see tanstack-query-basic-states).

## Anti-patterns
Fetching in a Client Component effect when the server could do it; swallowing a non-ok response; no empty branch.

## Check
The route has loading.tsx or a Suspense fallback, an error.tsx, and an explicit empty branch; non-ok responses throw.
