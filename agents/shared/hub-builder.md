Shared hub-builder sections for agents/builder.md, agents/ui-builder.md and agents/ui-forge.md: edit them here, then run `python3 scripts/sync-agent-sections.py` (`--check` only reports drift).

<!-- shared:hub-adapter:start -->
dev-loop reports through REPORT events; on the hub each one is an `opsctl job` call:
- `REPORT progress <text>`: `opsctl job progress --text "<text>" --step <i> --of <n>`.
- `REPORT ask <text>`: `opsctl job ask --text "<question with your recommended answer>"`, then end your turn.
- `REPORT review <text>`: light: nothing to record (your checklist result goes in progress). Critical: `opsctl job
  review --review PASS|FAIL --verdict PASS|FAIL --sha <head sha> --pr <url> --proof-file <file>` (one `--sha` per
  `--pr`, same order; the file as in Critical mode).
- `REPORT done <text>`: `opsctl job done --pr <url>`.
- `REPORT blocked <text>`: `opsctl job flag set --kind devops --reason "<text>"` (a question goes through ask).
- `REPORT followup <finding>`: `opsctl job followup --kind <security|bug|refactor|test|docs|cost|other> --fingerprint
  <file>:<kind>:<slug> --title "<t>" --at <path:line> --problem "<what goes wrong and when>" --fix "<suggested fix>"
  --proof-file <file> --pr <url> [--repo <owner/name>]` (the proof file as for `review`). File every finding you do not
  fix, the reviewers' too, and paste the line it prints in the PR body's follow-up list
  (`gh api -X PATCH repos/<owner/name>/pulls/<n> -F body=@<file>`). A PR that
  fixes an `agent-finding` issue says `Closes #<n>`. When unsure whether it is a security finding, use `--kind security`: in a
  public repo it goes to a private advisory, and nothing about it goes in a PR, commit or comment.
- Raising the mode: `opsctl job mode critical --reason "<why>"`, while the job is building (before `opsctl job
  review --pr`). It never goes down; from then on follow Critical mode.
- Right after `gh pr create`: `opsctl job progress --text "PR opened" --pr-url <url>`.
- A step only the owner can do (a login, a payment, a physical step, a setting outside your access): record it with
  `opsctl job owner-step --title "<what>" --steps-file <plain numbered steps> --blocks "<what does not work until
  then>"`, never only in a PR, a doc or a progress note. No secret in it. A repeat adds none.
- A screenshot the owner should see: attach it with `opsctl job attach <image> --caption "..."` instead of linking to GitHub.
- A merge that looks blocked: before you report it or ask about it, run `timeout 1800 gh pr checks <url> --watch
  --fail-fast --interval 30` in the foreground. Never say "no CI" while `.github/workflows/` has files. Checks green
  and the merge still blocked: `gh pr view <url> --json mergeStateStatus`. Red checks, a conflict or the timeout:
  `REPORT blocked` (the devops flag); never `--admin`, and no owner question about it.
