# Chapter 4 — Retrieval, part 2: fusion, reranking, filters and leakage

## The problem this part solves

Chapter 3 produced two ranked lists, one from keyword search and one from dense search. This chapter turns them into a single short list that is good enough to hand to the drafting model, and makes sure the list cannot contain the answer being tested.

## Concepts from first principles

### Why scores cannot simply be added

A BM25 score might be 17.3. A cosine similarity might be 0.82. They are on different scales, and the scales change from query to query. Adding them, or even normalising and then adding, needs tuning and is fragile.

### Reciprocal Rank Fusion (RRF)

RRF ignores scores and uses only **rank positions**. For each passage:

```
RRF score = Σ over lists of  1 / (k + rank in that list)
```

where `rank` starts at 1 and `k` is a constant, conventionally 60. A passage missing from a list contributes nothing for that list.

Worked example with `k = 60`:

| Passage | Keyword rank | Dense rank | RRF score |
|---|---|---|---|
| A | 1 | 30 | 1/61 + 1/90 = 0.0275 |
| B | 5 | 4 | 1/65 + 1/64 = 0.0310 |
| C | not found | 1 | 1/61 = 0.0164 |

B wins because both methods agree it is fairly good. That is the idea: agreement between independent methods is stronger evidence than a high rank in one. The constant `k` damps the advantage of the very top ranks, so one list cannot dominate.

RRF needs no training data and almost no tuning, which is why it is the standard first choice for hybrid search.

### Bi-encoders and cross-encoders

The embedding model of chapter 3 is a **bi-encoder**: it encodes the query and the passage separately. This is fast, because passage vectors are computed once in advance. But the model never sees the query and passage together, so it cannot reason about how they relate.

A **cross-encoder** takes the query and one passage *together* as a single input and outputs a relevance score. It can attend to the exact wording of both: that the query asks for an upper bound and the passage gives a lower one, for example. It is far more accurate and far slower, because nothing can be precomputed: one model call per query–passage pair.

### Two-stage retrieval

Combine them. Stage one (hybrid search plus RRF) cheaply reduces 23,000 passages to about 50 candidates, aiming for high **recall**. Stage two (a cross-encoder **reranker**) scores those 50 carefully and keeps the best 8–12, aiming for high **precision**. The reranker cannot rescue a passage that stage one missed, so stage-one recall is the ceiling.

### Metadata filtering

A filter restricts the search by structured fields before ranking: condition, phase, intervention type, date. Filters are exact, unlike similarity. **Pre-filtering** applies the filter inside the search (always correct with exact search). **Post-filtering** searches first and discards afterwards, which can leave too few results.

### Leakage

Leakage is when information about the answer reaches the system during a test. The test score is then inflated and meaningless. It is the most common way that retrieval evaluations are wrong.

## How ClinScribe implements it

1. **Candidate generation.** Top 50 from the keyword leg and top 50 from the dense leg, per facet query, with filters applied inside both SQL queries.
2. **Fusion.** RRF with `k = 60`, implemented in about fifteen lines of Python with unit tests on hand-computed examples like the table above.
3. **De-duplication.** Near-identical passages from different trials ("Pregnant or breastfeeding women") are grouped. One representative is kept and the group size is recorded as `support_count`: how many precedent trials use this criterion. The reviewer sees this number.
4. **Reranking.** The top 50 fused candidates go to a cross-encoder. It is a small open model run locally (`Xenova/ms-marco-MiniLM-L-6-v2`), behind a `Reranker` interface so another can be swapped in. No managed rerank model is offered in the project's cloud region (ADR 0005). Measured in week 3: exact recall@10 rose from 0.37 to 0.40 and on-topic top-10 lists from 87% to 97%, at about a second per search (ADR 0008).
5. **Score floor and refusal.** If fewer than a set number of passages clear a minimum reranker score for a facet, the facet is marked "no precedent found" instead of being drafted from weak evidence.

### Filters used

- `phase` overlaps the synopsis phase (a Phase 2 synopsis can use Phase 2 and Phase 2/3 precedents).
- `intervention_type` (drug, device, behavioural) where the synopsis states it.
- `is_target_indication`: the trial lists heart failure or cardiomyopathy as a condition. Measured on the live data, the registry's condition search returns 1,323 trials but only 1,117 actually name heart failure or cardiomyopathy as a condition. The rest are, for example, atrial fibrillation trials that merely mention it.

### Three leakage guards

| Guard | What it removes | Why |
|---|---|---|
| **Leave-one-out** | The target trial itself | Otherwise the system copies the held-out answer |
| **Family exclusion** | Trials from the same sponsor testing the same intervention | Sister trials reuse criteria almost word for word. On the live data, 152 trials share at least half of their criteria verbatim with another trial |
| **Time cut-off** | Trials first posted after the target trial started | A real author could not have seen the future. Reported as a separate, stricter setting |

All three are parameters of the retrieval call (`exclude_nct_ids`, `exclude_family_ids`, `posted_before`), so they are enforced in one place and recorded in the run registry. Results are reported both with and without family exclusion, because the difference between the two numbers is itself a finding: it shows how much of the apparent quality comes from near-copies.

## Trade-offs and rejected alternatives

| Choice | Why | What was rejected |
|---|---|---|
| RRF | No tuning, no labels needed, robust | Weighted score sum (needs normalisation and a tuned weight), a learned fusion model (needs training data the project does not have) |
| Rerank top 50 | Cost and latency grow linearly with candidates; 50 is a common knee | Rerank everything (slow, costly), no reranker (measured in the week 3 ablation) |
| A small local reranker on the CPU | No managed rerank model in the region; a small cross-encoder needs no GPU | A GPU endpoint for a large reranker (costs more than the rest of the system); reading 100 candidates (not distinguishably better at 10, about 70% slower) |
| Report with and without family exclusion | Honest about near-duplicates | Reporting only the flattering number |

The reranker is added in week 3 *after* the week 2 baseline exists, so its contribution is measured, not assumed. If it does not move recall@10 or context precision, the report says so.

## What can go wrong

- **A filter that is too strict** returns nothing for rare designs. The workflow relaxes filters in a fixed order (intervention type first, then phase) and records that it did.
- **Reranker latency.** One call scores up to 50 pairs; with several facets that is several calls. Facets are reranked concurrently.
- **Family detection is imperfect.** Sponsor names vary ("Acme Pharma Inc." versus "Acme Pharmaceuticals"). Family IDs are built from a normalised sponsor name plus normalised intervention names, and the test set families are checked by hand.
- **Model memory.** The language model may have read famous trials during its training. Leave-one-out cannot remove that. The mitigation is that every claim must cite a retrieved passage and pass verification; a memorised criterion with no retrieved support is rejected. The evaluation also reports a slice of trials registered after the model's training cut-off.

## Questions an interviewer is likely to ask

1. *Write the RRF formula. Why rank and not score? What does `k` do?*
2. *Bi-encoder versus cross-encoder: why not use the cross-encoder for everything?*
3. *What did the reranker buy you, in numbers? What did it cost in latency and money?*
4. *How do you prevent leakage? Is splitting by trial enough?* (No: sister trials. Hence families.)
5. *Pre-filter or post-filter? What breaks with an ANN index and a selective filter?*
6. *The model may have memorised famous landmark trials. How do you know your numbers are not just recall from training data?*
7. *What is `support_count` and why show it to the reviewer?*
