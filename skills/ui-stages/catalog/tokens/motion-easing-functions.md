---
id: motion-easing-functions
title: Motion easing tokens: cubic-bezier, ease keywords, linear()
source: https://developer.mozilla.org/en-US/docs/Web/CSS/easing-function
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Defining the curves that tokens such as `--ease-out` hold.

## Example
Own summary of MDN: `cubic-bezier(x1, y1, x2, y2)` has control points; x must be in 0..1, y may go outside (overshoot). Keywords:
`ease` = (0.25, 0.1, 0.25, 1), `ease-in` = (0.42, 0, 1, 1), `ease-out` = (0, 0, 0.58, 1), `ease-in-out` = (0.42, 0, 0.58, 1). `linear()` joins
points with straight lines; `steps()` jumps. In Tailwind v4 a variable in the `--ease-*` namespace becomes a utility:
```css
@theme { --ease-out: cubic-bezier(0.16, 1, 0.3, 1); }
```

## Adapt to another stack
Two curves are usually enough: `out` for entering, `in-out` for moving. Tailwind: `ease-out` then uses the token.

## Anti-patterns
The default `ease` everywhere. x values outside 0..1 (invalid).

## Check
`check` finds `$type: cubicBezier` tokens with four numbers and x in 0..1.
