---
id: contrast-apca-note
title: Contrast note: APCA Lc values as a second opinion for dark themes
source: https://git.apcacontrast.com/documentation/APCA_in_a_Nutshell.html
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Dark themes where a 4.5:1 pair still looks hard to read.

## Example
Own summary of APCA in a Nutshell (copyright Myndex, no open license found): APCA returns a lightness contrast `Lc` from 0 to 105+, perceptually even,
so one Lc means the same readability for light-on-dark and dark-on-light. The page says WCAG 2 overstates contrast for very dark colours.
Typical targets: Lc 90 preferred body text, 75 minimum for columns of body text, 60 minimum for other content text, 45 for large headlines,
30 absolute minimum (placeholder). It is the candidate method for WCAG 3, which is a draft.

## Adapt to another stack
Treat it as advice only: the pass/fail gate stays WCAG 2 (4.5:1) until a standard adopts APCA. Use an APCA calculator to compare the dark pairs.

## Anti-patterns
Replacing the 4.5:1 gate by APCA in a project that must claim WCAG 2.2 AA.

## Check
Dark text pairs also reach Lc 60 or more in an APCA calculator (note in STAGES.md, not a gate).
