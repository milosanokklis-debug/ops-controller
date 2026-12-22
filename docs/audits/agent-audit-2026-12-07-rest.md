# Agent audit 2026-12-07: the 31 targets the cycle did not reach

Audit cycle 26274e6f stopped after 10 of 41 targets ("an update is pending"). This report covers the other 31, with
the agent-audit checks (simplification, logic, features, code review, security, usage cost). Hub job 4accbaf1.

Metrics are static, measured on main before the change: lines or words of a prompt or skill, rules that disagree,
failing cases reproduced by a test, unpinned or unfenced paths. The builder cannot read the hub's `/admin/usage`, so
there are no live cost numbers here; follow-up F8 names the stats to read. Every fix has a test written first
(`tests/test_agents.py` `AuditRestAgentFixes`, `tests/test_kit_code_audit.py`, `tests/test_kit_core_audit.py`,
`tests/test_kit_design_audit.py`). The 10 targets already done were not audited or changed.

## Outcomes

- `agents/project-qualifier.md`: fixed — logic: drifted from qualifier.md and docs/handoff-template.md: its template had no `Budget:` line and its critical list had no "new or changed loop, poll, cron or hub DB query", so a project section job adding a hub query could be qualified light with no budget line; metric: template lines that differ from docs/handoff-template.md, budget rules missing; baseline: 1 line, 1 rule; after: 0, 0 (now pinned by tests). The 134 lines it shares with qualifier.md are follow-up F1.
- `agents/project-scribe.md`: nothing — checked: only the trigger is an instruction, everything else is data; put-doc on the read version with one retry on a 409; read-only on GitHub; secrets rule present; 33 lines, sonnet, no preloaded skills.
- `agents/qa-kevin.md`: nothing — checked: the injection rule covers the PR, diff, test results and context files; QA_DENY in opsctl/agents.py blocks push, merge, approve, ready and edit; budget check 5 is numbered and a FAIL cause; the verdict is pinned to the head sha. Its text has no secrets-read line, but SECRET_DENY is applied to every session, so nothing to fix.
- `agents/qualifier.md`: nothing — checked: template identical to docs/handoff-template.md (pinned), mode triggers incl. the budget rule, sizing, PLAN drive, the data fence; the duplication with project-qualifier.md is F1.
- `agents/ui-builder.md`: fixed — logic: the Devops hand-back said "light mode, merge" with no QA Kevin route (builder.md has it), so a QA-required job would try to merge instead of `opsctl job qa-request`; cost: the first action loaded emil-design-eng (674 lines, 3865 words) on every job while its own Design skills section says only for an interaction or animation; metric: hand-back paths without the QA route, kit skill lines a headless run loads on a job with no motion; baseline: 1, 674; after: 0, 0 (the `skills:` line, which only an interactive session preloads, keeps it). The 84 lines it shares with builder.md are follow-up F2.
- `agents/ui-forge-assets.md`: nothing — checked: clean room (no web tools, never reads refs/), the generation budget (six per round, 13 after the pick) matches references/assets.md, the manifest and asset-check loop.
- `agents/ui-forge-builder.md`: nothing — checked: clean room, failing tests read-only, gates loop, shadcn and React skills conditional; emil-design-eng always loaded is justified by its motion role (cost noted in F4).
- `agents/ui-forge-critic.md`: fixed — logic: step 1 read the round's shots first while step 5 said to read the picked frames before the shots; metric: read-order rules that contradict; baseline: 1; after: 0.
- `agents/ui-forge-director.md`: nothing — checked: the only role with web and browser tools; reference text is data; never accepts banners, signs in or submits forms; writes only DESIGN.md and the work folder.
- `agents/ui-forge-fx.md`: nothing — checked: clean room, 4.5:1 text contrast, reduced-motion still frame, pause off-screen and hidden, gates.
- `agents/ui-forge.md`: fixed — logic: the Devops hand-back said "finish as your mode says" with no QA Kevin route; metric: hand-back paths without the QA route; baseline: 1; after: 0.
- `plugins/kit-code`: fixed — review: (1) scripts/tdd-check.py's lock check diffed `<red>..HEAD`, so an uncommitted edit to a locked test passed `ok` (dev-loop step 4 runs it before the green commit); (2) scripts/usage-report.py with `--file` naming a missing file printed "no usage recorded yet" and exited 0 (now an error, exit 1; no caller in the repo passes `--file`); logic: (3) agents/verifier.md said it is always spawned with worktree isolation and may `git checkout --detach`, but the hub builders and the kit build skill spawn it without isolation and give it a worktree path; metric: failing cases reproduced by tests/test_kit_code_audit.py; baseline: 3; after: 0.
- `plugins/kit-code/skills/caveman-report`: nothing — checked: 25 lines, report labels unchanged, Apache-2.0 and MIT attribution kept (LICENSE, LICENSE-MIT, NOTICE).
- `plugins/kit-code/skills/code-graph`: nothing — checked: offline only (`GRAPHIFY_BACKEND=none`), no hook or CLAUDE.md installs, graphify-out/ kept out of git.
- `plugins/kit-code/skills/code-principles`: nothing — checked: 65 lines, the single source; the kit-code agents point to it instead of repeating it.
- `plugins/kit-code/skills/dev-loop`: nothing — checked: the script paths, the tdd-check contract (its uncommitted-edit gap is fixed in plugins/kit-code), the REPORT adapter table against the hub agents.
- `plugins/kit-code/skills/ponytail`: nothing — checked: 41 lines, defers the rules to code-principles, license kept.
- `plugins/kit-code/skills/ponytail-review`: follow-up — cost: its "4. Output" section (33 of 107 lines) is a user-facing format that simplicity-reviewer overrides with its 20-line REPORT format, yet it is preloaded on every simplicity review; metric: preloaded lines the simplicity-reviewer cannot use; baseline: 33 of 107; why: splitting a skill shared by users and a subagent is a design call (F3).
- `plugins/kit-core`: fixed — review: scripts/automerge.py sent `allow_auto_merge` and `delete_branch_on_merge` with `gh api -f`, which makes them strings where the repos API takes booleans; now `-F` (typed); metric: settings sent with the wrong JSON type; baseline: 2; after: 0 (tests/test_kit_core_audit.py, fake gh). scripts/orchestrator-guard.py (1666 lines, no test in tests/ runs it) has write-check and crash gaps that are follow-up F9.
- `plugins/kit-core/skills/build`: nothing — checked: the verifier and reviewer isolation rules (nested: none, with a path), the review and verdict gates at HEAD; 267 lines.
- `plugins/kit-core/skills/checkin`: nothing — checked: manual only (`disable-model-invocation`), read-only, never messages supervisors.
- `plugins/kit-core/skills/find-skills`: nothing — checked: upstream Vercel text with its LICENSE, manual only; it installs a third-party skill (`-g -y`) only when the user asks.
- `plugins/kit-core/skills/supervise`: nothing — checked: the verifier isolation rules match build and the verifier agent (after the kit-code fix); 186 lines.
- `plugins/kit-core/skills/talkdown`: nothing — checked: manual only, the marker stops auto-answers, hand-back reads the open questions.
- `plugins/kit-design`: fixed — logic: README called the design-auditor "haiku-model", its frontmatter (and ui-builder) say sonnet; metric: README model claims that differ from the agent frontmatter; baseline: 1; after: 0.
- `plugins/kit-design/skills/emil-design-eng`: follow-up — cost: 674 lines (3865 words) loaded in full by ui-forge-builder and ui-forge-fx on every run, and its "Initial Response" block is written for an interactive user; metric: always-loaded lines per role run; baseline: 674; why: upstream text, a trimmed agent digest is larger than this PR (F4).
- `plugins/kit-design/skills/shadcn`: follow-up — security: SKILL.md runs `npx shadcn@latest info --json` when it loads and pre-approves `npx shadcn@latest *`, unpinned, while .mcp.json pins shadcn@4.23.0, and designer preloads it on every run; metric: unpinned package runs at skill load; baseline: 1 (120 `shadcn@latest` references in the skill); why: upstream text across about 10 files, and pinning against upstream updates is a design call (F5).
- `plugins/kit-design/skills/ui-references`: nothing — checked: 30 lines, licence and reduced-motion rules, WebFetch only when needed.
- `plugins/kit-stack`: follow-up — cost: hooks/register.tsx starts a 10 s ticker at session start that runs `agent-kit.sh status --all --json` whether or not the pane is open; metric: status runs per day per open session; baseline: 8640; why: pausing it needs the plugin API's pane open and close events, not checked here (F6).
- `skills/ui-change`: nothing — checked: 89 lines, the rubric, shots and health checks match ui-builder; the one-fix-round rule matches.
- `skills/ui-forge`: follow-up — feature: SKILL.md lists `similar.mjs` as a gate that passes before the critic scores, but no agent runs it; metric: agents that run similar.mjs; baseline: 0 of 6; why: its exit 3 means human review, and who reviews (an owner question or the critic) is a design call (F7). `node --check` passes on all 7 .mjs tools.

