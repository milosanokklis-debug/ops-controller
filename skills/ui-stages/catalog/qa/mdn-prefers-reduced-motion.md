---
id: mdn-prefers-reduced-motion
title: MDN prefers-reduced-motion
source: https://developer.mozilla.org/en-US/docs/Web/CSS/@media/prefers-reduced-motion
license: CC-BY-SA-2.5
copied: false
read_on: 2026-12-17
---

## When to use
Any CSS animation, transition, parallax or autoplay.

## Example
Own summary of the source, tokens only.
```css
@media (prefers-reduced-motion: reduce) {
  * { animation-duration: 0.01ms; transition-duration: 0.01ms; scroll-behavior: auto; }
}
```

## Adapt to another stack
The media query reads the OS setting; also check it in script with matchMedia.

## Anti-patterns
Removing every transition so state changes vanish; parallax kept for reduced users.

## Check
Rule: reduced-motion (animation or transition with no prefers-reduced-motion block). Owner: tokens for motion tokens, else qa.
