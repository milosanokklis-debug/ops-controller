---
id: type-fluid-clamp
title: Fluid type with clamp(): min, viewport-based middle, max
source: https://utopia.fyi/blog/clamp/
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
A heading must grow with the viewport without media queries.

## Example
Own summary of the Utopia article: slope = (maxSize - minSize) / (maxWidth - minWidth); intercept = -minWidth * slope + minSize;
size = `clamp(minSize, intercept + slope * 100vw, maxSize)`. Example from the article: 1rem at 320px up to 2rem at 1440px is
```css
font-size: clamp(1rem, 0.7143rem + 1.4286vw, 2rem);
```
The article warns that clamp can interfere with browser zoom, so test it.

## Adapt to another stack
Generate the `clamp()` strings in the token build and store them as `--text-3xl`. Use fluid sizes for headings only; keep body text fixed.

## Anti-patterns
A `vw`-only font size (never zooms). Hand-edited middle values.

## Check
At 200% browser zoom the text is larger than at 100%.
