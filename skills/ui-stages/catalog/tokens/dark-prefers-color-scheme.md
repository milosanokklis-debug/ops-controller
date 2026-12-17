---
id: dark-prefers-color-scheme
title: Dark mode with prefers-color-scheme and color-scheme
source: https://developer.mozilla.org/en-US/docs/Web/CSS/@media/prefers-color-scheme
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
The app should follow the OS with no JavaScript, or be the base of a manual toggle.

## Example
Own summary of MDN: `prefers-color-scheme` is `light` (or no preference) or `dark`, read from the OS or browser. Pattern: light values by
default, dark inside the media query. The `color-scheme` property lets the browser draw built-in controls and scrollbars to match;
`<meta name="color-scheme">` declares it before CSS loads to avoid a flash.
```css
:root { color-scheme: light dark; --background: oklch(0.98 0.01 250); }
@media (prefers-color-scheme: dark) { :root { --background: oklch(0.15 0.01 250); } }
```

## Adapt to another stack
Use this when there is no manual toggle; with a toggle, key the dark block on `.dark` and use this media query only for the initial value.

## Anti-patterns
Hard-coded `color: black` on inputs (unreadable in dark). A toggle that fights the media query.

## Check
Emulate dark in devtools: tokens flip, scrollbars and inputs are dark.
