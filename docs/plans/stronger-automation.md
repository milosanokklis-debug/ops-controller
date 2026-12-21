# Stronger automation: quality, final review, Devops MCP auth, a better project manager

Goal: the owner's ask comes back already run and checked by an agent, with a "where to look" summary. CI (with the e2e tests) runs once, at the end of each job. A new site or page is checked for complete content and a passable look, not only for working. Devops fixes MCP failures or sends the owner a clickable fix. The project manager clears stuck jobs without the owner chasing them.

Non-goals: no agent, hub, listener or CI change in this plan (each fix is a follow-up job). It does not cut agent files (job 51c9a391) or redesign the Projects page (job 4e0dbb37).

## Findings

1. The end-to-end tests never run. personal-planner has 22 Playwright specs (`tests/e2e/`, `package.json` script `"e2e": "playwright test"`), but `.github/workflows/greenlight.yml` runs only lint, typecheck and vitest shards, and `scripts/verify.sh:12` stages are `lint,typecheck,test,other`. Green CI does not show that the pages work.
   Evidence: `personal-planner/.github/workflows/greenlight.yml:8` has no e2e or playwright step (`$ grep -n -iE "e2e|playwright" .github/workflows/greenlight.yml scripts/verify.sh` prints nothing) while `tests/e2e` holds 22 specs.
2. Nobody runs the result the way the owner would. QA Kevin reviews the diff for security, context, tests, handoff, budget and proofs. He reads code and reruns at most 2 test commands; he never opens the page or runs the feature. A light-mode Builder checks its own work against a checklist.
   Evidence: `agents/qa-kevin.md:18-49`; `agents/shared/hub-builder.md:7,27,32`.
3. Final verification exists only for AUTO projects. Even there it checks merges, CI and criteria read-only, with nothing run on the merged or deployed result. A single job ends at merge, so the owner does the final check.
   Evidence: `agents/project-manager.md:74` "Final verification (AUTO projects only)"; `agents/project-manager.md:74-88`.
4. The project manager acts as first responder only in AUTO projects. Single jobs have no owner of "stuck". Job 87ba42c3 (cleaner: could not clean, from 2026-12-17) posted its report but is still `building` on 2026-12-21. The board also shows 7 auto-made "update notices / needs attention" jobs on agent@zeepo, all cancelled by hand.
   Evidence: `agents/project-manager.md:57`; job 87ba42c3.
