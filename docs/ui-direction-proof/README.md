# Proof of the direction method

Does [direction.md](../../skills/ui-stages/direction.md) make better pages than no library? Two invented products
([briefs](briefs.md)), each built twice: once with the method, once without the library.

**Result.** In round 1 the version with the library lost both briefs. The method was improved once, both briefs were
repeated with new agents and a new reviewer, and then the version with the library won both.

| round | Saltmarsh Ferries, dashboard | Hollin & Daughters, homepage |
|---|---|---|
| 1, first version of the method | with 24, without 26 | with 25, without 27 |
| 2, improved method | with 27, without 25 | with 28, without 24 |

**What this does not show.** Two briefs and one reviewer per round are a small sample. The gaps are 2 to 4 points of 30,
and a new agent alone may move a score that much. The improvement was written from the reasons of round 1 and tested on
the same two briefs, so round 2 is not an independent test. In round 2 the shuffle put the library page first in both
pairs. The reviewers are the same model as the builders. These scores do not prove that the library always helps.

## The pages of round 2

Whole pages, taken after the last correction.

### Saltmarsh Ferries: the duty desk

| | with the library | without |
|---|---|---|
| 1440 | ![With the library, 1440 px](dashboard-with-library-1440.webp) | ![Without, 1440 px](dashboard-without-library-1440.webp) |
| 390 | ![With the library, 390 px](dashboard-with-library-390.webp) | ![Without, 390 px](dashboard-without-library-390.webp) |

### Hollin & Daughters: hedge layers

| | with the library | without |
|---|---|---|
| 1440 | ![With the library, 1440 px](homepage-with-library-1440.webp) | ![Without, 1440 px](homepage-without-library-1440.webp) |
| 390 | ![With the library, 390 px](homepage-with-library-390.webp) | ![Without, 390 px](homepage-without-library-390.webp) |

The shots of round 1 are not kept here; its scores and reasons are below.

## How it was done

- Every page had its own fresh agent with the same model (Opus), the same brief, the same limits and the same six
  judging lines. Only the agents with the library were told to follow the method.
- The agents could not write files. They returned the page as text; the caller saved it, rendered it and sent the
  shots back. Each agent could correct its page twice.
- Searches used `--seed`, so they stored nothing, and `opsctl ui-lib pick` was not run: these invented projects must not
  block sites for real ones. `check-direction` printed `ok` for all four directions.
- A fresh reviewer per round saw only the briefs and the shots (first screen and whole page), under neutral names in
  shuffled order.

## Scores

Round 1:

| line | Dashboard with | Dashboard without | Homepage with | Homepage without |
|---|---|---|---|---|
| Fits the brief | 4 | 5 | 5 | 4 |
| Distinct identity | 5 | 4 | 4 | 5 |
| Hierarchy and type | 3 | 5 | 4 | 4 |
| Color | 4 | 4 | 4 | 5 |
| Navigation at both sizes | 4 | 4 | 4 | 4 |
| Free of generic AI tells | 4 | 4 | 4 | 5 |
| Total | 24 | 26 | 25 | 27 |

Round 2:

| line | Dashboard with | Dashboard without | Homepage with | Homepage without |
|---|---|---|---|---|
| Fits the brief | 5 | 5 | 5 | 4 |
| Distinct identity | 5 | 4 | 5 | 4 |
| Hierarchy and type | 4 | 4 | 4 | 3 |
| Color | 4 | 4 | 5 | 4 |
| Navigation at both sizes | 4 | 4 | 4 | 5 |
| Free of generic AI tells | 5 | 4 | 5 | 4 |
| Total | 27 | 25 | 28 | 24 |

## What changed in the method

Round 1 named three faults of the library pages: many parts at one size below the top block, a signature drawing that
needed a note to be understood, and one color or one dark line used for everything. `direction.md` got three rules under
Taste: rank before you draw, the signature reads without a note, one color has one meaning.
The review after round 2 added a contrast line to the method (one library scheme in three has a text pair below 4.5:1) and
shortened two links. No page was built with that last wording.

## The picks

