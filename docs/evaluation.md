# Everyday Indian law retrieval evaluation

Local Linux amd64 · 30 December 2026 · No external model calls

[56 questions](../backend/tests/everyday.tsv) · [Evaluator](../backend/tests/evaluate_local.py) · [First baseline](benchmarks/retrieval-baseline.json) · [First revised run](benchmarks/retrieval-after.json) · [Three additional pairs](benchmarks/retrieval-repeats.json)

## What counts as a match

Each supported question has one reference checked against the local SQL corpus by Act, section number and heading. Examples include driving licences (Motor Vehicles Act, section 3), mischief (BNS, section 324) and identity theft (Information Technology Act, section 66C). Consult the [Motor Vehicles Act](https://www.indiacode.nic.in/bitstream/123456789/8309/1/motor_vehicles_act.pdf), [BNS](https://www.indiacode.nic.in/bitstream/123456789/20062/1/a2023-45.pdf) and [India Code](https://www.indiacode.nic.in/) for the official texts. These are topic anchors in a local snapshot. They do not determine liability, effective dates, all remedies or the governing law in a particular case.

Rows 1–46 have a target. The last ten name absent Acts, including child labour, gratuity, rent regulation and maternity benefits. An absent statute does not rule out related coverage elsewhere. Questions were written with the corpus in mind. No independent lawyer reviewed them. The vehicle damage question explicitly targets mischief. [Title regressions](../backend/tests/test_regression.py) use a separate prompt about compensation.

## Protocol

Run from the repository root in Ubuntu with the recovered databases running and the development image available.

```bash
docker compose run -T --no-deps --entrypoint python -e HF_HUB_OFFLINE=1 -e PYTHONPATH=/app backend -B tests/evaluate_local.py --baseline
docker compose run -T --no-deps --entrypoint python -e HF_HUB_OFFLINE=1 -e PYTHONPATH=/app backend -B tests/evaluate_local.py
```

Each invocation loads the cached models with two CPU threads, warms one query and uses the original question for dense and sparse search without routing or category hints. Each branch requests 20 candidates. The baseline formats the first 10 fused passages. The distinct-section variant considers up to 20 fused passages to fill 10 unique section slots. Scores at five use the first five of this run. The interactive path requests five sections with smaller prefetch lists, and may use rewritten terms, filters and follow-up tools.

The ranks array follows dataset order, with zero for misses. Recall at k is the share with the target at rank 1 through k. Precision at five divides the number of target hits by 230 fixed slots. Its ceiling is 20% with one label. Other relevant results are unjudged. MRR averages reciprocal ranks through ten with zero for misses. Time includes embedding, Qdrant and formatting, excluding model startup, Gemini, SQL tools and browser delivery.

| First pass | Original | Revised |
|---|---:|---:|
| Recall@5 | 42/46 (91.30%) | 42/46 (91.30%) |
| Recall@10 | 44/46 (95.65%) | 44/46 (95.65%) |
| Precision@5 | 18.26% | 18.26% |
| MRR@10 | 0.8504 | 0.8378 |
| Median / p95 | 12.17 / 14.08 ms | 15.25 / 20.17 ms |

Three additional runs per configuration used the order original, revised, revised, original, original, revised. All six retained the same recall. MRR ranged from 0.8378 to 0.8396 for the original and 0.8396 to 0.8504 for the revision. Across all eight passes, medians ranged from 12.16 to 20.69 ms. The host was shared. These data show no clear speed or ranking gain. The revised search addresses duplicate chunks. The unit suite tests that behavior directly.

In the first pair both methods missed the assault definition and electronic evidence targets at ten. The reporting and online fraud questions reached ten but missed five. These are candidates for independently assessed synonym and query routing studies. Do not retune on this set and present it as a held-out result.

## Answer boundaries

The baseline has no missing-statute guard. The agent with the guard issued the coverage message for all ten named examples before calling the router. No supported example triggered it. These are in-sample checks of a small name list, not estimates of open-world unsupported-answer accuracy. Mixed, abbreviated, unnamed and newly enacted laws can evade the check. Update the list when the corpus changes.

A mocked router tests greeting bypass, fallback terms and empty category retry. A real in-memory LangGraph with a deterministic model tests same-thread continuity and thread separation. The isolated stack tests PostgreSQL checkpoint writes and deletion. The UI fixture cites Contract Act sections 10 and 73 as research examples. Generated citation correctness, hallucination rate, live multi-turn reasoning, response latency and expert legal accuracy remain unmeasured.

## Runtime measurements

The [runtime benchmark](benchmarks/runtime.json) compares development Vite and reloadable FastAPI with static Caddy and a single API worker. Both used isolated database copies, the same cached models, six prompts repeated ten times and a two-CPU ceiling per application container. Mean combined idle memory fell from 1,146.9 to 950.4 MiB. Cache state, startup and host load affect these measurements. The 60-search timing protocol differs from the question set above.

## Historical evaluation tools

The separate three-Act experiment in [architecture](architecture.md) uses a legacy local Qdrant index and generated files. Its optional Python tools require additional packages such as datasets, pandas and Ragas. The optional DashScope clients read DASHSCOPE_API_KEY and DASHSCOPE_BASE_URL from the environment. These tools may contact external services and are outside the offline protocol. Generated data and provider configuration are excluded from publication.
