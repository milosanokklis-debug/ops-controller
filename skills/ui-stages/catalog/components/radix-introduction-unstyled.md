---
id: radix-introduction-unstyled
title: Radix introduction: unstyled, composable parts
source: https://www.radix-ui.com/primitives/docs/overview/introduction
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Choosing the base of a new component: take the parts, add token classes.

## Example
Own summary of the Radix Primitives introduction (MIT): low-level, accessible, unstyled components that you compose and style yourself.
```tsx
const Root = "relative"
const Content = "rounded-md border border-border bg-popover text-popover-foreground shadow-md"
```

## Adapt to another stack
The parts model (Root, Trigger, Content) is portable to any headless library.

## Anti-patterns
Copying a library's default look instead of the project tokens.

## Check
No colour, size or radius appears in the part's classes except tokens.