| round | page | layout | navigation | colors | components | motion |
|---|---|---|---|---|---|---|
| 1 | dashboard | fava-pythonanywhere | monkeytype-nav | uwunicorn | none | flubber-shape-morph |
| 1 | homepage | tickets-crumpsallfolkclub-co-uk | lanternhq-nav | zoox-palette | none | p5-generative |
| 2 | dashboard | plutoaerospace | kikk-be-nav | haleypark-palette | none | motion-exit |
| 2 | homepage | edge-drop | ballet-de-marseille-nav | garden-rose | none | svg-path-reveal |

## Token cost of each search step

Measured from the agents' logs: characters of command output divided by 4, plus width x height / 750 per image opened.
It counts all they read before they designed, also the brief and the font list.

| step | round 1 dashboard | round 1 homepage | round 2 dashboard | round 2 homepage |
|---|---|---|---|---|
| Brief and folder list | 679 | 626 | 679 | 733 |
| The method | 1,111 | 1,111 | 1,232 | 1,004 |
| Generic-look guides, library format | 1,645 | 1,833 | 1,492 | 1,304 |
| Searches | 5,507 | 4,400 | 7,958 | 5,297 |
| Entries shown | 4,515 | 2,016 | 1,881 | 2,311 |
| Font checks | 0 | 147 | 757 | 0 |
| Images | 3 images, 3,895 | 6 images, 7,790 | 5 images, 6,062 | 4 images, 5,623 |

Round 1:

| direction | text | images | total |
|---|---|---|---|
| All steps, dashboard | 13,457 | 3,895 | 17,352 |
| All steps, homepage | 10,133 | 7,790 | 17,923 |

Round 2:

| direction | text | images | total |
|---|---|---|---|
| All steps, dashboard | 13,999 | 6,062 | 20,061 |
| All steps, homepage | 10,649 | 5,623 | 16,272 |

The target is at most 20,000 tokens per direction. Three of four met it; the dashboard of round 2 missed it by 61. No
agent kept to the five to seven searches the method calls enough: they ran 12, 12, 12 and 15, several per command. A
command that both searched and showed entries is counted where most of its output went.

## The reviewers' reasons

Their own words. `ferry` is the dashboard, `hedge` the homepage.

### Round 1

**Dashboard, with the library** (shown as `ferry-two`)

- Fits the brief, 4: The 16:05 decision is unmissable, and the timeline shows *Dunlin* free at 15:55, just before it. The log and day totals fall below the desktop first screen, and there is much more to decode in five seconds.
- Distinct identity, 5: The time-and-harbour diagram, with a coral line dropping from the decision block to the 16:05 point, is a real idea drawn from ferry work.
- Hierarchy and type, 3: The top block is strong, but below it the diagram, wind and tide bands, table and vessels compete at similar small sizes. The three action boxes carry equal weight, and the axis labels sit tight under the coral block.
- Color, 4: Coral, yellow and blue on aubergine are memorable and mostly carry meaning. Coral is overworked: it covers the decision, the gust bar, the wind band, *Knot* and both at-risk sailings.
- Navigation at both sizes, 4: The active tab is clear, and the blue badge makes the three messages easy to notice at both sizes. On the phone the badge floats above its label, close to the bar's top edge.
- Free of generic AI tells, 4: The diagram is far from a template. The dashed "Pick one to preview" box looks like placeholder interface, and small captions such as "drawn by car capacity" explain the design.
- Worst flaw: the central diagram needs a disclaimer. Its arrows stop short of the harbours on a precise time axis, so they look like arrival times until you read "Strokes show where a boat is bound, not when it arrives."

**Dashboard, without** (shown as `ferry-one`)

