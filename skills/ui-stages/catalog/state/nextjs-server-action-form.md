---
id: nextjs-server-action-form
title: Next.js Server Action on a form: mutate, revalidate, redirect
source: https://nextjs.org/docs/app/getting-started/mutating-data
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Create, update and delete from a form, with progressive enhancement and no client state for the happy path.

## Example
Own summary of the source page, tokens only.
```tsx
// app/actions.ts (own summary)
"use server"
import { revalidatePath } from "next/cache"
import { redirect } from "next/navigation"

export async function createPost(formData: FormData) {
  const session = await auth()
  if (!session?.user) throw new Error("Unauthorized")
  await savePost(String(formData.get("title")))
  revalidatePath("/posts")
  redirect("/posts")
}

// <form action={createPost}><input name="title" /><button>Create</button></form>
```

## Adapt to another stack
Elsewhere: a POST route or form handler that returns the new page state; keep the form working without client JavaScript if the framework allows.

## Anti-patterns
Trusting the caller (actions are public POST endpoints); code after redirect (it throws); revalidating nothing so the list stays stale.

## Check
Each action checks auth, validates input and ends in revalidate or redirect; the form shows a pending and an error state.
