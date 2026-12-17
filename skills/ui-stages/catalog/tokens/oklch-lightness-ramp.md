---
id: oklch-lightness-ramp
title: OKLCH lightness ramp: fix hue, step lightness, tune chroma
source: https://evilmartians.com/chronicles/oklch-in-css-why-quit-rgb-hsl
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Generating a brand or neutral scale instead of picking hex values by eye.

## Example
Own summary of the Evil Martians article: in OKLCH `L` (0..1) is perceived lightness, so equal steps look equal across hues
(HSL does not). `H` is an angle (red near 20, yellow near 90, green near 140, blue near 220). `C` starts at 0 (gray) and its
maximum depends on hue and lightness. A ramp keeps `H`, steps `L`, and lowers `C` near the ends.
`ui_tokens.py` uses L = 0.98, 0.95, 0.90, 0.82, 0.72, 0.62, 0.52, 0.42, 0.32, 0.22, 0.15 for steps 50..950 and chroma 0.19 (brand) or 0.012 (neutral).

## Adapt to another stack
Output `oklch(L C H)` strings straight into `@theme`; Tailwind v4's own palette is OKLCH too, so utilities and opacity (`bg-primary-600/50`) work.

## Anti-patterns
A ramp with the same chroma at every step (clipped or garish ends). Choosing text steps by eye, not by computed contrast.

## Check
Ramp lightness is monotonic and each text step passes the contrast check against its background.
