---
id: axe-link-name
title: axe rule link-name
source: https://dequeuniversity.com/rules/axe/4.10/link-name
license: MPL-2.0
copied: false
read_on: 2026-12-17
---

## When to use
Links that hold only an image or icon.

## Example
Own summary of the source, tokens only.
```html
<a href="/home"><img src="logo.svg" alt="Home"></a>
```

## Adapt to another stack
Give each link text, or an image with alt inside it.

## Anti-patterns
Click here; an empty anchor; an image link with empty alt.

## Check
Rule: link-name. Owner: qa.