## Proposed follow-up jobs

- **F1: One qualifier prompt for job and project jobs**
  Target: agents/qualifier.md, agents/project-qualifier.md
  Why: 134 of 162 lines are the same text; this audit found them drifted (Budget line, budget trigger). Generate one from the other or move the shared part into one file, with a test that they cannot drift again.
  Size: M. Mode: critical (agent definitions).
  Done: PR #219 (`scripts/gen_qualifiers.py` renders both files from one template; `tests/test_qualifier_generated.py`).
- **F2: Shared hub-builder sections**
  Target: agents/builder.md, agents/ui-builder.md, agents/ui-forge.md
  Why: the hand-back, QA Kevin, hub adapter and critical-mode text is copied (84 lines shared by builder and ui-builder) and drifted (the QA route fixed here). A shared skill or a drift test.
  Size: M. Mode: critical.
  Done: PR #217 (agents/shared/hub-builder.md, scripts/sync-agent-sections.py and a drift test).
- **F3: ponytail-review output for subagents**
  Target: plugins/kit-code/skills/ponytail-review
  Why: 33 of 107 preloaded lines are a format the simplicity-reviewer overrides.
  Size: S. Mode: light.
  Done: PR #221 (the format moved to `output-format.md`).
- **F4: emil-design-eng digest for agent roles**
  Target: plugins/kit-design/skills/emil-design-eng
  Why: 674 lines loaded in full by two roles on every run; a short digest for agents, upstream text kept with its LICENSE.
  Size: M. Mode: light.
  Done: PR #223 (`emil-design-eng-digest`, preloaded by ui-forge-builder and ui-forge-fx).
