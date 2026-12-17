---
id: wai-skip-link
title: Skip link: first focusable item jumps to the main content
source: https://www.w3.org/WAI/WCAG22/Techniques/general/G1
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Any layout with a repeated header or sidebar before the content.

## Example
Own summary of the source page, tokens only.
```css
/* own summary of WCAG technique G1; the markup is <a class="skip" href="#main"> before the shell */
.skip {
  position: absolute;
  inset-inline-start: var(--space-4);
  inset-block-start: calc(-1 * var(--size-bar));
  padding: var(--space-2) var(--space-3);
  background: var(--color-primary);
  color: var(--color-on-primary);
}
.skip:focus {
  inset-block-start: var(--space-2);
}
```

## Adapt to another stack
Same in every stack. The target needs an id and, if it is not focusable, tabindex of minus one.

## Anti-patterns
display none on the link (never focusable); the link hidden even on focus; a target that does not move focus.

## Check
Press Tab once on load: the link shows and Enter moves focus into main.
