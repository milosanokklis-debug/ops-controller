---
id: zod-safeparse-result
title: zod safeParse: validate at the edge without throwing
source: https://zod.dev/basics
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Server actions, route handlers and URL params: anything untrusted entering the app.

## Example
Own summary of the source page, tokens only.
```tsx
const Filters = z.object({
  page: z.coerce.number().int().min(1).default(1),
  sort: z.enum(["asc", "desc"]).default("asc"),
})

const parsed = Filters.safeParse(Object.fromEntries(searchParams))
if (!parsed.success) return { errors: z.flattenError(parsed.error).fieldErrors }
const { page, sort } = parsed.data
```

## Adapt to another stack
Other validators (Valibot, ArkType, Yup) have the same result-object pattern; keep parse at the boundary.

## Anti-patterns
parse() without a catch in a server action; passing unvalidated search params to a query; two schemas for one input.

## Check
Bad input returns field errors with a 4xx or an error state, never a thrown 500.
