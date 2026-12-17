---
id: axe-heading-order
title: axe rule heading-order
source: https://dequeuniversity.com/rules/axe/4.10/heading-order
license: MPL-2.0
copied: false
read_on: 2026-12-17
---

## When to use
Pages with several headings.

## Example
Own summary of the source, tokens only.
```html
<h1>Dashboard</h1>
<h2>Search</h2>
<h3>Filters</h3>
```

## Adapt to another stack
Headings go down one level at a time; style size with a class, not the tag.

## Anti-patterns
An h3 under an h1 for its smaller size.

## Check
Rule: heading-order. Owner: layout when it is a page template, else qa.
