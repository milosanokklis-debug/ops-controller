---
id: motion-reduced-motion
title: Reduced motion: prefers-reduced-motion and zero durations
source: https://developer.mozilla.org/en-US/docs/Web/CSS/@media/prefers-reduced-motion
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Any token set that has motion.

## Example
Own summary of MDN: values are `no-preference` and `reduce`. Large scaling or panning can cause dizziness or nausea for people with
vestibular disorders, so honour the OS setting; prefer gentler effects (a fade) over no feedback. MDN's example disables all
animation and transition; with tokens it is smaller:
```css
@media (prefers-reduced-motion: reduce) {
  :root { --duration-fast: 0ms; --duration-base: 0ms; --duration-slow: 0ms; }
}
```

## Adapt to another stack
Emitted by `ui_tokens.py` into `tokens.css` always. In React/`motion` use `useReducedMotion()` for transforms the CSS does not cover.

## Anti-patterns
`animation: none !important` on `*` (breaks spinners). Ignoring the setting for "small" animations.

## Check
Emulate `prefers-reduced-motion: reduce` in devtools: transitions finish at once.
