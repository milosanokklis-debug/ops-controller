Last reviewed: 2026-12-11

## Checklist
- AC-01 met: description says who starts him and when (agents/qa-kevin.md:3).
- AC-02 met: one agent, fixed six checks then one verdict (agents/qa-kevin.md:18-57); no subagents.
- AC-03 met: checks state results, not keystrokes (agents/qa-kevin.md:18-39).
- AC-04 met: ends after `opsctl job qa`, ends on a moved head (agents/qa-kevin.md:53-57). Infra-no path to BigBossSteven is owner loop (see below).
- AC-05 partly: check 4 handoff (agents/qa-kevin.md:30) missing from the FAIL list (:42-43); fix job sent 2026-12-11. Model set in both frontmatter (:4) and opsctl/agents.py:27, kept in step by tests/test_qa_kevin_agent.py.
- AC-06 met: definition 5008 chars; required context capped 30000/file, 120000 total (opsctl/agents.py:491-510).
- AC-07 met: system prompt fixed; per-run PR, results, context and handoff go in the user prompt (opsctl/agents.py:513-524,609-614); model fixed opus. Cache read:write 8.1:1.
- AC-08 partly: whole diff in one `gh pr diff` call (agents/qa-kevin.md:19) under the default Bash output cap (only the Qualifier has a cap set, opsctl/agents.py:265,295); fix job sent 2026-12-11.
- AC-09 met for now: Opus for a security gate; no seeded-defect eval exists to test Sonnet (see Ideas).
- AC-10 partly: Skill tool unused (agents/qa-kevin.md:5); MCP is semgrep only (tests/test_mcp_roles.py:46). Fix job sent 2026-12-11.
- AC-11 met: one short pass, about 11 turns a run.
- AC-12 partly: same Skill tool as AC-10.
- AC-13 met: `opsctl job qa` refusals say what to do (opsctl/jobcli.py:1007-1021).
- AC-14, AC-15 not applicable: no subagents.
- AC-16 met: data rule (agents/qa-kevin.md:12-16); data blocks in the prompt (opsctl/agents.py:513-520); injection test (tests/test_qa_kevin_agent.py EVIL).
- AC-17 met: QA_DENY and secret deny (opsctl/agents.py:67-68,297), no Edit. Write is not limited to the findings file (see Ideas).
- AC-18 met: he is the merge gate and never merges (agents/qa-kevin.md:56-57).
- AC-19 met: fixed findings format and verdict command (agents/qa-kevin.md:44-47).
- AC-20 not met: tests check the definition text, not his verdicts; no seeded-defect self-test.
- AC-21 partly: stats baseline 2026-12-11, 30 days: 73 runs, $45.07 ($0.62/run), 787 turns, 33.7M tokens, 0 failures. No after_fix yet.
- AC-22 met: no examples.
- AC-23 partly: 0 failures in 73 runs, but missed defects are not measured.

## Ideas
- Unproven: seeded-defect eval set (20-50 PRs with planted secrets, injections, auth gaps, missing tests, handoff drift), run 3 times per change, report pass^k and false positives. Then try Sonnet against Opus on it (anthropic evals post; CR-Bench).
- Unproven: deny Write inside the job worktree so he can write only the findings file (opsctl/agents.py:67-68).
- Unproven: findings list skipped or cut files explicitly and say "no PASS" on incomplete coverage, as gstack's INCOMPLETE status does; per-file reads keep a whole-PR pass for cross-file flows (SWR-Bench).
- Unproven: confidence filter as in gstack (drop low-confidence blockers, one root cause one finding) to cut false FAILs.

## Sources (links)
- https://github.com/mattpocock/skills/blob/main/skills/engineering/code-review/SKILL.md: Spec axis flags missing requirements and unrequested scope, quoting the spec line; per file/hunk findings.
- https://github.com/garrytan/gstack/blob/main/review/SKILL.md: CRITICAL vs INFORMATIONAL, never downgrade a verified bug; `path:line` format; reads diff vs base and callers.
- https://github.com/backnotprop/pstack/blob/main/skills/interrogate/SKILL.md: a finding needs a run that shows it; no style findings.
- https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents: start with 20-50 tasks from real failures, several trials, pass^k for gates.
- https://arxiv.org/html/2603.11078v1: CR-Bench, review agents have low precision; track false positives with recall.
- https://github.com/anthropics/claude-code-security-review: official security review action, Opus default, changed files only.
- https://code.claude.com/docs/en/settings: BASH_MAX_OUTPUT_LENGTH, the Bash output cap.
- https://raw.githubusercontent.com/garrytan/gstack/main/review/SKILL.md: base-coverage check, INCOMPLETE instead of pass, confidence 7+ for blockers, "NO FINDINGS > false blockers".
- https://www.qodo.ai/blog/which-llm-should-review-your-code/: vendor table, Opus F1 56.8 vs Sonnet 54.9 at $1.00 vs $0.73/PR; directional only.
- https://alphaxiv.org/abs/2509.01494: SWR-Bench, hunk-only review misses whole-PR issues.
- https://huggingface.co/papers/2608.09290.md: OpenCodeReview silently drops files over 80% of the context; record skipped files.
- No reference source covers diff truncation or a dedicated security gate (gstack cut its /cso skill).

## Token ideas
- 2026-12-11: $0.62 and 10.8 turns a run, 462k tokens a run, 405k of them cache reads (read:write 8.1:1); output 6.7k a run. Caching is healthy. Only cut found: drop Skill (about 880 tokens of skill list a run).
- Keep Opus until a seeded eval shows Sonnet matches on high-severity issues.

## Owner decisions not changed
- Infra overrun path: `--infra-agree no` asks BigBossSteven to check, approve from the task, find a cheaper fix or HELPMEE (agents/qa-kevin.md:48-52): owner decision, not changed.

## Next time
- Check after_fix of the three 2026-12-11 fixes (handoff FAIL rule, per-file diff, Skill removal) on num_turns and cost_usd.
- Look for QA FAIL rate and later-found defects if the hub starts recording them (AC-23).
