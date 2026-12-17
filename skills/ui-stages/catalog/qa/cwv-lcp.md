---
id: cwv-lcp
title: Core Web Vitals: Largest Contentful Paint
source: https://web.dev/articles/lcp
license: CC-BY-4.0
copied: false
read_on: 2026-12-17
---

## When to use
The hero image or headline that loads first.

## Example
Own summary of the source, tokens only.
```html
<img src="hero.avif" alt="" width="1200" height="600" fetchpriority="high">
```

## Adapt to another stack
Good is 2.5 s or less at the 75th percentile; preload and prioritize the LCP resource, never lazy-load it.

## Anti-patterns
loading=lazy on the hero; a hero set by script after load; huge unoptimized images.

## Check
No static rule. Measure with Lighthouse or the browser. Owner: layout.
