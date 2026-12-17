---
id: nextjs-layouts-and-pages
title: Next.js App Router: pages in folders, layouts that nest
source: https://nextjs.org/docs/app/getting-started/layouts-and-pages
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Starting any App Router app. Folders define URL segments, a page file makes the segment reachable, and a layout file holds UI shared by the pages below it. Layouts keep state and do not rerender on navigation.

## Example
Own summary of the source page, tokens only.
```tsx
// app/blog/layout.tsx (own summary of the Next.js docs)
export default function BlogLayout({ children }: { children: React.ReactNode }) {
  return <section className="mx-auto max-w-3xl p-4">{children}</section>
}
// app/blog/page.tsx  -> /blog
// app/blog/[slug]/page.tsx -> /blog/:slug, wrapped by app/layout.tsx then app/blog/layout.tsx
```

## Adapt to another stack
In another framework keep the idea: a route tree where each level may add a wrapper. Remix and React Router use nested routes with an Outlet; SvelteKit uses +layout.svelte with a slot.

## Anti-patterns
Copying the shell into every page; putting per-request data in a layout and expecting it to refresh on navigation; a dynamic segment folder with no page file.

## Check
Each shared piece of chrome is defined once in a layout, and a page file exists for every row of design/routes.md.
