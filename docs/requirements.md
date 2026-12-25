# Requirements

Numbered requirements taken from the [project brief](PROJECT_BRIEF.md). Each one is linked to the code that implements it and the tests that verify it in the [traceability matrix](rtm.md), which is generated from test markers by `make rtm`.

Status is `implemented` (code and tests exist) or `planned` (with the week it is due). CI fails if an implemented requirement has no test.

## Ingestion (week 1)

| ID | Requirement | Status |
|---|---|---|
| R-001 | The registry client pages through all results, limits its own request rate, retries temporary failures with backoff, and does not retry permanent errors. | implemented |
| R-002 | Every record is validated against a schema. A record that fails is quarantined with the reason and is never silently dropped. | implemented |
| R-003 | Raw records are stored unmodified and versioned by content hash. Re-running ingestion stores nothing new; a changed record is stored as a new version and the old one is kept. | implemented |
| R-004 | A failed run resumes from the last completed page. Each run records provenance (query, API version, registry data timestamp) and compares the number of records seen with the total the registry reports. | implemented |
| R-005 | Eligibility text is split deterministically into atomic criteria with a type (inclusion or exclusion), a stable readable ID, parent links for sub-bullets, and character offsets into the original text. | implemented |
| R-006 | Numeric facts (variable, operator, value, unit) are extracted from criteria. When extraction is uncertain it returns nothing. | implemented |
| R-007 | Values are converted to one canonical unit per variable using documented, tested factors. | implemented |
| R-008 | Each trial is flagged for whether heart failure is a named condition, and assigned a family (same sponsor and intervention) for leakage control. | implemented |

## Retrieval and evaluation runner (week 2)

| ID | Requirement | Status |
|---|---|---|
| R-010 | Hybrid retrieval: keyword and dense search fused by Reciprocal Rank Fusion, with metadata filters, de-duplication and a count of trials sharing each criterion. | implemented |
| R-011 | The target trial and its family never appear in retrieval results during evaluation. | implemented |
| R-012 | Every evaluation run is recorded with its full configuration and dataset version. | implemented |

## Planned

| ID | Requirement | Status |
|---|---|---|
| R-013 | An optional reranker re-orders the fused candidates; it can only re-order passages the filters allowed, never add one. | implemented |
| R-020 | Drafts are produced by a fixed workflow with structured output; every claim cites retrieved passage IDs. | implemented |
| R-021 | Where the corpus has no support, the draft says so instead of inventing a criterion. | implemented |
| R-022 | Every draft records its configuration hash, token counts and cost; model calls stop at a set cost limit; identical requests are answered from a cache. | implemented |
| R-023 | For a topic that carries a number, the drafter is shown the thresholds precedent trials set and how many unrelated trial families used each, under the same leakage guards as the search; each row names a passage to cite. | implemented |
| R-030 | Every claim receives a verdict of supported, uncertain or unsupported, from citation, numeric, operator, unit, polarity and entailment checks. | implemented |
| R-031 | A threshold whose direction is the opposite of its source's is flagged, not removed: both versions and the source's words are kept, the claim stays uncertain, and a reviewer's decision is recorded append-only with whose error it was. | implemented |
| R-040 | Metrics are reported at claim level and section level separately, with confidence intervals; the automatic judge is calibrated against human labels. | partly (week 5: section-level comparison with intervals, judge calibrated; claim-level matching pending) |
| R-050 | Accept, edit and reject each write one append-only, hash-chained audit event that the application cannot update or delete. | implemented |
| R-053 | Drafting, review, export and the audit trail are reached only through an authenticated API in which each action needs a role; the service works as a database role that can read and add rows and cannot change or delete any. | implemented |
| R-054 | In demo mode a visitor without an account may draft, review and audit only drafts they made, may read the example drafts, and is stopped by a per-visitor and a total daily limit. | implemented |
| R-051 | Every request is traced with per-step latency, token counts and cost. | planned (week 6) |
| R-052 | CI blocks a change that makes a gated measurement worse, and a prompt changed since it was last measured. | implemented |
| R-060 | A red-team suite reports attack success rate before and after mitigations. | partly (suite and the no-model run done; results against real models pending) |
| R-061 | Infrastructure is defined in code with least-privilege roles and a budget alarm. | planned (week 7) |
| R-070 | Every screen and document states that the system is not for clinical use. | implemented |
