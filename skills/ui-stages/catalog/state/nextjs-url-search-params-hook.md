---
id: nextjs-url-search-params-hook
title: Next.js useSearchParams: read and update URL state on the client
source: https://nextjs.org/docs/app/api-reference/functions/use-search-params
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Filters, sort, tabs and search boxes that must survive reload and be shareable.

## Example
Own summary of the source page, tokens only.
```tsx
const router = useRouter()
const pathname = usePathname()
const searchParams = useSearchParams()

function setParam(name: string, value: string) {
  const params = new URLSearchParams(searchParams.toString())
  params.set(name, value)
  router.push(pathname + "?" + params.toString())
}

<Suspense fallback={<FiltersSkeleton />}><Filters /></Suspense>
```

## Adapt to another stack
React Router useSearchParams and nuqs have the same shape: URL is the state, a setter writes it.

## Anti-patterns
Copying the URL into useState (two sources of truth); no Suspense boundary (build error); resetting page when the filter changes.

## Check
Reload and back button restore the same filters; changing a filter resets page to the first.
