---
id: shadcn-input
title: shadcn/ui Input: one text control with error and disabled states
source: https://ui.shadcn.com/docs/components/input
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Any single-line text entry inside a form field.

## Example
Own summary of the shadcn/ui Input docs (MIT): a styled native input. State comes from native attributes (disabled, aria-invalid), not extra props.
```tsx
const input = "h-9 w-full rounded-md border border-input bg-transparent px-3 text-sm text-foreground placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring aria-invalid:border-destructive disabled:cursor-not-allowed disabled:opacity-50"
```

## Adapt to another stack
Plain CSS: style input:focus-visible, input[aria-invalid=true] and input:disabled with var(--ring), var(--destructive) and var(--input).

## Anti-patterns
Setting a red border through a class prop instead of aria-invalid; a placeholder used as the label.

## Check
The field has a visible label, and the matrix covers default, hover, focus-visible, disabled and error.
