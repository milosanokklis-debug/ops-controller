# Agent cost check, 2026-12-08 (follow-up F8)

Source: `GET /admin/usage?by=agent&range=<r>`, read 2026-12-09 03:00 UTC from a hub-lane device. Rows are totals
per agent with a run count, so per-run values are total ÷ runs. Cache ratio = cache_read_tokens ÷
cache_write_tokens. Only aggregates are kept here. The endpoint accepts only `1d`, `7d`, `30d`, `1y`.

| agent | range | runs | cost_usd/run | num_turns/run | cache read:write |
|---|---|---|---|---|---|
| ui-builder | 30d | 31 | 4.06 | 69.1 | 49.8:1 |
| ui-forge | 30d | 7 | 18.50 | 63.9 | 49.0:1 |
| qa-kevin | 30d | 52 | 0.58 | 10.2 | 7.7:1 |
| qualifier | 30d | 169 | 0.47 | 12.3 | 11.2:1 |

Failures in 30d: ui-builder 1, ui-forge 0, qa-kevin 0, qualifier 15. The 7d rows equal the 30d rows for
ui-builder, ui-forge and qa-kevin (all their runs are from the last 7 days); qualifier has 106 runs in 7d.

## Findings

- **ui-builder**: $4.06 and 69 turns per run, cache 49.8:1: the prompt cache works. 30 runs cost $125.
- **ui-forge**: the dearest per run ($18.50, 64 turns, n=7), cache 49.0:1. It is 5 times ui-builder per run. Its role
  agents are separate rows and not in this table.
- **qa-kevin**: $0.58 and 10 turns per run, cache 7.7:1: above 5:1, no broken cache.
- **qualifier**: $0.47 and 12 turns per run, cache 11.2:1: fine. 15 of 169 runs failed (9%), the only
  failure rate worth a look.

No ratio is under 5:1.

## ui-builder before/after

The change is PR #211, merged 2026-12-08T07:48:55Z (the first action no longer loads the 674-line
emil-design-eng skill). The rows have no per-run timestamps and the shortest window is `1d`, which started at
2026-12-08T03:00Z, 4h48m before the merge. So the split is by subtraction, not at the exact merge time:

| side | how | n | cost_usd/run | num_turns/run | cache read:write |
|---|---|---|---|---|---|
| before | 30d minus 1d | 30 | 4.17 | 70.1 | 50.3:1 |
| after (1d window) | 1d | 1 | 0.57 | 41.0 | 18.5:1 |

The 1d side has n=1, too few runs, and its single run may predate the merge. No conclusion: the numbers are given
only. Re-read once there are 3 or more runs after 2026-12-08T07:48Z (a 7d read from 2026-12-16 will do, minus the
runs before).

## Follow-ups

- **F8a: Re-run the ui-builder before/after** once at least 3 runs follow the merge. Size: S. Mode: light.
  Filed: https://github.com/milosanokklis-debug/ops-controller/issues/499
- **F8b: Look at the 15 failed qualifier runs in 30d** (9%). Size: S. Mode: light.
  Filed: https://github.com/milosanokklis-debug/ops-controller/issues/500
- **F8c: ui-forge at $18.50 a run** is the largest per-run cost; check where its turns go (its role agents are
  priced in their own rows). Size: S. Mode: light.
  Filed: https://github.com/milosanokklis-debug/ops-controller/issues/501
