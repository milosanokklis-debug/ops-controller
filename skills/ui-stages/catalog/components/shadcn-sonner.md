---
id: shadcn-sonner
title: shadcn/ui Toast (Sonner): short messages that leave on their own
source: https://ui.shadcn.com/docs/components/sonner
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Confirm a finished action. Errors that need a fix belong inline, not in a toast.

## Example
Own summary of the shadcn/ui Toast docs (MIT): the toast component is Sonner, a succinct message shown temporarily.
```tsx
const toasterStyle = {
  "--normal-bg": "var(--popover)",
  "--normal-text": "var(--popover-foreground)",
  "--normal-border": "var(--border)",
}
```

## Adapt to another stack
Any toast library: feed it the popover, text and border tokens.

## Anti-patterns
A toast as the only place an error appears; a toast that hides under 5 seconds with an action in it.

## Check
The message sits in a live region and an action inside it stays reachable by keyboard.
