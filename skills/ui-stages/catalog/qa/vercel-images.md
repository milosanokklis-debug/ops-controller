---
id: vercel-images
title: Vercel web interface guidelines: images
source: https://github.com/vercel-labs/web-interface-guidelines/blob/main/command.md
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Every img.

## Example
Own summary of the source, tokens only.
```html
<img src="photo.avif" alt="Studio desk" width="800" height="600" loading="lazy">
```

## Adapt to another stack
Explicit width and height, lazy below the fold, priority for the hero.

## Anti-patterns
No size; lazy hero; missing alt.

## Check
Rule: img-alt. Owner: components.