- Fits the brief, 5: The ochre 16:05 block asks "Hold it, or swap the vessel?" with three actions under it. Decision, wind, sailings, vessels and log all fit in one 1440x900 screen.
- Distinct identity, 4: The three-harbour strip, with an arrow for each sailing's direction, belongs to this operator, as do the italic vessel names and hulls sized by capacity. The overall frame is still a familiar panel-and-sidebar dashboard.
- Hierarchy and type, 5: The huge condensed 16:05 is read first, then the question, then the solid dark "Swap to Dunlin" button. Large row times make the table quick to scan.
- Color, 4: Ochre marks the decision and the at-risk sailings, on a dark green that suits a dim office. Pink is less clear: it marks both the late sailing and the 40-knot limit.
- Navigation at both sizes, 4: The desktop bar has a clear active tab, and all six sections fit in a phone bottom bar. The phone labels are small and tightly packed, and "Messages 3" is easy to miss.
- Free of generic AI tells, 4: There are no rounded cards, glows or rows of stat tiles, and the day's totals are one plain line. The dark ground with a single warm accent is a slightly expected choice.
- Worst flaw: the wind ramp has no vertical scale and starts at zero height at "Now", although the wind is already 31 knots. It looks like a forecast but cannot tell the officer whether 16:05 will pass 40. A smaller fault is the empty band in the ochre block above the buttons.

**Homepage, with the library** (shown as `hedge-one`)

- Fits the brief, 5: Space this winter is in the first screen, and prices are large and plain. The "My hedge is 100 metres" line turns the rate into the total a farmer wants, marked as a guide only.
- Distinct identity, 4: The hero shows laid hedge turning into uncut hedge, tied to what is taken and what is free. The rigid stakes and evenly repeated diagonal stems look more like a pattern than a hand-laid hedge.
- Hierarchy and type, 4: The full-width slab name, big prices and big phone number set a clear order. The small "Spoken for" label sits over the season dates, so its meaning is muddled.
- Color, 4: Pale sky, dark green, straw yellow and red berries suit a winter field. The near-black hedge drawings are harsh and lose detail at small sizes.
- Navigation at both sizes, 4: All five sections are visible at both sizes without a menu button, and "Ask Ruth" is picked out in red. On the phone the links are small text in a tight row under a separate tagline.
- Free of generic AI tells, 4: The drawing and plain wording feel specific. The four steps staggered downwards on desktop are a decorative layout trick with no meaning.
- Worst flaw: the desktop Styles drawings are weak as explanation. They are three cropped strips of uneven width, and Brecon and Midland Bullock look like the same pattern at two heights. "One-sided" cannot be seen at all.

**Homepage, without** (shown as `hedge-two`)

- Fits the brief, 4: Quality, cost and space are all answered fast, and the phone number is in the desktop top bar. It has no help with a total price, and the phone first screen shows no number apart from the "Ask Ruth" link.
- Distinct identity, 5: The styles are drawn end-on, so the one-sided Midland Bullock and the stone-faced Devon bank are understood at once. The night scene with one lit window turns "calls after dark" into a picture.
- Hierarchy and type, 4: "£16 to £24" dominates the prices, and "2.4 km" is the clear second read in the hero. The Work section leaves a large empty area under its heading on desktop.
- Color, 5: Brown-purple stems, straw stakes, field green, ochre and a night-blue close look observed from the season. The move from day to dusk gives the page an arc.
- Navigation at both sizes, 4: A ruled bar holds all five links at both sizes, with the phone number added on desktop. On the phone the links are small and run nearly edge to edge, and nothing marks "Ask Ruth" as the main action.
- Free of generic AI tells, 5: The end-on sections and the hedge lengths drawn to scale show trade knowledge, not decoration. The process is a plain dated list, not a row of cards.
- Worst flaw: the hero gives no clear next step. On the phone, "Spoken for" sits over an empty patch of green with the dates detached below, and there is no call link or button in that space.

### Round 2

**Dashboard, with the library** (shown as `ferry-one`)

- Fits the brief, 5: The orange 16:05, the question "hold or swap?", the wind gauge and all three actions sit together at top left. The whole desk view fits in 900 px.
- Distinct identity, 5: The two deck plans moored at the Kell Point quay belong only to a car ferry. Knot's 22 cars reappear as 22 dashed spaces on Dunlin, so the drawing proves the swap works.
- Hierarchy and type, 4: The condensed 16:05 dominates, and the six sailing times form a clear second tier. The bottom band is weaker: four columns of similar small text, with "Messages" squeezed under "Today so far".
- Color, 4: The deep green and navy suit a dim office, and orange is kept for risk. However, the late 14:35 is plain white, so a real problem looks much like "Boarding".
- Navigation at both sizes, 4: The active tab is an unmistakable cream block, and all six sections fit the phone's bottom bar. That bar is tight: "Messages 3" nearly fills its cell.
- Free of generic AI tells, 5: There are no rounded card grids, stat tiles or decorative icons. The drawings carry data.
- Worst flaw: the 14:35, nine minutes late, has no warning color. The officer has to read the strip to find the second problem of the shift.

