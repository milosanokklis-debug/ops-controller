---
id: apple-hig-touch-target
title: Apple HIG accessibility: touch size
source: https://developer.apple.com/design/human-interface-guidelines/accessibility
license: proprietary
copied: false
read_on: 2026-12-17
---

## When to use
Mobile layouts at 390 wide with finger targets.

## Example
Own summary of the source, tokens only.
```css
button.action { min-block-size: var(--target-touch); min-inline-size: var(--target-touch); }
```

## Adapt to another stack
Apple suggests 44 by 44 pt; the WCAG minimum is 24 px; pick 44 px for primary touch actions. Described, not copied.

## Anti-patterns
Meeting only the minimum for dense primary actions; tiny close icons.

## Check
Rule: target-size for the 24 px floor; 44 px is judged from the 390 shots. Owner: tokens.
