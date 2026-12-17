---
id: mdn-focus-visible-pseudo
title: MDN :focus-visible
source: https://developer.mozilla.org/en-US/docs/Web/CSS/:focus-visible
license: CC-BY-SA-2.5
copied: false
read_on: 2026-12-17
---

## When to use
Focus styling for links, buttons and custom widgets.

## Example
Own summary of the source, tokens only.
```css
button:focus:not(:focus-visible) { outline: none; }
button:focus-visible { outline: var(--focus-width) solid var(--color-accent); }
```

## Adapt to another stack
The browser shows the ring for keyboard focus and not for mouse clicks; support is universal.

## Anti-patterns
Removing outline with no :focus-visible replacement.

## Check
Rule: focus-outline-removed. Owner: qa.
