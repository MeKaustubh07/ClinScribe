# ADR 0004: Group sister trials into families

**Status:** accepted (week 1); used from week 2

## Context
The brief requires the test set to be split by trial and the target trial to be removed from retrieval. Measured on the corpus, 152 trials share at least half of their criteria word for word with another trial, typically a Phase 2 and Phase 3 trial of the same drug from the same sponsor. Removing only the target trial would leave a near-copy of the answer in the index.

## Decision
Give each trial a `family_id`: a hash of the normalised lead sponsor and the normalised main intervention. Families stay on one side of the development/test split, and the target's whole family is excluded from retrieval. Results are reported with and without family exclusion.

## Why
The difference between the two numbers shows how much apparent quality comes from near-copies.

## Alternatives rejected
- **Trial-level exclusion only.** Leaks through sister trials.
- **Excluding by text similarity.** Circular: it would remove exactly the precedents that make retrieval work.

## Consequences
- Family detection is approximate. Currently 94 families contain more than one trial, covering 267 trials. Sponsor spelling and combination arms cause misses, so families in the test set are checked by hand in week 2.