**Dashboard, without** (shown as `ferry-two`)

- Fits the brief, 5: The yellow slab is impossible to miss, and each action states its consequence ("22 booked cars lose this sailing"). The chart also shows Dunlin becoming free just before 16:05.
- Distinct identity, 4: The harbour-line chart with direction arrows and the wind barb are specific to this job. The small ship silhouettes and the lower tables are ordinary.
- Hierarchy and type, 4: The order of 16:05, then actions, then wind is very clear. Below that, the chart and the timetable repeat the same six sailings, and the chart's lower edge is crowded with small labels around "High water 16:48" and "17:00".
- Color, 4: Yellow for the decision, salmon for late and white for normal is a stricter code than ferry-one's. The large bright slab is harsh for a whole shift in a dim office.
- Navigation at both sizes, 4: All six sections are present at both sizes, with a clear marker on "Now". On the phone the labels are thin and grey, and "Log" sits close to the right edge.
- Free of generic AI tells, 4: The chart is purpose-made. The highlighted panel beside a big-number wind widget is closer to a familiar dashboard pattern.
- Worst flaw: it shows the sailings twice, as chart and as table. This pushes the timetable, vessels and log past the bottom of the 900 px desk screen.

**Homepage, with the library** (shown as `hedge-one`)

- Fits the brief, 5: The first screen shows the craft, the free 2.4 km and Ruth's number. Prices are large and plain further down.
- Distinct identity, 5: The laid hedge meets the uncut, berried one, and the red measure marks the free length. The Hereford cow, the wren and the lit farmhouse for "calls after dark" all come from the content.
- Hierarchy and type, 4: The heavy slab serif gives the name, "2.4 km" and "£16 to £24" real authority. Small grey captions under "The work" look weak beside the drawings, and the page is long, with generous gaps.
- Color, 5: Winter sky, bark brown and berry red come from the subject. The straw price band and the night-blue ending give each part its own mood.
- Navigation at both sizes, 4: All five sections are visible at both sizes, with "Ask Ruth" set apart in red. On desktop the bar sits at the bottom of the first screen, where visitors may not look first.
- Free of generic AI tells, 5: The process is told as one changing hedge rather than numbered cards, and the quote gets a wren instead of a testimonial box.
- Worst flaw: "The work" strip on desktop has a hard vertical seam where the wild hedge stops and the laid one begins. It looks like two pasted pictures, in the very section meant to show careful work.

**Homepage, without** (shown as `hedge-two`)

- Fits the brief, 4: "Taken" against "2.4 km of 6 km still free" answers the availability question at once, and the cut, lay, stake and bind diagram shows trade knowledge. The customer's words, the best proof of quality, are small and easy to miss.
- Distinct identity, 4: The hedge as availability chart and the labelled diagram are strong. The same stake-and-binder drawing then returns in nearly every section, so the page has fewer memorable moments.
- Hierarchy and type, 3: The full-width name is powerful. But the condensed sans used for prices, phone number and availability competes with the slab serif, and "The work" is a short plain list in a lot of empty space.
- Color, 4: Pale blue, field green, straw and berry red are controlled and suit the subject. The near-black branches and flat green bands are colder and more graphic than a real hedge.
- Navigation at both sizes, 5: A plain top bar shows all five sections at both sizes, exactly where people look. Desktop adds the phone number.
- Free of generic AI tells, 4: The drawings are specific. The top bar, headline, button, then numbered steps beside a picture follow a more standard homepage template.
- Worst flaw: the quote from Marged Price is set as a small italic caption under one hedge. The strongest answer to "is the work good?" almost disappears.
