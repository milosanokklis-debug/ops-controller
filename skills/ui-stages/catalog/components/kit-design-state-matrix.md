---
id: kit-design-state-matrix
title: kit-design shadcn showcase: the variant x state matrix
source: https://github.com/shadcn-ui/ui/tree/e55b60b1014c/skills/shadcn
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Documenting or reviewing a primitive (button, input, select, checkbox, switch, tabs).

## Example
Own summary of the shadcn skill vendored in plugins/kit-design (MIT, see plugins/VENDORED.md): primitives are shown as a matrix of variants as rows and states as columns; interaction states are pinned with a data-preview attribute so they render without a pointer. Exhaustive combinations belong in tests, composed components get one typical example.
```tsx
<StateMatrix rows={variants} render={(variant, state) => (
  <Button variant={variant} {...previewState(state)}>Label</Button>
)} />
```

## Adapt to another stack
Record the matrix as JSON for scripts/ui_components.py check-matrix: variants, states and the tokens per cell.

## Anti-patterns
Rendering every prop combination; putting the state name inside the component.

## Check
check-matrix prints ok: every variant has default, hover, focus-visible, active and disabled.
