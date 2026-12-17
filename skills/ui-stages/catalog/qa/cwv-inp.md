---
id: cwv-inp
title: Core Web Vitals: Interaction to Next Paint
source: https://web.dev/articles/inp
license: CC-BY-4.0
copied: false
read_on: 2026-12-17
---

## When to use
Buttons, menus, inputs and any click that runs script.

## Example
Own summary of the source, tokens only.
```tsx
const onInput = (v: string) => startTransition(() => setQuery(v));
```

## Adapt to another stack
Good is 200 ms or less; split long tasks, defer non-urgent updates, keep handlers cheap.

## Anti-patterns
Filtering a large list on each keystroke; layout reads in handlers.

## Check
No static rule. Record an interaction in DevTools performance. Owner: state.
