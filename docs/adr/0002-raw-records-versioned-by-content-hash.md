# ADR 0002: Keep raw records untouched, versioned by content hash

**Status:** accepted (week 1)

## Context
Registry records are edited over time. Evaluation results must stay reproducible, and a citation must always resolve to the text that was actually cited.

## Decision
Store every record exactly as received in `raw_study`, keyed by trial ID and the SHA-256 of its canonical JSON. Derive `trial`, `passage` and `passage_fact` from it. A changed record becomes a new row; nothing is overwritten. Passages of older versions are kept and marked not current.

## Why
- An unchanged hash means "skip", which makes ingestion idempotent.
- Parsers will improve; derived tables can be rebuilt without fetching again.
- A passage is identified by its readable ID plus the raw version's hash, so its text can never change underneath a citation.

## Alternatives rejected
- **Store only parsed fields.** Any parser bug would be permanent.
- **Overwrite on update.** Old results could not be reproduced.

## Consequences
- Storage grows with each version (about 3 MB for the whole current corpus, so this is not a concern).
- Canonical serialisation must never drift; a test pins an expected hash value.
