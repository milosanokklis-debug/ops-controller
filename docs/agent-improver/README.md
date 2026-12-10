# Agent Improver notes

One file per agent, `<agent name>.md` (the name of its `agents/<name>.md`). The `agent-improver` auditor reads a
target's file before it reviews the agent and builds on it. It never writes here itself: a notes update goes out
in a handoff for the owner's approval (`opsctl job spawn-fix --owner-approval`), folded into the review's first
handoff or as a separate Sonnet light notes job.

Every improvement goes to the owner the same way: a PLAN-drive job in awaiting_approval (hub v3.61) whose handoff
says `Why:`, `Benefit:` (for a goal in `docs/agent-checklist.md`) and `Proof:`. Nothing builds until the owner
approves it; a rejected or cancelled one frees its finding. There is no limit per agent: the improver ranks the
handoffs by expected benefit. It models agents on the checklist's reference sources first.

Format:

```
Last reviewed: YYYY-MM-DD

## Checklist
AC-nn: met | partly | not met, with file:line evidence (docs/agent-checklist.md)

## Ideas
## Sources (links)
## Token ideas
## Owner decisions not changed
## Next time
```

The listener reads `Last reviewed:`: on or after the agent file's last commit date, the next run is a short check.
