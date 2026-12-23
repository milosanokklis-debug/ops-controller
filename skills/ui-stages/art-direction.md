# Art direction: the owner picks from images

**Ask** for a new site or page, a redesign, or a new palette or look. **Do not ask** for a small change to an
existing UI, when `design/tokens.json` or the task already settles the look, or when the handoff has a
`Picked direction:`. Only the owner picks.

## Make the options
1. Follow [direction.md](direction.md): one search, then two or three clearly different directions from it, each with
   its own picks: palette, type and layout all differ. No Figma is needed.
2. Make each one self-contained local HTML file of the **same screen** with the job's real content (no lorem, external
   request, secrets or customer data).
3. Render it: `node ~/.claude/skills/ui-stages/tools/render.mjs a.html a.png --size 1440x900`. Open each PNG. Fix
   blank areas, cut-off text and unreadable contrast, then render again.

Keep these files in your scratch folder; never commit them.

## Ask
```bash
opsctl job direction --round 1 --text "Which look for the stock page?" \
  --option A a.png "Calm: slate and cream, serif titles" \
  --option B b.png "Dense: dark table, one amber accent" \
  --option C c.png "Bold: big numbers on white"
```
One question line, one short note per option, 2 to 5 options in letter order. The command uploads the images and
asks. Then end your turn; you are resumed with the answer.

- **A letter**, alone or with notes, is the pick. Apply the notes.
- **Anything else** asks for changes: make new options from it and ask again with `--round 2` and new images.
- **Rendering fails twice**: `opsctl job direction --round 1 --failed "<what failed>"`, then end your turn. Never ask
  without images. An answer to a `HELPMEE (art direction images)` is no feedback: ask the same round again.

## Record the pick
Write it into the handoff Context, the project doc, or (a Builder) your `design/STAGES.md` line, so that no later
agent asks again:

`Picked direction: round 1, B. Palette #11151c #f2efe6 #e8a33d; type Inter 14/20, tabular numbers; layout full-width
table with a left filter rail; signature: amber row marker. Owner's notes: larger buttons.`
