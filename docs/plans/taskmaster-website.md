# Website: what the Taskmaster checked, and the owner's to-do list (part 2)

A ready-to-paste task for one job. File it with `after` set to job cf35d363-c840-4378-b0bb-c829c7687fd5 (part 1), which
built the data: hub contract v3.96, "The Taskmaster's checks", and `docs/design.md`, "Taskmaster".

Repo: milosanokklis-debug/personal-planner. Agent: ui-builder rules (existing pages and components). Mode: critical.

## Task
Show on the website what the Taskmaster found about each finished job, and give the owner one list of the steps only he
can do. The hub stores all of it; this job only reads it, and marks a to-do done or dismissed.

### 1. The mark "Checked by Taskmaster"
On the job lists, the job page and the Board.
- A job has the mark only when `checked` of `GET /jobs/:id/check` is true. In a list, do not ask once per job: read
  `GET /checks?lane=&state=settled` once, keep the newest check per job, and show the mark when its `outcome` is
  `confirmed`, the job is `done` and the check's `job_closed_at` is the job's `closed_at`. A finish after the check takes
  the mark away. The list holds the newest 100 per lane: an older job shows no mark in a list, its job page does.
- The job page also shows the last result: the outcome in words, when, the tested version per repo, every item with
  pass, fail or skip and its proof, `live` or `copy of the live build`, the fix jobs as links, the job's to-dos, and the
  earlier checks (`history`).

### 2. The view "Finished jobs"
Six groups, each with its count, newest first, per lane:

| Group | From `GET /checks` |
|---|---|
| Waiting | `state=waiting`, with its `reason` when it was not ready |
| Being checked | `state=checking`, with `claimed_at` |
| With problems | the job's newest check, `outcome` `problems`, with the fix jobs |
| Waits for you | `waits_owner`, with a link to the to-do |
| Cannot verify | `cannot_verify`, with the `reason` |
| Checked | `confirmed` |

A job is in one group only: the one of its newest check.

### 3. The section "Owner to-do"
`GET /owner-todos?state=open`: title, what does not work until then (`blocks`), the job, and the numbered steps.
- Tick: `POST /owner-todos/:id/done`. Say that the Taskmaster tests the job again.
- Dismiss, with a confirmation that says what it means: `POST /owner-todos/:id/dismiss`. The job's result becomes
  `cannot_verify`.
- Done and dismissed ones are in a closed list below (`state=done`, `state=dismissed`); a dismissed one can still be
  ticked. The open count is on the navigation item.

## Hub routes
All exist in v3.96, and `@ops-hub/client` 0.47.0 has a method for each.

| Route | Client method | Used by |
|---|---|---|
| `GET /checks` | `listChecks` | lists, Board, view 2 |
| `GET /jobs/:id/check` | `jobCheck` | job page |
| `GET /owner-todos` | `listOwnerTodos` | section 3, the count |
| `POST /owner-todos/:id/done` | `completeOwnerTodo` | tick (a person only) |
| `POST /owner-todos/:id/dismiss` | `dismissOwnerTodo` | dismiss (a person only) |

## States of each view
- Loading: the skeleton the other Work Mode panes use, no layout jump when the data comes.
- Empty: one sentence. No checks: "No finished job is waiting for a check." No to-dos: "Nothing for you to do."
- Error: the existing hub notice with a retry; the last data stays on the page. A tick or dismiss that fails puts the
  item back and says so.
- A hub without the routes answers 404: hide the mark, the view and the section; show no error.
- Off (`taskmaster_daily` is 0): the view says that the Taskmaster is off and where to turn it on.

## Rules
- Desktop and phone: nothing overflows at 390 px wide, and every action is reachable with the keyboard.
- Reason, steps, titles and evidence are text written by agents: show them as text, never as HTML. A link opens only when
  it is http or https.
- A poll pauses while the tab is hidden; state its reads per day in the PR (hub D1 budget).
- Update `tests/e2e/mock-hub.mjs` with the routes, so the views can be tested on a copy.

## Done when
- [ ] A job with a `confirmed` check shows the mark in the list, on its page and on the Board; reopening it removes it.
- [ ] Each of the six groups shows the right jobs, and a job is in one group only.
- [ ] A tick sends one request and the item leaves the open list; a dismiss asks first.
- [ ] The loading, empty, error and old-hub states each have a test.
- [ ] `bash scripts/verify.sh` is green.

## Not in this job
No change to the hub, the Taskmaster or the check rules. No notice or email.
