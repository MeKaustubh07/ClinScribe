# ClinScribe

ClinScribe drafts the eligibility-criteria section of a clinical trial protocol from precedent public trials. Every criterion it proposes is tied to the exact passage that supports it, checked by a verification gate, and reviewed by a person before it counts as approved.

> **Not for clinical use.** This is an engineering portfolio project built on public data. Its output has not been reviewed by qualified clinical staff and must not be used to design or run a real trial.

## Status

**Weeks 1 to 4 of 7 complete, week 5 nearly so: the reference library, the search layer, the drafting workflow, the verification gate, and a comparison of the workflow against the same model used alone.** Review screen, audit trail and deployment follow.

| | |
|---|---|
| Trials stored | 1,324 of 1,324 reported by the registry |
| Criteria ("passages") | 24,056 |
| Numeric facts extracted | 5,176 |
| Hybrid search with reranker, exact recall in the top 10 | 0.42 (0.37 without; ceiling 0.91) |
| Deliberate errors caught by the gate's code checks | changed number 100% (99% removed, 1% flagged), reversed comparison 99.9% flagged, no false alarms on 1,000 untouched criteria |
| Criteria traceable to a source: workflow / model alone | 100% / 0% |
| Real trial's thresholds reproduced: workflow / model alone | 0.33 / 0.36 (large model, 30 trials) |
| Real trial's thresholds among the cited options shown to the reviewer | 77% (model alone: none are cited) |
| Tests | 286 |

**What the comparison showed.** On 30 held-out trials the workflow did not reproduce more of the real trial's thresholds than the same model alone, and the model alone almost never used a threshold that no trial uses. The cause was traced to the search, which showed the drafter only half the thresholds; a table of the thresholds in use raised that to 77% and the drafts still did not get closer, because which threshold a trial uses is a design decision that precedent does not settle. What the workflow adds is that every line points to a source, the reviewer sees the precedent options with how many trial families used each, and a disagreement between draft and source is shown with both versions and decided by a person, on the record. The gate was found enforcing a typing error in a source trial; it no longer does. All of it is in the evaluation report.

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
