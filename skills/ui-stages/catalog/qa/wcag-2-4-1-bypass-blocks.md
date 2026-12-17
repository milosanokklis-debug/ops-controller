---
id: wcag-2-4-1-bypass-blocks
title: WCAG 2.2 2.4.1 Bypass Blocks
source: https://www.w3.org/WAI/WCAG22/Understanding/bypass-blocks.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Pages with a header or navigation before the content.

## Example
Own summary of the source, tokens only.
```html
<a class="skip" href="#main-content">Skip to content</a>
<main id="main-content" tabindex="-1">
```

## Adapt to another stack
A first-focusable skip link that is visible on focus, plus landmarks.

## Anti-patterns
A skip link hidden with display none; no main landmark.

## Check
No static rule. Press Tab once on each route and check the skip link shows. Owner: layout.
