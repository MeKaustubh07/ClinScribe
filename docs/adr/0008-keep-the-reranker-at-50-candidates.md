# ADR 0008: Keep the local reranker, reading 50 candidates

**Status:** accepted (week 3), decided by measurement. To be re-checked with human labels in week 5.

## Context
The plan added a reranker in week 3 only after the week 2 baseline existed, so that its contribution would be measured and not assumed. A reranker is a cross-encoder: it reads the query and one candidate passage together and returns a relevance score. It is more accurate than the first stage and much slower.

No managed rerank model is offered in the project's cloud region (ADR 0005), so the reranker is a small open model run locally: `Xenova/ms-marco-MiniLM-L-6-v2` (about 80 MB, no GPU).

It was measured on the same 200 development trials and 1,171 reference facts as the baseline, with the target trial and its family removed from the index.

## Result

| Configuration | Concept@10 | Exact@10 | Exact@50 | Median / p95 latency per search |
|---|---|---|---|---|
| Hybrid, no reranker | 0.867 | 0.369 | 0.629 | 41 / 52 ms |
| Reranker reads 50 candidates | 0.965 | 0.402 | 0.629 | 1,228 / 2,919 ms |
| Reranker reads 100 candidates | 0.969 | 0.417 | 0.649 | 2,072 / 5,235 ms |

Paired differences (an interval that excludes zero is a real difference):

| Comparison | Exact@10 | Exact@50 |
|---|---|---|
| 50 candidates minus no reranker | +0.034 [+0.004, +0.062] | 0 (same 50 passages, re-ordered) |
| 100 candidates minus no reranker | +0.049 [+0.018, +0.077] | +0.020 [+0.001, +0.038] |
| 100 minus 50 candidates | +0.015 [−0.001, +0.032] | +0.020 [+0.001, +0.038] |

Latency was measured on a laptop running on battery with other programs open. Treat it as an upper estimate; the ratio between rows is the reliable part.

## Decision
Keep the reranker. It reads the top 50 fused candidates by default. The pool size is a setting recorded with every run.

## Why
- The gain at 10 is real, and the top 10 is what the drafting model is actually shown.
- The reranker does its main job well: the share of searches whose top 10 is on the right topic rises from 87% to 97%.
- Reading 100 candidates instead of 50 is not distinguishably better at 10 and takes about 70% longer.

## What it did not do
It did not close the gap to the ceiling (0.90). Exact recall asks for a precedent with the *same threshold* the real trial chose, but the query does not contain that threshold, so no relevance model can know which of several on-topic passages ("LVEF ≤ 35%", "LVEF ≤ 40%", "LVEF < 45%") is the wanted one. Closing this gap is not a ranking problem. The drafting workflow addresses it differently: it shows the model the range of thresholds precedents use, with the number of trials behind each (`support_count`).

## Consequences
- A search takes about a second on a laptop instead of 40 ms. A draft makes one search per topic, so topics are searched concurrently, and the evaluation runner caches results.
- The reranker needs about 80 MB of model files and runs inside the application process. This is acceptable for the planned container size and will be checked at deployment.
- The measurement uses automatic labels on numeric criteria only. A larger reranker (`BAAI/bge-reranker-base`) is a candidate if human labels in week 5 show ranking is still the weak point.
