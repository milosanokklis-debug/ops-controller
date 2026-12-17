---
id: vercel-touch-interaction
title: Vercel web interface guidelines: touch and interaction
source: https://github.com/vercel-labs/web-interface-guidelines/blob/main/command.md
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Mobile screens, modals, drawers and drag.

## Example
Own summary of the source, tokens only.
```css
.sheet { overscroll-behavior: contain; }
button { touch-action: manipulation; }
```

## Adapt to another stack
touch-action manipulation, overscroll contain in modals, tap or keyboard alternatives for gestures.

## Anti-patterns
Gesture-only controls; scroll chaining out of a drawer.

## Check
Rule: target-size. Owner: components.
