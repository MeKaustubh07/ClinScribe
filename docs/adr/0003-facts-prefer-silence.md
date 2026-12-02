# ADR 0003: The fact extractor returns nothing when unsure

**Status:** accepted (week 1)

## Context
Structured facts such as (LVEF, ≤, 40, %) will drive the deterministic checks of the verification gate in week 4. An extraction error there becomes a wrong verdict.

## Decision
The extractor (`ingestion/facts.py`) emits a fact only when the variable, operator, number and unit all fit. It discards a number whose unit does not belong to the variable, a number with no unit where the unit is needed to interpret it (creatinine, natriuretic peptides, haemoglobin), and values outside a plausible range.

## Why
A missed fact means a claim is reported as "not checked" and falls to the entailment check and the reviewer. A wrong fact would silently approve or reject a claim. The first failure is visible and safe; the second is neither.

## Alternatives rejected
- **Guess the most likely unit.** "Creatinine > 2.5" is almost certainly mg/dL, but "almost certainly" is not good enough for a check whose value is that it is exact.
- **A general units library alone.** Conversions here depend on the molecule (mg/dL to µmol/L differs for creatinine and glucose).

## Consequences
- Recall is deliberately lower than precision. The share of numeric claims that could not be checked is a reported metric from week 4.
- Each conversion factor has a test against a reference value.
