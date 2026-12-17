---
id: oklch-chroma-gamut-fallback
title: OKLCH gamut: clamp chroma and add a P3 override
source: https://evilmartians.com/chronicles/oklch-in-css-why-quit-rgb-hsl
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
A high-chroma brand color looks different or wrong on some screens.

## Example
Own summary of the Evil Martians article: not every OKLCH value exists on every screen; browsers should map it to the nearest
displayable color but some clip, which can change the hue. The article's pattern: an sRGB-safe value by default and the wider
P3 value inside `@media (color-gamut: p3)`; the stylelint-gamut plugin finds colors that need it.
```css
:root { --primary: oklch(0.62 0.19 250); }
@media (color-gamut: p3) { :root { --primary: oklch(0.62 0.24 250); } }
```
`ui_tokens.py` clamps chroma by bisection until the color is inside sRGB.

## Adapt to another stack
Plain CSS, any stack. Put the P3 block after the `:root` block in `app/globals.css`.

## Anti-patterns
Using chroma 0.3+ at every lightness. Clamping by clipping RGB channels (hue shift).

## Check
Every generated color converts to linear sRGB inside 0..1; the contrast check uses the same conversion.
