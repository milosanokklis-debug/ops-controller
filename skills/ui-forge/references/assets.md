# Assets: make them here, log every one

For every pixel that is not text, a client can be shown where it came from. Use the lowest tier that does the job.

## Tier 0: code you write (art that is code by nature)
- Vectors: hand-written SVG, or SVG from a Node script in `assets-src/` with a seeded PRNG. Icons: one 24 px grid,
  one stroke width, drawn by you.
- Raster "photography substitutes": a scene as a local HTML file in `assets-src/` (canvas 2D, WebGL, SVG filters),
  rasterised with `node $UI_FORGE/tools/render.mjs assets-src/hero.html assets/img/hero.webp --size 2400x1500
  --quality 84`. The scene sets `window.__ready = false` first and `true` when drawn, and loads nothing remote
  (`render.mjs` blocks it and fails). Cut-outs: `--transparent`, check over two background colours. Layered plates
  that must register come from one scene rendered once per layer (`--param layer=far`).
- Good subjects: layered noise ridgelines with atmospheric perspective, water, fog, light shafts, strand fields,
  paper and material textures, still lifes from primitives with soft shadows, duotone plates, maps, diagrams.
- Live backgrounds: canvas or WebGL in the site's own `js/`, logged with kind `shader`.
- Write generators from first principles; never paste code from shader galleries, pens, answers or library examples
  (their licences follow the code). Published algorithms (value or simplex noise, fBm, Poisson disc) implemented by
  you are fine; name them in `generation.algorithms`.

## Tier 2: hosted generation (Figma `generate_image`)
For imagery Tier 0 cannot fake. The design roles never call the generator: they write requests; the ui-forge Builder
generates (it alone spends the credits) and imports each result with `gen-import.mjs`, which refuses hosts outside
the generator's, non-image responses, and prompts that name a style source, an artist or a banned term.
1. World bible (director, `DESIGN.md` §7a), repeated word for word at the top of every prompt:
   `Art direction for "<site>": <medium>. Palette: 85% <#hex name>, 10% <#hex name>, 5% <#hex name> for light sources
   only. Light: <key type> from <direction>, deep falloff. Camera: <lens>, <angle>, horizon at <position>. Texture:
   <grain>. Physical mood: <three words>.`
2. Requests (assets role, `assets-src/gen-requests.json`):
   `{ "budget": 13, "requests": [ { "id": "hero", "use": "index hero, text in left 55%", "ratio": "16:9",
   "candidates": 2, "prompt": "<world bible> A 16:9 hero of <concrete subject, material, action>. Composition:
   <subject in the right 40%; left 55% near-black for the headline>. No text, letters, numbers, logos, watermarks or
   UI. Avoid <named cliches>." } ] }`
   - A concrete physical metaphor, named materials and lighting, a medium or movement; never a living artist, a
     brand, a site or "in the style of".
   - Layout in proportions, with real negative space for text. Isolated objects "on pure flat black #000000, no floor,
     no shadow", composited with `mix-blend-mode: screen`. Textures "flat, top-down, even light, no vignette".
   - No legible text in any plate ("documents and labels as indistinct marks"); all readable text is live DOM.
   - Two candidates for a hero, one for the rest; at most 13 generations per site after the pick, plus at most six
     per art-direction round (a style frame and at most one reference image per direction).
3. Pick and post-process (assets role): look at every candidate; reject any with readable text or a real name.
   Crop to the layout, grade to the palette in a Tier 0 scene via `render.mjs` (this is also the human-authorship
   step), export WebP at the used sizes. Delete unpicked candidates and their entries. Kept entries get
   `review.status: "picked"`, `human_edits` and `used_in`.

Figma is required: when `opsctl job imagegen` exits 3 or the generator fails, the Builder stops and waits for the
owner; a Tier 2 asset is never remade at Tier 0 in its place.

## Fonts (third-party)
Only the project's own font files or OFL fonts it already ships, copied with their licence file into
`assets/fonts/<family>/`: one entry per family. Never copy fonts from this machine's system packages into a site.

## Manifest: `assets/manifest.json`
```json
{ "site": "<name>", "assets": [
  { "id": "hero-plate", "path": "assets/img/hero.webp", "kind": "image", "tier": 0,
    "tool": { "name": "render.mjs", "script": "assets-src/hero.html", "command": "node render.mjs ... --size 2400x1500" },
    "generation": { "description": "what it shows, in words", "seed": 4217, "algorithms": ["value-noise fBm (own)"] },
    "licence": { "output": "original work, owned by project", "upstream": "none" },
    "used_in": ["index.html#hero"], "review": { "status": "auto-pass", "by": "assets" } },
  { "id": "font-body", "path": "assets/fonts/body/Body-Regular.woff2", "files": ["assets/fonts/body/Body-Bold.woff2"],
    "kind": "font", "tier": "third-party", "tool": { "name": "copy" },
    "licence": { "output": "unmodified copy", "upstream": "OFL-1.1", "licence_file": "assets/fonts/body/OFL.txt" },
    "used_in": ["css/tokens.css"] } ] }
```
Kinds: image, svg, icon, font, shader, texture, video. Tier 2 entries are written by `gen-import.mjs` (model,
prompt, licence, indemnity "none (free plan)"). A file the builder will write later may be reserved with
`review.status: "pending-builder"`. Never store a Figma file key, node id, session id or file URL.

## Finish
`node $UI_FORGE/tools/asset-check.mjs <site> --write-hashes` exits 0. Then look at each raster (Read it): if it
reads as a placeholder, remake it. A flat gradient with noise is not a hero image.
