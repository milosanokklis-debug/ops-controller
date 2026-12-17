---
id: mdn-media-query-ranges
title: CSS media queries with range syntax, mobile first
source: https://developer.mozilla.org/en-US/docs/Web/CSS/Guides/Media_queries/Using
license: CC-BY-SA-2.5
copied: false
read_on: 2026-12-17
---

## When to use
Layout changes that depend on the viewport: showing the sidebar, switching the nav. Prefer container queries for components.

## Example
Own summary of the source page, tokens only.
```css
/* own summary of the MDN page; --md is a custom media name generated from the breakpoint token */
.shell {
  display: grid;
  grid-template-columns: 1fr;
}
@media (--md) {
  .shell {
    grid-template-columns: var(--size-sidebar) 1fr;
  }
}
```

## Adapt to another stack
A token build step (PostCSS custom-media, or CSS variables set in the tokens file as in the fixture shell) keeps the breakpoint in one place, since a var() cannot be used inside a media query.

## Anti-patterns
A breakpoint number repeated in many files; desktop-first max-width cascades; breakpoints chosen by device names.

## Check
Every breakpoint comes from one token; the shell works at 390 with no media query at all.
