---
id: motion-duration-tokens
title: Motion duration tokens: fast, base, slow in ms
source: https://www.designtokens.org/tr/drafts/format/
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Setting how long transitions take, as tokens rather than literals.

## Example
Own summary: the DTCG `duration` type holds `{ "value": 200, "unit": "ms" }` (unit `ms` or `s`). A small named set is enough:
fast 150ms (hover, focus), base 250ms (menus, toggles), slow 400ms (dialogs, layout moves); a subtle brief uses 100/150/200.
```css
@theme { --duration-fast: 150ms; --duration-base: 250ms; --duration-slow: 400ms; }
```
Use with `duration-(--duration-base)` or `transition-duration: var(--duration-base)`.

## Adapt to another stack
`--duration-*` is not a built-in Tailwind namespace, so it is a plain variable; reference it as `duration-(--duration-base)`. With the `motion` package pass seconds (`0.25`).

## Anti-patterns
Inline `300ms` literals. Long durations for small feedback.

## Check
No `transition` in the diff has a literal duration.
