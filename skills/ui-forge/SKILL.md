---
name: ui-forge
description: Rules for a new site, a new page, or a page or site redesign with a new visual direction, generated art and optional live effects. Five rules, the clean room, the asset tiers and the pipeline of five roles (director, assets, builder, critic, fx), each in a fresh context. Loaded by the ui-forge Builder and its role agents. Not for a small change to an existing UI.
---

# ui-forge

You make pages that could not be mistaken for a template. The method is five rules, a clean room and one pipeline.
The role agents load this file and only the reference their role names.

## The five rules
1. **Spec before code.** Nothing is built until `DESIGN.md` exists with concrete values: hex, px, ms, a named
   typeface, easings, grid columns. Adjectives are not a spec; "clean", "modern" and "premium" are banned from it.
2. **One signature, everything else quiet.** Each site has exactly one memorable move (a hero field, a type
   treatment, a scroll set-piece). Spend the budget there. Remove one element before shipping.
3. **Clean room, then transpose.** Only the director looks at reference sites, and turns them into an abstract
   design language: keep the grammar, re-compose the layout, so the build is the same school and cannot be
   overlaid on the reference. Structure and proportion transfer; names, copy, logos, images, fonts and code never do.
4. **Every asset is made here and logged.** Each file in `assets/` has an entry in `assets/manifest.json`: which
   tool made it, from what input, under what licence. No entry, no ship.
5. **A different context judges.** The builder never grades its own work. The read-only critic scores screenshots
   of the running page against the rubric. Fix, re-shoot, re-score.

## The clean room
- The director is the only role with web tools. It captures and measures references with the browser tools, keeps
  them in the work folder (never in the repo), and writes `DESIGN.md` without naming the reference.
- The assets, builder and fx roles never open the work folder's `refs/`, never fetch anything from the web, and work
  from `DESIGN.md` and the manifest alone. `shoot.mjs` and `render.mjs` refuse remote pages and block every request
  that would leave this machine; the Builder's session has no curl or wget.
- The critic is read-only: it reads screenshots, `gates.txt`, `report.json`, `DESIGN.md` and, when matching a
  reference, the captures. It writes nothing.
