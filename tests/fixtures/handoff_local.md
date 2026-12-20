# Clean up old build caches on this PC

## Goal
Free disk space by removing build caches older than 30 days under ~/code.

## Non-goals
- No repo changes and no PR.
- Nothing outside ~/code is touched.

## Context
- Repo: me/app (kept for the record; no change to it)
- Files: `~/code/*/node_modules/.cache` and `~/code/*/.pytest_cache` hold the caches.
- Attachments: none
- Evidence: `$ du -sh ~/code/*/node_modules/.cache` shows the caches

## Constraints
- No secrets in the repo, no pushes to main, no questions to the owner (ask BigBossSteven with `opsctl job ask`).
- May touch only: `~/code/*/node_modules/.cache`, `~/code/*/.pytest_cache`.
- The report says what was done, where things are now, the commands run, how it was checked, and what is left.

## Steps
1. **List the caches and their sizes**
   Files: none (read only)
   Check: `du -sh` prints each cache folder older than 30 days.
   Proof: `opsctl job proof run --step 1 --kind command -- du -sh <the cache folders>`
2. **Remove them**
   Files: the folders listed in step 1
   Check: `du -sh` on the same folders reports nothing, and `df -h ~` shows more free space.
   Proof: `opsctl job proof run --step 2 --kind command -- df -h ~`

## Done when
- [ ] The listed caches are gone.
- [ ] report.md lists the space freed.

## Risks
- None.

## Open questions
- None.
