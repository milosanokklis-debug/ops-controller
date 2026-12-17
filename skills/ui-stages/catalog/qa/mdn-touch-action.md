---
id: mdn-touch-action
title: MDN touch-action
source: https://developer.mozilla.org/en-US/docs/Web/CSS/touch-action
license: CC-BY-SA-2.5
copied: false
read_on: 2026-12-17
---

## When to use
Buttons and controls on touch screens, to remove the double-tap zoom delay.

## Example
Own summary of the source, tokens only.
```css
button, a, input { touch-action: manipulation; }
```

## Adapt to another stack
Pinch zoom stays available; this only removes the double-tap delay.

## Anti-patterns
touch-action none on the body; blocking pinch zoom.

## Check
No static rule. Check on a touch viewport. Owner: components.
