---
name: emil-design-eng-digest
description: Condensed agent digest of Emil Kowalski's emil-design-eng skill - when to animate, easing and duration, springs, component motion rules, transforms, clip-path, gestures, performance, reduced motion, stagger, debugging. Preloaded by the ui-forge builder and fx roles.
---

# Emil design engineering: agent digest

A condensed digest of `kit-design:emil-design-eng` by Emil Kowalski (MIT, LICENSE beside this file), source
https://github.com/emilkowalski/skills/tree/2d228630ba14/skills/emil-design-eng. It keeps the rules and drops the
philosophy prose, long samples and the interactive review format. For a case this digest does not settle, load the
full skill `kit-design:emil-design-eng`.

## Animate or not
| Frequency | Decision |
|---|---|
| 100+/day (keyboard shortcuts, command palette) | No animation |
| Tens/day (hover, list navigation) | Remove or cut hard |
| Occasional (modal, drawer, toast) | Standard |
| Rare (onboarding, celebration) | Can add delight |

- Never animate keyboard-initiated actions.
- Every animation needs a purpose: spatial consistency, state change, explanation, press feedback, or avoiding a
  jarring appear/disappear. "It looks cool" on something seen often: don't.

## Easing
- Entering or exiting: ease-out. Moving on screen: ease-in-out. Hover or color: ease. Constant motion (marquee,
  progress): linear. Default: ease-out. Never ease-in on UI (it delays the first moment the user watches).
- Built-in CSS easings are too weak; use custom curves:
  `--ease-out: cubic-bezier(0.23, 1, 0.32, 1)`, `--ease-in-out: cubic-bezier(0.77, 0, 0.175, 1)`,
  `--ease-drawer: cubic-bezier(0.32, 0.72, 0, 1)`. Find stronger variants on easing.dev or easings.co.

## Duration
| Element | Time |
|---|---|
| Button press | 100-160ms |
| Tooltip, small popover | 125-200ms |
| Dropdown, select | 150-250ms |
| Modal, drawer | 200-500ms |
| Marketing, explanatory | longer allowed |

UI animation stays under 300ms. Faster feels like a faster app (a 180ms select beats a 400ms one; a fast spinner
feels like a faster load).

## Springs
- Use for drag with momentum, "alive" elements, gestures that can be interrupted, decorative mouse tracking
  (`useSpring` from Motion). Functional graphs and data: no animation beats decoration.
- Config: `{ type: "spring", duration: 0.5, bounce: 0.2 }` (easier) or `mass 1, stiffness 100, damping 10`.
  Bounce 0.1-0.3, none in most UI; use it for drag-to-dismiss and playful moments.
- Springs keep velocity when interrupted; CSS keyframes restart from zero.

## Component rules
- **Buttons:** `:active { transform: scale(0.97) }` (0.95-0.98) with `transition: transform 160ms ease-out`, on
  every pressable element.
- **Never animate from `scale(0)`:** start at `scale(0.95)` or higher with `opacity: 0`.
- **Origin-aware popovers:** `transform-origin` at the trigger (Base UI: `var(--transform-origin)`). Modals are the
  exception: keep center.
- **Tooltips:** delay before the first; once one is open, adjacent ones open instantly with no animation
  (`[data-instant] { transition-duration: 0ms }`). Enter from `opacity: 0; scale(0.97)`, 125ms ease-out.
- **Transitions over keyframes** for anything triggered rapidly (toasts, toggles): transitions retarget mid-flight,
  keyframes restart.
- **Blur masks a bad crossfade:** `filter: blur(2px)` during the change when two states overlap visibly; keep blur
  under 20px (expensive in Safari).
- **`@starting-style`** for enter states instead of a `mounted` effect:
  `.toast { transition: opacity 400ms, transform 400ms; @starting-style { opacity: 0; transform: translateY(100%) } }`.
  Fall back to a `data-mounted` attribute where unsupported.
- **Asymmetric timing:** deliberate press can be slow (hold-to-delete: 2s linear), release is always snappy
  (200ms ease-out). Exit faster than enter.
- Never `transition: all`; list the properties.

## Transforms
- `translateY(100%)` moves an element by its own height: prefer percentages to pixels for drawers and toasts.
- `scale()` scales children (text, icons) too; that is intended for press feedback.
- 3D: `rotateX/rotateY` with `transform-style: preserve-3d` gives depth with no JS.
- Set `transform-origin` to where the trigger lives.

## clip-path
- `clip-path: inset(top right bottom left)`: each value eats in from that side. `inset(0 100% 0 0)` hidden from
  the right, `inset(0)` fully visible.
- Uses: reveal on scroll (`inset(0 0 100% 0)` to `inset(0)` on IntersectionObserver), hold-to-delete overlay,
  comparison slider (clip the top image by drag position), tabs with exact color transitions (duplicate the tab
  list as "active", clip it to the active tab, animate the clip).

## Gestures and drag
- Dismiss on velocity, not only distance: `Math.abs(distance) / elapsedMs > 0.11` dismisses even a short flick.
- Damp past boundaries and apply friction instead of a hard stop.
- Capture the pointer once a drag starts; ignore extra touch points after it begins.
- Test touch interactions on a real device.

## Performance
- Animate only `transform` and `opacity` (they skip layout and paint). Never `padding`, `margin`, `width`, `height`.
- A CSS variable changed on a parent recalculates every child: set `transform` on the element instead.
- Motion shorthand props (`x`, `y`, `scale`) run on the main thread and drop frames under load; use
  `transform: "translateX(100px)"` for hardware acceleration. CSS animations run off the main thread.
- Programmatic and still fast: WAAPI, `element.animate([...], { duration, fill: 'forwards', easing })`;
  interruptible, no library.

## Reduced motion and touch
- `@media (prefers-reduced-motion: reduce)`: fewer and gentler, not zero. Keep opacity and color changes that
  help comprehension; remove movement and position (`useReducedMotion()` in Motion).
- Gate hover effects: `@media (hover: hover) and (pointer: fine)`, since touch fires hover on tap.

## Stagger
Items entering together get a 30-80ms delay each (`opacity 0, translateY(8px)`, 300ms ease-out). Stagger is
decoration: never block interaction while it plays.

## Debugging
- Replay at 2-5x duration or in the DevTools Animations panel; step frame by frame.
- Look for: two overlapping states in a color change, abrupt start or stop, wrong `transform-origin`, properties
  out of sync.
- Look again the next day with fresh eyes.
