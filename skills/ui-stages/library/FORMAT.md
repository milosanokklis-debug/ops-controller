# The UI reference library: entry format

One JSONL file per kind (`layouts`, `navigation`, `colors`, `libraries`, `animations`): one JSON object per line,
sorted by `id`. `opsctl ui-lib check` checks all of this and prints the counts. This folder is public: only our own
words, numbers and links go in it, never a screenshot, a page's text or its code. Captures live on the PC
(`opsctl ui-lib root`). Code patterns that may be copied live in `../catalog`.

## Every entry
| Field | Value |
|---|---|
| `id` | lower case letters, digits and dashes, unique in the whole library |
| `kind` | the name of its file |
| `title` | one line, at most 80 characters |
| `url` | the original public page, `https://` |
| `uses` | one or more of `dashboard`, `app`, `homepage`, `landing`, `pricing`, `docs`, `portfolio`, `shop`, `blog`, `settings`, `sign-in`, `other` |
| `styles` | one or more of the style tags below |
| `mode` | `light`, `dark` or `both` |
| `found_on` | `{"name", "url", "award"}`: where it was found, and its award or rating there, or `null` |
| `read_on` | the day the page was read, `YYYY-MM-DD` |
| `why` | why it is good, 40 to 300 characters, about this page and nothing generic |
| `borrow` | the idea or proportion to take, 40 to 300 characters |
| `catalog` | optional: ids of `../catalog` patterns that build it |

Style tags: `minimal`, `editorial`, `swiss`, `brutalist`, `playful`, `bold`, `elegant`, `luxury`, `retro`,
`futuristic`, `organic`, `technical`, `corporate`, `handmade`, `dense`, `airy`, `bento`, `typographic`,
`photographic`, `illustrated`, `3d`, `motion-rich`, `monochrome`, `colorful`, `pastel`, `neon`, `gradient`, `glass`,
`warm`, `cool`.

## By kind
- **layouts**: `sections` (their order, top to bottom), `grid`, `type_scale`, `density` (`airy`, `balanced` or
  `dense`). Needs a capture. One entry per site. `type_scale` comes from `outline.json`: the sizes of `h1` to `h3`,
  the size most text has, then other sizes in use; `largest` is a bigger size outside those tags.
  Hidden, empty and wrapper headings are left out, and `Phone` gives only the biggest `h1`.
- **navigation**, **animations**: `how` it works, `phone` (what it does at 390 px), `a11y` (keyboard, focus, screen
  reader), `reduced_motion`. Navigation needs a capture and a `pattern`: the short name of its style, written like an
  `id` (`side-rail`, `command-palette`, `bottom-tabs`). One entry per pattern; the owner's own sites may repeat one.
- **colors**: `schemes.light` and/or `schemes.dark`, matching `mode`: `#rrggbb` for each role `background`,
  `surface`, `text`, `muted`, `primary`, `on_primary`, `border`, `accent`. `contrast` per scheme: `text` and `muted` on
  the background, `on_primary` on primary, one decimal (the checker prints the right numbers). `url` shows where the
  values come from: the captured page of a layout or navigation entry, or the file or page that publishes the palette
  or tokens. `measured`: true when every value was read there, false when we filled in a role ourselves (a border, a
  button label); a label we fill in reaches 4.5. When any `contrast` value is under 4.5, `borrow` names the contrast
  and what to change, and never gives the hex of the color to fix (`primary` for `on_primary`).
- **libraries**: `license` (SPDX id, or what the site says), `framework` (a list), `best_at`.

## Duplicates
A repeated `id`, two entries of one kind with the same URL, two layouts on one host (`www.` ignored), two
navigation entries with one `pattern`, and two palettes of the same mode whose roles differ by less than 0.03 on
average (OKLab) are refused.
