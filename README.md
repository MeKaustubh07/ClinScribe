# ClinScribe

ClinScribe drafts the eligibility-criteria section of a clinical trial protocol from precedent public trials. Every criterion it proposes is tied to the exact passage that supports it, checked by a verification gate, and reviewed by a person before it counts as approved.

> **Not for clinical use.** This is an engineering portfolio project built on public data. Its output has not been reviewed by qualified clinical staff and must not be used to design or run a real trial.

## Status

Planning. The project brief is in [`docs/PROJECT_BRIEF.md`](docs/PROJECT_BRIEF.md). The implementation plan and the build follow.

## What it will show

- Hybrid retrieval (keyword and semantic search, fused and reranked) over ClinicalTrials.gov records.
- A mostly deterministic drafting workflow that cites a source passage for every claim.
- A three-way verification gate: supported, uncertain (sent to a reviewer) or unsupported (rejected).
- A review screen with an append-only audit trail.
- A published evaluation: unsupported-claim rate, citation precision, completeness, cost and latency.
- A red-team suite and a CI gate that blocks regressions.
