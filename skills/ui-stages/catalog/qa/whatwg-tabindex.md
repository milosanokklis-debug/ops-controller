---
id: whatwg-tabindex
title: HTML tabindex attribute
source: https://html.spec.whatwg.org/multipage/interaction.html
license: CC-BY-4.0
copied: false
read_on: 2026-12-17
---

## When to use
Making a non-interactive element focusable, or removing one from the tab order.

## Example
Own summary of the source, tokens only.
```html
<main id="main-content" tabindex="-1">
```

## Adapt to another stack
tabindex -1 is focusable by script only; 0 joins the tab order; positive values reorder it and are avoided.

## Anti-patterns
tabindex on every div; tabindex="1" for order.

## Check
Rule: tabindex-positive. Owner: components.
