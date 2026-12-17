---
id: wcag-3-3-2-labels-or-instructions
title: WCAG 2.2 3.3.2 Labels or Instructions
source: https://www.w3.org/WAI/WCAG22/Understanding/labels-or-instructions.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Every form control.

## Example
Own summary of the source, tokens only.
```html
<label for="q">Search projects</label>
<input id="q" name="q" type="search" autocomplete="off">
```

## Adapt to another stack
A visible label tied to the control by for or by wrapping it; a placeholder is only a hint.

## Anti-patterns
Placeholder as the only label; a label with no for target; a floating label that disappears.

## Check
Rule: input-label (a control with no label, aria-label, aria-labelledby or title). Owner: qa.
