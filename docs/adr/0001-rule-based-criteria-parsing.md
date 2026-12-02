# ADR 0001: Parse eligibility criteria with rules, not a language model

**Status:** accepted (week 1)

## Context
Each registry record holds its eligibility criteria as one block of marked-up text. It must be split into individual criteria that can be retrieved, cited and checked.

## Decision
Use a deterministic, rule-based parser (`ingestion/criteria_parser.py`).

## Why
- The same input always yields the same passages and the same IDs. Citations, the gold set and cached embeddings all depend on stable IDs.
- It is free, instant and unit-testable.
- Measured on the 1,323 heart-failure Phase 2/3 records: 95.9% parse with both headings found and no fallback.

## Alternatives rejected
- **Language-model parsing by default.** Output varies between runs and model versions, so IDs would drift; it also costs money on every re-parse.
- **Whole-text chunks.** A citation to "the eligibility section of trial X" cannot be checked claim by claim.

## Consequences
- About 4% of records are written as prose or lack headings. They are split by sentence and their passages are marked `low_confidence`.
- New formatting oddities are handled by adding a test case and a rule.
