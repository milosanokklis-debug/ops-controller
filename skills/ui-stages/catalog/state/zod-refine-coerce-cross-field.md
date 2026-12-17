---
id: zod-refine-coerce-cross-field
title: zod refine and coerce: cross-field rules and string inputs
source: https://zod.dev/api
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Password confirmation, date ranges, numeric inputs from FormData.

## Example
Own summary of the source page, tokens only.
```tsx
const Signup = z
  .object({
    password: z.string().min(8, { error: "Use at least 8 characters" }),
    confirm: z.string(),
    seats: z.coerce.number().int().min(1),
  })
  .refine((d) => d.password === d.confirm, { error: "Passwords do not match", path: ["confirm"] })
```

## Adapt to another stack
Other schema libraries have superRefine or check hooks; always set the path so the message lands on a field.

## Anti-patterns
Refine with no path (error ends up on the form); coerce on user text that should reject empty strings.

## Check
The mismatch message shows on the confirm field, not at the top of the form.
