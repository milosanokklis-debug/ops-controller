---
id: radix-composition-aschild
title: Radix composition: asChild merges behaviour into your element
source: https://www.radix-ui.com/primitives/docs/guides/composition
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
When a primitive's behaviour must sit on your own element, such as a link inside a menu item.

## Example
Own summary of the Radix Primitives composition guide (MIT): the asChild prop swaps the rendered element and passes behaviour props to it. The child must forward its ref and spread props.
```The merged element has one set of handlers and the primitive's aria attributes.
<DialogTrigger asChild>
  <Button variant="outline">Open</Button>
</DialogTrigger>
```

## Adapt to another stack
tsx

## Anti-patterns
Other libraries use a render prop for the same idea; keep one composition style per project.

## Check
A child that drops the ref or props; wrapping a button in a button.
