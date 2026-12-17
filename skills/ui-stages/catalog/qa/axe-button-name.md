---
id: axe-button-name
title: axe rule button-name
source: https://dequeuniversity.com/rules/axe/4.10/button-name
license: MPL-2.0
copied: false
read_on: 2026-12-17
---

## When to use
Buttons with an icon or no text.

## Example
Own summary of the source, tokens only.
```html
<button type="button" aria-label="Open menu"><svg aria-hidden="true"></svg></button>
```

## Adapt to another stack
Give each button visible text or aria-label.

## Anti-patterns
An empty button; a title used as the only name for touch users.

## Check
Rule: button-name. Owner: qa.
