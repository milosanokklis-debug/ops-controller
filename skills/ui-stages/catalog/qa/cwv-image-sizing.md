---
id: cwv-image-sizing
title: Image sizing to prevent layout shift
source: https://web.dev/articles/optimize-cls
license: CC-BY-4.0
copied: false
read_on: 2026-12-17
---

## When to use
Every img and video element.

## Example
Own summary of the source, tokens only.
```html
<img src="team.avif" alt="The team" width="800" height="450" loading="lazy">
```

## Adapt to another stack
Set width and height (or aspect-ratio) so the browser reserves the box; lazy-load below the fold only.

## Anti-patterns
An img with no size; lazy-loading the LCP image.

## Check
No static rule. Look for img with no width and height. Owner: components.