- **F5: Pin shadcn in the vendored skill**
  Target: plugins/kit-design/skills/shadcn
  Why: an unpinned `npx shadcn@latest` runs at every skill load and is pre-approved; pin to the MCP's version or drop the load-time command, and record the upstream sync rule.
  Size: S. Mode: critical (supply chain).
  Done: PR #227 (the skill uses the MCP's pin; `tests/test_shadcn_pin.py`).
- **F6: kit-stack polls only while the pane is open**
  Target: plugins/kit-stack/hooks/register.tsx
  Why: 8640 `agent-kit.sh status` runs per day per open session, also with the pane closed.
  Size: S. Mode: light.
  Done: PR #225 (the ticker starts with the pane and stops when it closes).
- **F7: Run the similarity gate**
  Target: skills/ui-forge, agents/ui-forge.md
  Why: `similar.mjs` is a listed gate that no agent runs; decide who handles its exit 3 and wire it into the pipeline.
  Size: S. Mode: critical (agent definitions).
  Done: PR #229 (`gates.sh` runs it; `agents/ui-forge.md` handles exit 3).
- **F8: Live cost check of the audited agents**
  Target: agents/ui-builder.md, agents/ui-forge.md, agents/qa-kevin.md, agents/qualifier.md
  Why: this audit had no run stats. Read `GET /admin/usage?by=agent` for cost_usd and num_turns per run and the cache read to cache write ratio, and compare ui-builder before and after the emil-design-eng change.
  Done: see agent-cost-2026-12-08.md
  Size: S. Mode: light.
- **F9: Harden orchestrator-guard.py, with tests**
  Target: plugins/kit-core/scripts/orchestrator-guard.py
  Why: no test in tests/ runs the guard (0 of 1666 lines pinned). Run here against the hook's stdin JSON, an
  orchestrator's `echo hi >&out.txt`, `gsed -i s/a/b/ f` and `bash -c "echo x > f"` are allowed (the docstring says
  Bash that writes files is denied), and a command with about 1500 `{a,b}` groups crashes it with RecursionError
  (exit 1, non-blocking), which also skips the secret-file check for that call. Traced statically, not run: heredoc
  and pipe-to-shell bodies are not scanned for writes or pushes; `$SHELL -c` skips the push recursion; abbreviated
  long options (`--mirr`, `--delet`) and glob refspecs pass the push check; `.env*` globs miss the secret check;
  deny() reasons are printed to stdout on exit 2, where Claude Code does not read them. Failing closed on a crash
  for every tool is a design call. Each fix needs a stdin-JSON regression test, and no rule may be loosened.
  Size: L. Mode: critical (guards).
