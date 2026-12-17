---
id: nextjs-route-groups
title: Next.js route groups: (folder) organises routes without changing the URL
source: https://nextjs.org/docs/app/api-reference/file-conventions/route-groups
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
One site with different shells: public pages with a top bar, signed-in pages with a sidebar. Also for grouping routes by team or feature.

## Example
Own summary of the source page, tokens only.
```tsx
// app/(marketing)/layout.tsx -> top bar shell for /, /pricing
// app/(app)/layout.tsx       -> sidebar shell for /settings, /projects
export default function AppLayout({ children }: { children: React.ReactNode }) {
  return <div className="grid min-h-screen grid-cols-(--shell-cols)">{children}</div>
}
```

## Adapt to another stack
Other routers: pathless layout routes (React Router, TanStack Router `_layout`), SvelteKit `(group)` folders, Nuxt layouts.

## Anti-patterns
Two groups resolving to the same URL (build error); a home route outside every group when there is no top-level layout; many root layouts when a nested layout would do.

## Check
Each group name appears in design/routes.md as written, in parentheses, and no two groups share a URL.
