# ClinScribe

ClinScribe drafts the eligibility-criteria section of a clinical trial protocol from precedent public trials. Every criterion it proposes is tied to the exact passage that supports it, checked by a verification gate, and reviewed by a person before it counts as approved.

> **Not for clinical use.** This is an engineering portfolio project built on public data. Its output has not been reviewed by qualified clinical staff and must not be used to design or run a real trial.

## Status

**Weeks 1 to 3 of 7 complete, week 4 in progress: the reference library, the search layer, the drafting workflow, and the code half of the verification gate.** The repository fetches every heart-failure Phase 2/3 trial from ClinicalTrials.gov, splits each into individual criteria, and searches them by keyword and by meaning, with guards against test leakage. Drafting, verification, review and the full evaluation follow.

| | |
|---|---|
| Trials stored | 1,323 of 1,323 reported by the registry |
| Criteria ("passages") | 24,025 |
| Numeric facts extracted | 5,189 |
| Hybrid search, exact recall in the top 10 / top 50 | 0.37 / 0.63 (ceiling 0.90) |
| Tests | 274 |

The recall figures use automatic labels on numeric criteria only. Details, comparisons and limits are in the [evaluation report](docs/reports/evaluation.md).

## Run it

Needs Docker, and [uv](https://docs.astral.sh/uv/) for Python.

```bash
make setup      # install dependencies
make db         # start PostgreSQL in Docker
make migrate    # create the tables
make ingest     # fetch and parse the trials (two requests, under a minute)
make embed      # compute embeddings with a small local model (several minutes, no account needed)
make baseline   # measure retrieval and record the runs
uv run clinscribe stats
make test
```

## Documents

- [`docs/PROJECT_BRIEF.md`](docs/PROJECT_BRIEF.md): what is being built and how it will be judged.
- [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md): layout, data model, weekly milestones, evaluation design, deployment.
- [`docs/guide/`](docs/guide/README.md): a chapter-by-chapter explanation of every part of the system.
- [`docs/requirements.md`](docs/requirements.md) and [`docs/rtm.md`](docs/rtm.md): numbered requirements, and the matrix linking each to its code and tests.
- [`docs/adr/`](docs/adr/): one page per design decision.
- [`docs/threat-model.md`](docs/threat-model.md): what can go wrong and what is done about it (draft).

## What it will show

- Hybrid retrieval (keyword and semantic search, fused and reranked) over ClinicalTrials.gov records.
- A mostly deterministic drafting workflow that cites a source passage for every claim.
- A three-way verification gate: supported, uncertain (sent to a reviewer) or unsupported (rejected).
- A review screen with an append-only audit trail.
- A published evaluation: unsupported-claim rate, citation precision, completeness, cost and latency.
- A red-team suite and a CI gate that blocks regressions.

## Data source

Trial records come from [ClinicalTrials.gov](https://clinicaltrials.gov), a service of the US National Library of Medicine. Records are stored unmodified; the splitting into criteria and the extracted facts are this project's own derivations. The registry's data timestamp for any reported result is given in the evaluation report. No trial data or protocol documents are committed to this repository.

## Licence

Apache-2.0. See [`LICENSE`](LICENSE).
