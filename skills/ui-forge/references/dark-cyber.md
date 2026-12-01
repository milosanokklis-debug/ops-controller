# Profile: dark cyber (optional)

For briefs about dark tech, security, infrastructure or data, or "make it pop", when `DESIGN.md` §0 names this
profile. It keeps the five rules: one signature still leads, and every layer below serves the subject. What changes
is the floor for richness: a plain dark dashboard is a failure here.

## The layer stack (each key screen at 1440, a reduced form at 390)
| # | Layer | Made with | Rule |
|---|---|---|---|
| L0 | Chrome | header and rails | opaque, or at least 96% with a 12 px backdrop blur; content never ghosts through |
| L1 | Tinted base field | CSS or a canvas | brand-tinted near-black, never #000 behind text; slow ambient motion allowed |
| L2 | Structure | grid lines, tick rails, coordinates | 5-15% opacity, one spacing value; unnoticed until looked for |
| L3 | Motivated light | radial gradients, fog, sweeps | every glow has a source on screen; it adds +8 to +20 /255 at its centre and stays under the text-zone contrast limits; bright bloom under 15% of the viewport |
| L4 | Hero visual | a Tier 2 plate composited with live layers, or a Tier 0 scene | one per section, from the concept: the thing a visitor remembers |
| L5 | Data and HUD | DOM and SVG | real domain values (IDs, severity, points, times); never decorative numbers |
| L6 | Texture | grain or `feTurbulence` | 0.02-0.04 amplitude; it removes banding |
| L7 | Interaction light | cursor light, hover glow, packets along edges | inertia and return to rest; 100-300 ms feedback; never under text being read |

A hero of flat colour and text fails. A section with no L3-L5 element fails unless it is a deliberate breather (at
most one in three sections).

## Budget per site
- Tier 2 plates: 4-10 shipped from about two candidates each (hero and section plates, textures, isolated objects on
  #000 for screen blending). Signed out: Tier 0 scenes fill the same slots.
- Live effects: at least three layer types across the site, one signature effect, all written in the site's own
  `js/fx-*.js` from first principles (no effects library is vendored).
- Vectors from code: icons, badges, marks, diagrams, HUD furniture.
- One concept, one palette, one light direction across all of it.

## Colour, light and motion
- One hue family and one hot accent with one job; red only for severity.
- Desaturate accents on dark; no thin type (medium and up); text at least 4.5:1 over the brightest frame behind it;
  chart marks at least 3:1.
- Dim the chrome so content and the hero light lead.
- Ambient motion slow and behind content; reactive motion with inertia; UI feedback 100-300 ms; nothing blocks for
  more than 500 ms. Reduced motion renders the effects once as a rich still. A visible pause control for ambient
  motion; `?fx=static` gives deterministic frames.

## Cliches still banned
Hooded figures, green code rain, padlocks and shields, circuit traces, neon grid floors, everything blue, random
plexus dot nets → instrument-style views of real data, physical metaphors from the concept, networks with real
topology.

## Critic
Score Richness (×4): the layers present per key screen, whether each is purposeful and cohesive, whether the art
reads as one world.
