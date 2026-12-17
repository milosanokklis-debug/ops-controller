---
id: nextjs-template
title: Next.js template.js: a layout that remounts on every navigation
source: https://nextjs.org/docs/app/api-reference/file-conventions/template
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A wrapper that must reset on each navigation: an input that should clear, an enter animation, an effect or analytics call per page view, or a Suspense fallback that shows every time.

## Example
Own summary of the source page, tokens only.
```tsx
// app/template.tsx (own summary)
export default function Template({ children }: { children: React.ReactNode }) {
  return <div className="animate-in fade-in duration-200">{children}</div>
}
```

## Adapt to another stack
In a client router the same effect is a keyed wrapper: key the wrapper by the route so React remounts it.

## Anti-patterns
Using a template for the app shell (it remounts and loses sidebar state); putting data fetching in it; adding both a layout and a template when only a layout is needed.

## Check
State inside the wrapper resets when the route changes and the shell around it does not.
