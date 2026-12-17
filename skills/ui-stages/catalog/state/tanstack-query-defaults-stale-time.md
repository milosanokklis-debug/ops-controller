---
id: tanstack-query-defaults-stale-time
title: TanStack Query defaults: staleTime and background refetch
source: https://tanstack.com/query/latest/docs/framework/react/guides/important-defaults
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Choosing how fresh a read must be, and whether cached data may show while it refetches.

## Example
Own summary of the source page, tokens only.
```tsx
const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: STALE_TIME } },
})

// isFetching without isPending: show a subtle refreshing hint, not the skeleton
{isFetching && !isPending && <span role="status">Refreshing</span>}
```

## Adapt to another stack
Elsewhere: stale-while-revalidate means show cached data, refetch quietly, update in place.

## Anti-patterns
Showing the full skeleton on every background refetch; staleTime of zero everywhere when data is slow-changing.

## Check
Background refetch never replaces content with a skeleton; staleTime is a named constant.
