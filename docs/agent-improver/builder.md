Last reviewed: 2026-12-11

## Checklist
- AC-01 met: builder.md:3 says what it does, who starts it, "Never asks the owner".
- AC-02 met: one agent on a fixed dev-loop, optional subagents only in critical mode (builder.md:108-112).
- AC-03 partly: long step lists for things the model does well (builder.md:23-63, 108-133).
- AC-04 owner-loop only, not fixed: questions go to BigBossSteven (builder.md:53-56).
- AC-05 partly: CI wait is `gh run watch --exit-status` at :36 but `gh pr checks --watch` at :59; hub-adapter (:65-76) restates dev-loop's REPORT table (plugins/kit-code/skills/dev-loop/SKILL.md:27).
- AC-06 partly: 12.5k-char definition plus 15.7k chars of three skills loaded every run (builder.md:9-12).
- AC-07 met: fixed definition, per-job facts come in the listener prompt; model fixed per job (opsctl/agents.py:167-174).
- AC-08 partly: no Bash/Read caps for ops-builder; only the Qualifier is capped (opsctl/agents.py:295,342-344).
- AC-09 met: tier per job (sonnet default, opus by Qualifier); reviewers Sonnet, verifier Opus (builder.md:110,121).
- AC-10 partly: semgrep and context7 MCP in tools (builder.md:4) but never named in the body; `skills:` line does not load headless (:11-12).
- AC-11 met: progress log and a push per step for resume (builder.md:31-34).
- AC-12 partly: WebSearch, WebFetch, SendMessage, ToolSearch listed and unused in the body (builder.md:4).
- AC-13 not met: `gh run watch --exit-status` with no run id fails headless (builder.md:36; self-test gh 2.46.0).
- AC-14 met: reviewers get diff, acceptance list, must-NOTs, check-diff output (builder.md:110-112).
- AC-15 met: runner/Explore keep long output out of context (builder.md:142-144).
- AC-16 met: builder.md:17-21.
- AC-17 met: deny rules for secrets and merge in critical/QA (opsctl/agents.py:298-305); builder.md:147-149.
- AC-18 met: critical gate and QA Kevin merge through `opsctl job done` (builder.md:92-133).
- AC-19 met: test first per step, a Check per step from the handoff template.
- AC-20 partly: text tests pin contract strings (tests/test_builders.py); no self-test with known defects for ops-builder.
- AC-21 partly: usage stats and baselines on findings; no `after_fix` yet.
- AC-22 met: no examples.
- AC-23 partly: failure rate 14/329 = 4.3% (30 days to 2026-12-11); no self-test pass rate.

## Ideas
- Drop unused tools (WebSearch, SendMessage, semgrep, context7) from builder.md:4 so fewer MCP servers start: unproven, needs a count of their use in run logs.
- Hub adapter duplicates dev-loop's REPORT table: unproven saving, shared block also used by ui-builder and ui-forge.

## Sources (links)
- Claude Code output limits: Bash default 30,000 chars, `bashOutputMaxChars` wins over `BASH_MAX_OUTPUT_LENGTH`, overflow saved to a file; Read default 25,000 tokens: https://code.claude.com/docs/en/tools-reference.md#output-limits , https://code.claude.com/docs/en/env-vars.md
- gstack waits on CI with one blocking watcher, "never your own poll loop", and reads `gh run view <id> --log-failed` on failure: https://github.com/garrytan/gstack/blob/main/land-and-deploy/SKILL.md
- pstack babysit: `pr checks <pr> --watch`, "Only the diff's own failures get a commit": https://github.com/backnotprop/pstack/blob/main/skills/poteto-mode/playbooks/babysit.md
- gh pr checks `--watch --fail-fast --interval`: https://cli.github.com/manual/gh_pr_checks
- mattpocock/skills: nothing on CI waits or output caps: https://github.com/mattpocock/skills

## Token ideas
- 30-day baseline: 329 runs, $728.52 ($2.21/run), 1.203B tokens (3.66M/run), 38.2 turns/run, cache read:write 52:1 (caching works).
- Bash 15k chars / Read 10k tokens caps (finding builder:cost:builder-output-caps): ~62.7M cache-read tokens from over-cap results.

## Owner decisions not changed
- Builder questions go to BigBossSteven, not the owner (builder.md:53-56): owner decision, not changed.

## Next time
- Check `after_fix` of builder:cost:builder-output-caps (tokens/run vs 3.66M) and builder:checklist:AC-13 (failure_rate vs 4.3%).
- ui-builder.md:66 and ui-forge.md:134 have the same `gh run watch` line: their own audits.
- Check whether non-TTY `gh pr checks --watch` reprints its table each interval (output size).
