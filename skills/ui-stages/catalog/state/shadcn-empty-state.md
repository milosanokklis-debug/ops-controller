---
id: shadcn-empty-state
title: shadcn/ui Empty: a title, a reason and one action
source: https://ui.shadcn.com/docs/components/empty
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A list, table or search with zero results, or a first-run screen.

## Example
Own summary of the source page, tokens only.
```tsx
<Empty>
  <EmptyHeader>
    <EmptyTitle>No projects yet</EmptyTitle>
    <EmptyDescription>Create your first project to begin.</EmptyDescription>
  </EmptyHeader>
  <EmptyContent>
    <Button>Create project</Button>
  </EmptyContent>
</Empty>
```

## Adapt to another stack
Without shadcn: a centered block with a heading, one sentence and a primary button, built from your tokens.

## Anti-patterns
An empty table with only headers; the same message for first-run and filtered-to-nothing; no action.

## Check
First-run and no-results empty states have different texts, each with one action.
