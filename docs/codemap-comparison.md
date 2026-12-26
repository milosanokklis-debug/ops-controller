# Codebase map comparison

**CodeGraph 1.6.7 is the map the agents use.** Measured on 2026-12-25 with `python3 scripts/codemap_bench.py`; the raw rows
are in [codemap-results.json](codemap-results.json).

The gain is small. No map, graphify and CodeGraph each answered all nine questions correctly, and CodeGraph used 4%
fewer tokens than no map. graphify used 8% more. With one run per question, a gap this size can be chance.

## How it was tested

- Nine questions on three repos at pinned commits: for each repo, who calls X, what breaks if X changes, and how A
  reaches B. The expected answers were checked by hand in the code (`scripts/codemap_questions.json`).
- One headless `claude -p` run per question and arm on `claude-sonnet-5-6`, with the same read-only tools and caps. Only the map
  and one line on how to query it differ.
- Code grades the answer: the listed items must be exactly the expected ones.
- "All tokens" is input, cache writes, cache reads and output. Cache reads are cheap, so the list price is shown too.
  The runs used the Claude subscription; nothing was billed.
- Peak memory is the largest single process while indexing.

## Results

| Arm | Correct | All tokens | Output tokens | List price of the runs | Setup (install + index of all repos) | Peak memory |
| --- | --- | --- | --- | --- | --- | --- |
| No map | 9 of 9 | 345,376 | 9,399 | $0.41 | none | none |
| graphify | 9 of 9 | 374,471 | 8,038 | $0.38 | 1.2 s + 39.8 s | 212 MB |
| CodeGraph | 9 of 9 | 331,116 | 6,541 | $0.33 | 3.5 s + 21.4 s | 952 MB |

Index time and peak memory per repo:

| Repo | Commit | graphify time | graphify memory | CodeGraph time | CodeGraph memory |
| --- | --- | --- | --- | --- | --- |
| ops-hub | 920573c | 7.6 s | 143 MB | 4.6 s | 524 MB |
| ops-controller | a8fba38 | 17.4 s | 212 MB | 7.5 s | 841 MB |
| personal-planner | a4f725f | 14.8 s | 183 MB | 9.3 s | 952 MB |

## Cost and licence (checked 2026-12-25)

| Tool | Licence | Running cost | Measurements |
| --- | --- | --- | --- |
| graphify 0.9.133 | [Apache-2.0](https://github.com/Graphify-Labs/graphify) | $0, runs locally | above |
| CodeGraph 1.6.7 | [MIT](https://github.com/colbymchenry/codegraph) | $0, runs locally; telemetry is on unless `CODEGRAPH_TELEMETRY=0` | above |
| SpannerCG 0.1.19 | [MIT](https://github.com/cloudspannerecosystem/spannercg), but it needs a Spanner database | Cloud Spanner Enterprise: [$1.23 per node-hour](https://cloud.google.com/spanner/pricing) (us-central1), about $898 a month for its 1-node minimum, plus storage. Local Spanner Omni Developer edition: $0 | withheld |

SpannerCG cannot be chosen. The free Omni edition is for
[non-production, non-commercial work](https://docs.cloud.google.com/spanner-omni/editions-overview), and Cloud Spanner costs
money. It did run locally on Omni, but its measurements are withheld:
[section 3.4 of the Omni terms](https://cloud.google.com/terms/spanner-omni-license-terms) forbids publishing benchmark
results without Google's written consent.

## Why CodeGraph

The rule was set before the run: allowed and free first, then most correct answers, then fewest tokens. graphify and
CodeGraph are both free and tie on correct answers; CodeGraph used fewer tokens. It also indexed faster, but needs more
memory while indexing.

## Raw numbers per question

| Question | Arm | Correct | Input | Cache write | Cache read | Output | All tokens | Turns | Seconds |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| hub-callers | No map | yes | 8 | 12013 | 31933 | 831 | 44785 | 5 | 11.7 |
| hub-impact | No map | yes | 6 | 7954 | 24746 | 846 | 33552 | 3 | 8.3 |
| hub-path | No map | yes | 8 | 8609 | 40090 | 1642 | 50349 | 6 | 12.7 |
| controller-callers | No map | yes | 8 | 8483 | 31955 | 1215 | 41661 | 6 | 9.4 |
| controller-impact | No map | yes | 10 | 14912 | 52491 | 2462 | 69875 | 8 | 19.3 |
| controller-path | No map | yes | 4 | 3082 | 15707 | 437 | 19230 | 2 | 4.1 |
| planner-callers | No map | yes | 6 | 7881 | 22303 | 835 | 31025 | 3 | 7.1 |
| planner-impact | No map | yes | 6 | 6059 | 28444 | 699 | 35208 | 3 | 6.0 |
| planner-path | No map | yes | 4 | 3535 | 15720 | 432 | 19691 | 3 | 3.9 |
| hub-callers | graphify | yes | 8 | 6993 | 32930 | 786 | 40717 | 5 | 6.9 |
| hub-impact | graphify | yes | 8 | 8822 | 35233 | 1100 | 45163 | 4 | 9.0 |
| hub-path | graphify | yes | 6 | 5588 | 24816 | 560 | 30970 | 3 | 5.7 |
| controller-callers | graphify | yes | 4 | 5057 | 13281 | 502 | 18844 | 3 | 5.7 |
| controller-impact | graphify | yes | 10 | 14032 | 55447 | 1975 | 71464 | 7 | 15.2 |
| controller-path | graphify | yes | 6 | 6341 | 25297 | 462 | 32106 | 3 | 7.6 |
| planner-callers | graphify | yes | 8 | 7423 | 32996 | 866 | 41293 | 5 | 7.0 |
| planner-impact | graphify | yes | 12 | 9340 | 63699 | 1482 | 74533 | 6 | 12.6 |
| planner-path | graphify | yes | 4 | 3254 | 15818 | 305 | 19381 | 2 | 4.4 |
| hub-callers | CodeGraph | yes | 4 | 4522 | 13257 | 389 | 18172 | 2 | 3.5 |
| hub-impact | CodeGraph | yes | 4 | 3081 | 15773 | 734 | 19592 | 3 | 4.8 |
| hub-path | CodeGraph | yes | 12 | 11791 | 67349 | 1025 | 80177 | 6 | 10.1 |
| controller-callers | CodeGraph | yes | 4 | 4957 | 13273 | 475 | 18709 | 3 | 3.9 |
| controller-impact | CodeGraph | yes | 10 | 13533 | 55469 | 2000 | 71012 | 6 | 15.4 |
| controller-path | CodeGraph | yes | 8 | 5319 | 35339 | 507 | 41173 | 4 | 6.7 |
| planner-callers | CodeGraph | yes | 4 | 4743 | 13276 | 489 | 18512 | 2 | 3.8 |
| planner-impact | CodeGraph | yes | 8 | 5517 | 35682 | 698 | 41905 | 4 | 6.3 |
| planner-path | CodeGraph | yes | 4 | 5825 | 15811 | 224 | 21864 | 2 | 2.7 |
