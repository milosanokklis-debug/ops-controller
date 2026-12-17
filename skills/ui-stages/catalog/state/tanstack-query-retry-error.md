---
id: tanstack-query-retry-error
title: TanStack Query retries: transient errors before the error state
source: https://tanstack.com/query/latest/docs/framework/react/guides/query-retries
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Flaky networks. Decide how long the loading state may last before the error view appears.

## Example
Own summary of the source page, tokens only.
```tsx
useQuery({
  queryKey: ["todos", id],
  queryFn: fetchTodo,
  retry: (failureCount, error) => error.status !== 404 && failureCount < MAX_RETRIES,
  retryDelay: (attempt) => RETRY_BASE * 2 ** attempt,
})
```

## Adapt to another stack
Other clients: retry only idempotent reads, back off, and give up with a visible error and a manual Retry button.

## Anti-patterns
Retrying a 404 or 401; retrying a mutation blindly; infinite retries with no message.

## Check
A permanent error shows the error view quickly; a transient one recovers without user action.
