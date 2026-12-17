---
id: cwv-cls
title: Core Web Vitals: Cumulative Layout Shift
source: https://web.dev/articles/cls
license: CC-BY-4.0
copied: false
read_on: 2026-12-17
---

## When to use
Pages whose content loads late: images, ads, fonts, banners.

## Example
Own summary of the source, tokens only.
```css
.media { aspect-ratio: 3 / 2; width: 100%; }
.slot { min-block-size: var(--slot-min); }
```

## Adapt to another stack
Good is 0.1 or less; reserve space for every late element.

## Anti-patterns
Banners injected above content; images without size; swapping a font with different metrics.

## Check
No static rule. Shoot at 1440 and 390 and compare layout between load and idle. Owner: layout.
