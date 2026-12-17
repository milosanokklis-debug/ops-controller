---
id: wcag-3-1-1-language-of-page
title: WCAG 2.2 3.1.1 Language of Page
source: https://www.w3.org/WAI/WCAG22/Understanding/language-of-page.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Every document.

## Example
Own summary of the source, tokens only.
```html
<html lang="en">
```

## Adapt to another stack
Set lang on the root element; mark other-language passages with lang on the element.

## Anti-patterns
No lang; lang=""; lang set after hydration only.

## Check
Rule: html-lang (an html element with no lang). Owner: layout.
