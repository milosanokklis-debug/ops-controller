---
id: react-hook-form-zod-resolver
title: react-hook-form with a zod schema through zodResolver
source: https://react-hook-form.com/get-started
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Forms whose rules are shared with the server action or API.

## Example
Own summary of the source page, tokens only.
```tsx
const schema = z.object({
  email: z.email({ error: "Enter a valid email" }),
  name: z.string().min(2, { error: "Use at least two characters" }),
})
type Values = z.infer<typeof schema>

const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: { email: "", name: "" } })
```

## Adapt to another stack
Same schema runs again on the server (see zod-safeparse-result). Other resolvers exist for Yup, Valibot and others.

## Anti-patterns
Two copies of the rules (client and server drift); trusting client validation on the server.

## Check
The server action parses the same schema and returns field errors in the same shape.
