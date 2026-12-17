---
id: shadcn-alert-dialog
title: shadcn/ui Alert Dialog: confirm a destructive action
source: https://ui.shadcn.com/docs/components/alert-dialog
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Delete, discard, irreversible actions.

## Example
Own summary of the shadcn/ui Alert Dialog docs (MIT): a modal that expects a response and does not close on outside click.
```tsx
const action = "bg-destructive text-destructive-foreground hover:bg-destructive/90"
const cancel = "border border-border bg-background hover:bg-accent"
const footer = "flex flex-col-reverse gap-2 sm:flex-row sm:justify-end"
```

## Adapt to another stack
The ARIA alertdialog role with a native dialog element works without the library.

## Anti-patterns
Using alert-dialog for plain info; making the destructive button the default focus.

## Check
Escape and Cancel close it without effect; the action button runs once.