5. MCP failures are invisible or look alike. `opsctl/connections.py` skips local stdio servers, which are all the kit plugin servers. The plugin gate makes every server an agent doesn't use show as "failed", so a session can't tell a gated server from a broken one (this qualifier's session listed 5 of them as failed). Devops is started only by a stalled or devops flag, and a failing or unauthenticated MCP server never raises one. The hub shows a fix link only for claude.ai connectors. A remote MCP server that "Needs authentication" gets a status, no link and no alert.
   Evidence: `opsctl/connections.py:5-6,131` "a local stdio server: not OAuth"; `connections.py:136`; `plugins/*/scripts/mcp-gate.sh:4-5`; `agents/devops.md:11-14`; `ops-hub/src/connections.ts` `CONNECTORS_URL`.
6. The work lane does not connect to the PostHog MCP or the context-feed pages (the owner's report in this job's chat, 2026-12-21). PostHog appears in no repo, so it was added by hand on the device. Nothing reports or repairs it, and the owner cannot add an MCP from the hub.
   Evidence: `$ grep -rni posthog ops-controller/opsctl ops-hub/src personal-planner/src` prints nothing; owner chat 2026-12-21.
7. The jobs don't push back on quality. The owner's quality problems surface as new asks rather than rejects, so nothing feeds back into the agents.
   Evidence: `opsctl job history` shows rejects=0 on all 50 hub-lane jobs; 25f7ae6e Project page, then 4e0dbb37 Projects page again.
8. CI runs on every push, not once at the end. The workflow has no draft filter, so every push to a Builder's draft PR starts a full run, yet the Builder keeps the PR a draft until `opsctl job done` and waits for green CI mid-build. Runs are spent on half-done work, and adding e2e would make each one slower.
   Evidence: `personal-planner/.github/workflows/greenlight.yml:8` (and the same `pull_request:` trigger in ops-hub and ops-controller `greenlight.yml`); `agents/shared/hub-builder.md:52,54,58,64`.
9. Nobody checks that a page holds all its information or looks passable. QA Kevin and ui-qa have no content or look check. Only ui-forge has a critic for looks, and its rubric scores looks, not whether the content is complete. An informational page can pass every check while missing facts, or still holding placeholder text.
   Evidence: `$ grep -n -iE "lorem|placeholder|content|information" agents/qa-kevin.md` prints nothing; `agents/ui-forge-critic.md:3`.

## Follow-ups

### F0 Reconnect PostHog MCP and the context feeds now
Repos: milosanokklis-debug/ops-controller (no PR expected)
Agent: local-builder (work-lane device)
Mode: light
Size: S
Urgent, owner request in chat.
Prompt: On the work-lane device find why the PostHog MCP server and the context-feed pages do not connect (`claude mcp list`, `opsctl connections --report`, the feed health on the hub), fix them, and get both to `connected` on the hub. Any login the owner must do goes to the hub as a HELPMEE with the link.

### F1 Run the e2e tests in CI, and run CI only once, at the end
Repos: personal-planner, ops-hub, ops-controller
Agent: ops-builder
Mode: critical (CI, agent definitions, cross-repo)
Size: L
Owner agreed, chat 2026-12-21.
Prompt: (a) Add a Playwright job to personal-planner `greenlight.yml` and a `verify.sh` stage `e2e` (ops-hub too if it has e2e). Failing specs get fixed or quarantined with an issue. (b) In `greenlight.yml` of all three repos: `pull_request` gets `types: [opened, synchronize, reopened, ready_for_review]` plus a job-level `if: github.event.pull_request.draft == false`, so a draft PR runs no CI. Pushes to main still run. (c) The Builder runs the repo's checks locally while it builds (`bash scripts/verify.sh`, e2e included) and stops waiting for CI mid-build (`hub-builder.md:54,58`, `opsctl/agents.py:562`). `opsctl job done` / `qa-request` marks the PR ready, which starts the single CI run, and the merge still waits for it to be green. A red final run sends the job back to the Builder.

### F2 Acceptance proof for every job
Repos: ops-controller
Agent: ops-builder
Mode: critical (agent definitions)
Size: L
Prompt: The handoff template and Qualifier require one Done-when item `Acceptance:` that runs the feature as the owner would (an e2e spec, a screenshot of the real page at 1440 and 390, or the real CLI command). QA Kevin gets check 8: run the acceptance proof himself at the PR head, and FAIL on a mismatch with the owner's ask.

### F3 Final verification for every job, after merge
Repos: ops-controller, ops-hub, personal-planner
Agent: ops-builder
Mode: critical (job states, cross-repo contract)
Size: XL (consider splitting it per repo)
Prompt: Add a new job state `verifying` after merge. A verifier run (project-manager role, extended) runs the acceptance proof on the default branch (and the deployed site when the repo has a deploy). Pass: the job goes `done` with a "Ready to look at" card on the planner (what changed, link, screenshot, how it was checked). Fail: one auto fix job (max 2), then HELPMEE.

### F4 Devops owns MCP health and auth, and MCPs are managed from the hub per lane
Repos: ops-controller, ops-hub, personal-planner, ops-pc-agents
Agent: ops-builder
Mode: critical (flags, contract, a new device loop)
Size: XL (consider splitting into F4a registry + apply and F4b health, `mcp` flag, auth link)
Prompt: (a) Hub MCP registry: on the planner's Connections tab the owner adds an MCP server (name, URL or command, transport, lane or lanes, a `required` switch). The hub stores no secrets. Each device of that lane applies it on its next `opsctl update` or listener tick (`claude mcp add --scope user`, or remove), and reports the result. (b) `opsctl connections` also reports each kit plugin server and each hub-registered server, and tells gated from failing. Context feeds are reported in the same list. (c) Before it starts an agent, the listener checks the required MCP servers. A failing one raises a new `mcp` flag that starts Devops: it restarts or re-adds the server, then retries. (d) A server or feed that needs auth: Devops posts a HELPMEE with a clickable link (the connectors page, or the auth URL when `claude` prints one; else the exact device command) on the Connections tab, plus a push notification. The job resumes when it shows `connected`. PostHog and the context feeds are `required` on the work lane. State the reads per day of each new loop.

### F5 Project manager for every job, not only projects
Repos: ops-controller, ops-hub
Agent: ops-builder
Mode: critical (a new loop + hub query)
Size: L
Prompt: A stuck-job sweep, at most once an hour; its reads per day go in the budget. A job is stuck when it has a report but no `done`, when it is idle past its estimate, or when the same auto title keeps getting cancelled. The manager settles it (closes, retries, dedupes, starts a fix job) or sends the owner one clear question. It also dedupes the update-notice jobs. Keep job 26666eca's project/subjob links.

### F6 Learn from misses
Repos: ops-controller, personal-planner
Agent: ops-builder
Mode: critical (cross-repo)
Size: M
Prompt: A "Not right" button on a done job opens a fix job linked to the original and tags its cause (spec, build, QA, verify). The agent-improver reads those tags weekly.

### F7 Content and look gate for new sites and pages
Repos: ops-controller (+ personal-planner for the card)
Agent: ops-builder
Mode: critical (agent definitions, handoff template)
Size: L
Owner request, chat 2026-12-21.
Prompt: (a) For any job that makes or redesigns a site or page, the Qualifier writes a `Content checklist:` into the handoff's Context. It lists every section and fact the page must hold, taken from the owner's ask, attachments and sources (for an informational page: who, what, where, when, contact, prices or hours, links, as they apply). (b) The Builder adds an e2e spec that asserts every checklist item is on the page. A check fails on placeholder text (lorem, TODO, "coming soon"), empty sections, broken links or missing images. (c) A look check at 1440 and 390: screenshots scored by a read-only critic (extend ui-qa or reuse ui-forge-critic's rubric) against a "passable" bar: no overlap or overflow, readable contrast and type, the design tokens used consistently, nothing cut off. The result is PASS or FIX with at most six fixes. (d) QA Kevin and the F3 verifier FAIL a page job that has no content checklist proof or look proof.

## Sequencing

F0 now, on the work lane. Then F1 (every later check builds on it), then F2 and F7 (F7 builds on F2's acceptance proof), then F3. F4 and F5 can run in parallel with F2. F6 comes last. F1, F2, F3, F5 and F7 edit agent files, so they wait for the cut jobs of 51c9a391 to land, or rebase on them.

## Open questions (defaults)

- F3 verifies the deployed site when the repo has a deploy, else the default branch.
- "Context feeds pages": the work lane's context sources read through an MCP or feed (`ops-hub/src/routes/feeds.ts`); F0 confirms this and treats them like an MCP connection.
- "Passable" (F7): no layout breaks at 1440 or 390, readable contrast (WCAG AA), design tokens used, no placeholder text.
- F5 closes jobs that clearly finished (report posted) and proposes everything else.
