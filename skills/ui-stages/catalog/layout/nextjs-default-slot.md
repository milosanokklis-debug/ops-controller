---
id: nextjs-default-slot
title: Next.js default.js: the fallback for a slot after a full reload
source: https://nextjs.org/docs/app/api-reference/file-conventions/default
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Whenever a parallel route slot exists. After a refresh Next.js cannot recover the slot's state, so it renders default.tsx.

## Example
Own summary of the source page, tokens only.
```tsx
// app/@analytics/default.tsx (own summary)
export default function Default() {
  return null
}
```

## Adapt to another stack
Elsewhere: an index child route for each named outlet.

## Anti-patterns
No default file (build fails for a named slot); returning content that duplicates the active page; forgetting the implicit children slot.

## Check
Reloading each URL of the route group shows no missing-slot error.