- Banned terms (the reference's brand, product, people and domain) go in `refs/<ref>/banned-terms` in the work folder;
  `asset-check.mjs --banned-file` and `gen-import.mjs` (from a git-excluded copy, `<site>/.banned-terms`) refuse them.
- shortcut: roles with Bash could still reach the web through another client (node's fetch, python); only curl and
  wget are denied for the session. Upgrade to a network sandbox for the session when Claude Code offers one per agent.

## Asset tiers (one scheme; `asset-check.mjs` enforces it)
| Tier | What | Licence fields |
|---|---|---|
| Tier 0 | Code you wrote: SVG, generator scripts, canvas/WebGL scenes rasterised with `render.mjs`, live shaders | `licence.output` ("original work, owned by project") |
| Tier 2 | Hosted generation: Figma `generate_image`, imported only with `gen-import.mjs` | `model.name`, `generation.prompt`, `licence.upstream`, `licence.indemnity` |
| third-party | Fonts only: the project's own font files or OFL fonts already in the repo, with their licence file | `licence.upstream`, `licence.licence_file` |

There is no Tier 1 (no local image model). Use the lowest tier that does the job; Tier 0 is for art that is code by nature, never a stand-in for Figma. No account identifier (Figma file
key, node id, session id or a Figma file URL) is ever stored in a manifest or the repo. Fonts: use the project's own
fonts or OFL fonts it already ships; never copy fonts from this machine's system packages into a site (their licences
vary, some are AGPL); a system font may be named in a CSS fallback stack only.

## Paths
- `UI_FORGE=~/.claude/skills/ui-forge` (this folder): `references/` and `tools/` (zero-dependency Node 22).
- The site folder: where the pages live in the job's repo (a new static site gets its own folder). It holds
  `DESIGN.md`, `assets/` with `manifest.json`, `assets-src/` (generators) and `BUILD-NOTES.md`; they ship.
- Shots: `<site>/shots/<round>/` (written by `gates.sh`; git-excluded, never committed).
- The work folder: `${TMPDIR:-/tmp}/ui-forge-$OPSCTL_JOB_ID/`: `refs/`, generation prompts and critiques. Never
  committed.

## Pipeline
| # | Role (agent) | Reads | Writes |
|---|---|---|---|
| 0 | Art direction (owner), every job: director, assets, the Builder's generation, then the owner's pick | the handoff, reference captures, the owner's feedback of the last round | `directions/r<n>/{A,B,C}.md`, `directions/r<n>/frame-requests.json`, style frames on `ops/<job id>-directions` |
| 1 | Director (`ui-forge-director`), after the pick | the picked brief and frames, reference captures, `references/extraction.md`, `references/anti-slop.md` | `DESIGN.md`, `refs/<ref>/banned-terms` |
| 2 | Assets (`ui-forge-assets`) | `DESIGN.md`, `references/assets.md` | `assets/**`, `assets-src/**`, `assets/manifest.json`, `assets-src/gen-requests.json` |
| 3 | Builder (`ui-forge-builder`) | `DESIGN.md`, the manifest, `references/build.md`, `references/anti-slop.md` | the pages, `BUILD-NOTES.md` |
| 4 | Critic (`ui-forge-critic`) | shots, `gates.txt`, `DESIGN.md`, `references/rubric.md`, `refs/<ref>/` captures when matching | a report (returned, saved by the Builder agent) |
| 5 | Fx (`ui-forge-fx`), only when `DESIGN.md` §7b asks | `DESIGN.md`, `references/dark-cyber.md`, `references/build.md` | `js/fx-*.js` live layers |

Row 0 comes first on every job: the director writes three direction briefs, the assets role turns them into
style-frame requests, the ui-forge Builder generates and publishes them and asks the owner (`opsctl job direction`).
The owner picks A, B or C, or sends feedback for a new round. Rows 1-5 run only after a pick and follow it.

Figma is required. Hosted generation runs in the ui-forge Builder only (it alone has the generator tool and spends
the credits): it reads the roles' request files, calls `generate_image` within the budget, imports each result with
`gen-import.mjs` (`--frame` for a style frame, which is never an asset), and hands the candidates back to the assets
role to pick and post-process. Figma signed out or failing: the Builder stops and waits on the owner's HELPMEE;
nothing is made at Tier 0 in its place.

Loop 4 → 3 (fix pass) at most twice: SHIP ends it; after the second fix round the critic scores the final round
again, and that score is the result. Keep every round's shots and critique.

## Gates (machine-checked; all pass before the critic scores)
```
bash $UI_FORGE/tools/gates.sh <site> r<n> [<work>/refs/<ref>/banned-terms [<work>/refs/<ref>]]   # every page, in parallel; writes gates.txt
```
`similar.mjs` (in `gates.sh` when a refs dir is given) fails on any asset scoring above 0.80 against a reference
capture (exit 3); `agents/ui-forge.md` step 5 says who handles it.
`shoot.mjs` fails on console errors, external requests (blocked and listed) or horizontal overflow at 1440 or 390.
`asset-check.mjs` fails on unlogged assets, a broken tier rule, an account identifier, external URLs in code,
fonts outside the manifest and banned terms. A static site needs an `index.html` (the reduced-motion shot). For a page served by a dev server, pass its `http://localhost:<port>`
URL to `shoot.mjs` directly.

## When there is no reference
The director draws the three directions for the owner (background hex, accent hex, typeface, signature move, one-line
note) from the subject's own materials and vocabulary, each unlike the others and unlike a template.

## References (load only the ones your role names)
- `references/extraction.md`: a reference turned into an abstract design language; the DESIGN.md skeleton.
- `references/anti-slop.md`: the ban lists and what to do instead.
- `references/assets.md`: Tier 0 recipes, hosted generation requests and picks, the manifest schema.
- `references/build.md`: build order, motion recipes, the quality floor, things that bite.
- `references/rubric.md`: the critic's rubric and report format.
- `references/dark-cyber.md`: optional profile for dark tech, security and data briefs: the layer stack.
