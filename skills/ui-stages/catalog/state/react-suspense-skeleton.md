---
id: react-suspense-skeleton
title: React Suspense: lightweight fallback that matches the content
source: https://react.dev/reference/react/Suspense
license: CC-BY-4.0
copied: false
read_on: 2026-12-17
---

## When to use
Any client or server tree that suspends. The fallback should be a skeleton the size of the final content.

## Example
Own summary of the source page, tokens only.
```tsx
<ErrorBoundary fallback={<p role="alert">Could not load albums.</p>}>
  <Suspense fallback={<AlbumsSkeleton />}>
    <Albums artistId={artistId} />
  </Suspense>
</ErrorBoundary>
```

## Adapt to another stack
Vue has Suspense (experimental), Svelte has await blocks, Solid has Suspense: same shape, fallback beside the content.

## Anti-patterns
Fetching in an effect and expecting Suspense to react; a fallback that suspends again; no error boundary around it.

## Check
Suspense sits inside an error boundary; the fallback has the same layout size as the content.
