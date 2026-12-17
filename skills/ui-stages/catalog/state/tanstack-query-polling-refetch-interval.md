---
id: tanstack-query-polling-refetch-interval
title: TanStack Query polling with refetchInterval
source: https://tanstack.com/query/latest/docs/framework/react/reference/useQuery
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Job status, build progress, anything that changes server-side and has no push channel.

## Example
Own summary of the source page, tokens only.
```tsx
const { data } = useQuery({
  queryKey: ["job", jobId],
  queryFn: () => fetchJob(jobId),
  refetchInterval: (query) => (query.state.data?.state === "done" ? false : POLL_INTERVAL),
})
```

## Adapt to another stack
Other clients: setInterval cleared on unmount and on visibilitychange hidden. State reads per day in the plan (rows read x runs per day).

## Anti-patterns
Polling forever after the job is done; polling in a hidden tab; an interval shorter than the request takes.

## Check
Polling stops when the state is terminal and while the tab is hidden; the interval is a named constant.
