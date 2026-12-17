---
id: vercel-forms
title: Vercel web interface guidelines: forms
source: https://github.com/vercel-labs/web-interface-guidelines/blob/main/command.md
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Sign-up, settings and checkout forms.

## Example
Own summary of the source, tokens only.
```tsx
<input name="email" type="email" autoComplete="email" spellCheck={false} />
```

## Adapt to another stack
Right type and autocomplete, labels that click, paste allowed, errors inline with first error focused.

## Anti-patterns
Blocked paste; a submit button disabled before a request starts; placeholders as labels.

## Check
Rule: input-label covers labels; the rest is read by hand. Owner: state.
