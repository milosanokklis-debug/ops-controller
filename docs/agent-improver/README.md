# Agent Improver notes

One file per agent, `<agent name>.md` (the name of its `agents/<name>.md`). The `agent-improver` auditor reads a
target's file before it reviews the agent and builds on it. It never writes here itself: a notes update goes out
through a spawn-fix job (folded into the review's fix job, or a separate Sonnet light notes job).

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
