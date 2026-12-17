---
id: apg-disclosure
title: APG disclosure pattern
source: https://www.w3.org/WAI/ARIA/apg/patterns/disclosure/
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Show or hide one section: FAQs, details, sidebars.

## Example
Own summary of the source, tokens only.
```html
<button aria-expanded="false" aria-controls="more">Show more</button>
<div id="more" hidden>Extra content</div>
```

## Adapt to another stack
A native details and summary element does this with no script.

## Anti-patterns
A div as the toggle; aria-expanded that does not change; content hidden but focusable.

## Check
No static rule. Toggle with Enter and Space and read aria-expanded. Owner: components.
