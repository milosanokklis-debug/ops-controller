---
id: dtcg-composite-shadow
title: DTCG composite shadow token: color, offsets, blur, spread, layers
source: https://www.designtokens.org/tr/drafts/format/
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Storing an elevation level as one token. For the CSS look of layers see shadow-layered-elevation.

## Example
From the draft (own summary): a `shadow` value has `color`, `offsetX`, `offsetY`, `blur` and `spread`; give an array
of such objects (or references to shadow tokens) for a layered shadow. Each part may itself be an alias.
```json
"md": { "$type": "shadow", "$value": { "color": "oklch(0 0 0 / 0.12)", "offsetX": "0px",
        "offsetY": "4px", "blur": "8px", "spread": "0px" } }
```

## Adapt to another stack
CSS wants one string: join the parts as `offsetX offsetY blur spread color` for `--shadow-md`. Tailwind v4 then maps it to `shadow-md`. In React nothing changes.

## Anti-patterns
Storing a ready CSS string in the shadow token, so the color cannot be re-themed. One value for what should be layers.

## Check
`tokens.css` has `--shadow-md: 0px 4px 8px 0px oklch(0 0 0 / 0.12)`; a test reads the same fields back from `tokens.json`.
