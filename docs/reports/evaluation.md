# Evaluation report

Results are added week by week. Each section says how to reproduce its numbers.

Trial data: ClinicalTrials.gov (US National Library of Medicine). Registry data timestamp for the numbers below: **2026-12-01T10:00:04**. Records are stored unmodified; the passages and facts are derived by this project's parser. Not for clinical use.

## Week 1 — Corpus and parsing

Reproduce with `make db migrate ingest` and then `uv run clinscribe stats`.

### Coverage

| Measure | Value |
|---|---|
| Trials matching the query (heart failure, interventional, Phase 2 or 3) | 1,323 |
| Stored, compared with the registry's own total | 1,323 of 1,323 |
| Failed validation (quarantined) | 0 |
| Second run on the same data | 0 new, 0 updated, 1,323 unchanged |
| Heart failure or cardiomyopathy is a named condition | 1,119 (84.6%) |
| Protocol document attached | 194 (14.7%) |
| Families containing more than one trial | 94 families, 267 trials |

### Parse quality

| Measure | Value | Target |
|---|---|---|
| Both headings found and no fallback needed | 1,269 (95.9%) | ≥ 95% |
| Trials with at least one inclusion and one exclusion passage | 1,284 (97.1%) | — |
| Passages | 24,025 | — |
| Passages marked low-confidence | 311 (1.3%) | — |

The 54 trials that do not parse cleanly are mostly records with no headings at all, or criteria written as a paragraph. They are kept, with their passages flagged.

### Fact extraction

| Measure | Value |
|---|---|
| Facts extracted | 5,044 |
| Passages with at least one fact | 4,067 (16.9%) |
| Most common variables | LVEF 893, age 859, NYHA class 632, systolic blood pressure 578, eGFR 501, NT-proBNP 299 |

**Precision: not yet formally measured.** The acceptance target is at least 90% correct on 100 hand-checked facts. The sample to check is [`eval/checks/week1_fact_sample.csv`](../../eval/checks/week1_fact_sample.csv), 100 facts chosen by a fixed hash order, with an empty `correct_y_n` column.

An informal read of an earlier 100-fact sample during development found four clear errors, about ten that could not be judged from the visible text, and the rest correct. Three of the four were fixed and now have tests:

| Error found | Cause | Fix |
|---|---|---|
| "urine output ≤ 125 ml/hr" read as heart rate ≤ 125 | "hr" matched the abbreviation HR | Short abbreviations (HR, EF, Hb, K+) are now case-sensitive |
| "NT-pro BNP ≥ 660" also counted as BNP | The space in "pro BNP" | BNP is not matched after "pro" |
| "NYHA II or more" read as class = II | Open-ended wording | "or more / or higher" now gives ≥ |
| "NYHA FC I I and II I" read as class I | Typing error in the source record | Not fixed; left as a known limit |

Recall has not been measured. By design the extractor returns nothing when unsure (see ADR 0003), so recall is expected to be clearly lower than precision.

### Known limits this week

- The registry text is a sponsor-written summary of the protocol's criteria, not the full text.
- Family detection is approximate; test-set families will be checked by hand in week 2.
- 16.9% of passages carry a fact. Most criteria are not numeric ("history of stroke"), so this is not a measure of quality on its own.