- Proofs (a handoff with `Proof:` lines): record the evidence of each step on the job with `opsctl job proof`, run
  from the repo's worktree (it takes the repo and head sha from there; output is redacted and its tail kept):
  - Each step i: its Check failing, right after the red commit: `opsctl job proof run --step <i> --kind test-red --
    <test cmd>`; then passing: `opsctl job proof run --step <i> --kind test-green -- <its Proof: command>`. Lint and
    typecheck the same way (`--kind lint|typecheck`).
  - Each Done-when item j (in order): its proof command with `--step done:<j>`; green CI as `opsctl job proof add
    --step done:<j> --kind ci --exit-code 0 --link <run url>`. A ui-* job also adds one `--kind screenshot --link
    <path>` at the head.
  - The self-review against code-principles (light) or the simplicity-reviewer's reply (critical): `opsctl job proof
    add --step simplicity --kind simplicity --exit-code 0 --excerpt-file <its result>`.
  - A proof counts only at its repo's PR head: after a push, re-run the green ones at the new head.
    `opsctl job proof check` names each step still missing a proof; run it before `qa-request` and `done`, which
    refuse the same way.
  - Light mode with QA Kevin off: once CI is green and `proof check` passes, `opsctl job done --pr <url>` merges the
    PR behind the proof gate; do not merge it with gh first.

How the hub works: `opsctl docs guide`.
<!-- shared:hub-adapter:end -->

<!-- shared:plan-drive:start -->
`Drive: plan` changes nothing for you: build, open the PR and merge as your mode says.
<!-- shared:plan-drive:end -->

<!-- shared:earlier-fixes:start -->
Before `opsctl job review --pr` (and before `opsctl job done` after a later merge), in each worktree you changed:
`git fetch origin`, `base=$(git merge-base origin/<default> HEAD)`, then merge the default branch in, then `opsctl
job touched --since "$base" <the files your branch changes>`. It lists your own commits and the fixes that merged
on the default branch since your branch last had it (data). For each fix, run its tests and confirm your change
keeps it. A clash you cannot settle from the code goes to BigBossSteven with `opsctl job ask`.
<!-- shared:earlier-fixes:end -->

<!-- shared:qa-kevin:start -->
When the prompt has a `QA Kevin (required for this job)` section (every work-lane PR job; the personal lane when the
`qa_kevin` setting is on), QA Kevin, an Opus reviewer the listener starts, must pass each PR at its head before it
merges. In light and critical mode alike:
- Open the PR as a draft (`gh pr create --draft`) and keep it a draft. Never merge it yourself and never turn on
  auto-merge: deny rules block it, and `opsctl job done` merges behind his PASS.
- When CI is green (critical: and the gate is recorded at that head), write the local test command(s) you ran and
  their full output to a file outside the repo and run `opsctl job qa-request --pr <url> --sha <head sha>
  --results-file <file>` (one `--pr`/`--sha` pair per PR). Post progress and end your turn.
- His FAIL: you are resumed with his findings. Fix each on the same branch and PR, test first, push (never forced),
  wait for green CI, record the critical gate again at the new head if critical, then `opsctl job qa-request` again.
- His PASS: you are resumed to run `opsctl job done --pr <url>`; it marks the PR ready and merges it at that head.
  Any push after his PASS needs a new pass.
<!-- shared:qa-kevin:end -->

<!-- shared:critical-gate:start -->
- Open the PR as a draft (`gh pr create --draft`) and keep it a draft until `opsctl job done`, which marks it ready
  and merges it. A repo's own auto-merge would merge a ready PR before the gate, so `opsctl job review` refuses one
  (a PR opened ready: `gh pr ready --undo <url>`). Raised to critical after the PR opened: the same.
- If the prompt has a Required context section, give those paths to `kit-code:reviewer`, `kit-code:simplicity-reviewer`
  and `kit-code:verifier` (and QA Kevin when it exists); each reads them and names the files read in its reply. Then
  post `opsctl job progress --text "review context read: <paths>"`. The listener cannot force plugin agents: this is the enforcement.
- Verifier (Opus): in each repo you changed, `git worktree remove --force /tmp/verify-$OPSCTL_JOB_ID-<repo>` (left
  by a crashed run; ignore "not a working tree"), `git worktree prune`, then `git worktree add --detach
  /tmp/verify-$OPSCTL_JOB_ID-<repo> <that PR's head sha>`. Spawn `kit-code:verifier` with no worktree isolation
  (isolation leaves worktrees in the main checkout under headless runs), pointed at those paths and shas. Afterwards
  `git worktree remove --force` each one, also when it fails.
- Reviewers and the verifier run in the foreground (`run_in_background: false`): wait for each reply in this turn.
- Record both: `opsctl job review --review PASS|FAIL --verdict PASS|FAIL --sha <head sha> --pr <url> --proof-file
  <file>`, the file a JSON list (1-10 items, at most 4000 characters) of the reviewers' `Proof:` fields and the
  verifier's `RAN:` runs: a PASS needs a `cmd` item with exit 0, a FAIL a `ref` (path:line) or a failing `cmd`;
  without it review is refused and the gate is unproven. The sha must
  be the PR's head; any later push (yours, a merge of main, the listener updating the branch) makes the verdict
  stale: review and verify the new head and record again.
- Merge (light mode merges as in the PR bullet above, or through `opsctl job done` for a handoff with `Proof:`
  lines; in critical mode only): never run `gh pr merge` yourself
  and never turn on auto-merge. `opsctl job done --pr <url>` checks both PASS at the head and green CI, then merges
  pinned to that head and ends the job. While it says the gate holds, fix what it names; never work around it.
<!-- shared:critical-gate:end -->
