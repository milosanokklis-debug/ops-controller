Last reviewed: 2026-12-11

## Checklist
- AC-01 met: description says what, who starts it, when (agents/qualifier.md:3).
- AC-02 met: a fixed workflow (steps 0-9, :20-112), one listener run per stage.
- AC-03 met: steps are mostly hub-contract flags. The judgment parts (questions, tier, mode) state results and leave the method open (:40-44, :60-86).
- AC-04 met (owner loop, report only): ask then end the turn (:40-44), qualify then end (:112), PLAN drive go (:121-136).
- AC-05 met: the template is kept identical to docs/handoff-template.md by tests/test_qualifier_handoff.py. The "Required context read" rule is in both :27-28 and opsctl/agents.py _context, with the same wording intent.
- AC-06 partly: about 3.8k tokens (15,196 chars / 4), always loaded. The PLAN-drive (:121-136, 1.5k chars) and work-lane (:97-106, 1.2k chars) parts apply only to some runs. That is small, so they are not split out.
- AC-07 met: static system prompt, per-run text only in the user prompt (opsctl/agents.py prompt()). The model is fixed per session, and a resume keeps it (command(model=...)).
- AC-08 met: :114-119, plus bashOutputMaxChars 12000, a file-read cap of 8000 tokens, and denied reads of transcripts and run logs (opsctl/agents.py QUALIFIER_*, qualifier_deny).
- AC-09 met: qualifier_tier runs Sonnet unless the job looks hard (opsctl/agents.py:149-160, Opus for PLAN and plan jobs). The frontmatter `model: opus` (:4) is overridden by --model.
- AC-10 met: no skills or MCP. The advisor is off (agents.py env, command).
- AC-11 met: a fresh session per stage, with the answers in the prompt (:41-42).
- AC-12 partly: WebSearch and WebFetch (:5) are not used by any step.
- AC-13 partly, then fix job (this one): qualify refuses missing flags (:60-61) but did not check the handoff format (opsctl/jobcli.py _qualify).
- AC-14, AC-15 n/a: no subagents.
- AC-16 met: :13-19.
- AC-17 met: no Edit or Write (:5, tests/test_agents.py). Deny rules for secrets, transcripts and logs. Never push (:26).
- AC-18 met: the owner (or the lane console in AUTO) approves the handoff. The Qualifier changes nothing outward.
- AC-19 partly, then fix job (this one): the template and one Check per step (:45-49, :138-185) were not enforced at store time.
- AC-20 partly: the tests are text-presence checks (tests/test_qualifier_handoff.py). tests/test_handoff_template.py has checker fixtures. There is no behavioural self-test of Qualifier output.
- AC-21 partly: baseline (30 days to 2026-12-11): 192 runs, $89.63 ($0.47/run), 2,392 turns (12.5/run), 16 failures (8.3%), cache reads 63.3M against writes 5.61M (11:1), output 1.47M.
- AC-22 met: one step example in the template (:168-170).
- AC-23 partly: failure rate 8.3%. Template compliance and owner rejects are not measured yet.

## Ideas
- Unproven: drop WebSearch and WebFetch from tools (AC-12), if no qualify run needs web docs. First check which runs used them.
- Unproven: a small self-test set (5-10 real past jobs, graded by handoff_check plus a rubric) to measure the Qualifier's output (AC-20).
- Unproven: frontmatter `model: opus` misleads, because the runtime picks it. tests/test_agents.py requires a model there, so leave it.

## Sources (links)
- mattpocock to-tickets: slices that are complete, verifiable and sized for one fresh context. This fits the "Check:" per step. https://github.com/mattpocock/skills/blob/main/skills/engineering/to-tickets/SKILL.md
- mattpocock tdd: failing test first. https://github.com/mattpocock/skills/blob/main/skills/engineering/tdd/SKILL.md
- pstack multi-phase plan: tests alone are not enough, add live and perf checks. Skip the plan for 1-2 file tasks. https://github.com/backnotprop/pstack/blob/main/skills/poteto-mode/playbooks/multi-phase-plan.md
- Karpathy LLM wiki: an index first, a lint pass over the documents. https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f
- Anthropic evals: code-based checks for format, 20-50 real tasks, pass^k. https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents
- Claude Code costs: thinking is billed as output. Effort is a cheaper lever than a model switch. https://code.claude.com/docs/en/costs

## Token ideas
- Output is 1.47M tokens of about 70M in total, and probably the largest cost share under Opus pricing. Try a lower effort on Sonnet-tier runs and measure cost_usd and rejects before keeping it (https://code.claude.com/docs/en/costs). Unproven.
- The prompt is already small (about 3.8k tokens). Moving PLAN-drive or work-lane text on demand saves under 1k cached tokens a turn. Not worth the risk.

## Owner decisions not changed
- None looked wrong. Ask then end the turn, BigBossSteven answering first in AUTO, and the PLAN-drive go were left as they are.

## Next time
- Check the AC-13 and AC-19 fix's after_fix (failure_rate baseline 8.3%, cost_usd $89.63 per 30 days).
- Find out what the 16 failures were, if the hub exposes a cause.
