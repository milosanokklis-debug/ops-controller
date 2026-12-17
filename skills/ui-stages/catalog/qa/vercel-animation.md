---
id: vercel-animation
title: Vercel web interface guidelines: animation
source: https://github.com/vercel-labs/web-interface-guidelines/blob/main/command.md
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Transitions and animations.

## Example
Own summary of the source, tokens only.
```css
.panel { transition: opacity var(--motion-fast), transform var(--motion-fast); }
```

## Adapt to another stack
Animate transform and opacity only, never transition all, honour reduced motion.

## Anti-patterns
transition: all; animating width or top; infinite loops without a pause.

## Check
Rule: reduced-motion. Owner: tokens for the durations.
