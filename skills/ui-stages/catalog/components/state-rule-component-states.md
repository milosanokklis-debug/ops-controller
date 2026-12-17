---
id: state-rule-component-states
title: The component state rule: default to error
source: https://www.w3.org/WAI/WCAG22/Understanding/focus-visible.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Before calling any component done.

## Example
Own rule for this catalog, with WCAG 2.2 SC 2.4.7 (Focus Visible) as the source for the focus state: a keyboard focus indicator must be visible. The first five states are mandatory for check-matrix; loading and error are added when the component can be busy or invalid.
```tsx
const states = {
  default: "bg-primary text-primary-foreground",
  hover: "hover:bg-primary/90",
  "focus-visible": "focus-visible:ring-2 focus-visible:ring-ring",
  active: "active:bg-primary/80",
  disabled: "disabled:pointer-events-none disabled:opacity-50",
  loading: "aria-busy:cursor-progress",
  error: "aria-invalid:border-destructive",
}
```

## Adapt to another stack
In plain CSS the same states are :hover, :focus-visible, :active, :disabled, [aria-busy] and [aria-invalid].

## Anti-patterns
Using :focus instead of :focus-visible for the ring; hover as the only feedback.

## Check
check-matrix lists no missing cell and each cell names at least one token.
