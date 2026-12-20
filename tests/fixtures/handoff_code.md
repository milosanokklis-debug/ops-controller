# Add a dark mode toggle

## Goal
The settings page has a dark mode toggle; the choice is kept across reloads.

## Non-goals
- No new colour palette: dark mode reuses the existing tokens.
- No per-page theme overrides.

## Context
- Repo: me/app; related repos: none
- Files: `src/settings/Settings.tsx` renders the settings page; `src/theme/tokens.css` holds the light and dark tokens.
- Attachments: `$OPSCTL_ATTACHMENTS/mockup.png` shows where the toggle goes.
- Run the checks with: `npm test`
- Evidence: `src/settings/Settings.tsx:20` renders no theme toggle today

## Constraints
- No secrets in the repo, no pushes to main, no questions to the owner (ask BigBossSteven with `opsctl job ask`).
- Keep the existing `useTheme` hook API.

## Steps
1. **Store the theme choice**
   Files: `src/theme/useTheme.ts`, `src/theme/useTheme.test.ts`
   Check: a test written first fails: given a stored "dark", when the hook mounts, then it returns "dark".
   Proof: `npx vitest run src/theme/useTheme.test.ts`
2. **Add the toggle**
   Files: `src/settings/Settings.tsx`, `src/settings/Settings.test.tsx`
   Check: a test written first fails: given the settings page, when the toggle is clicked, then the root has class `dark`.
   Proof: `npx vitest run src/settings/Settings.test.tsx`

## Done when
- [ ] The toggle switches the theme and the choice survives a reload.
- [ ] The repo's checks pass (`npm test`).

## Risks
- Server-rendered pages may flash the light theme before the script runs; set the class before first paint.

## Open questions
- None.
