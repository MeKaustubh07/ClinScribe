# ADR 0012: Numeric topics get a table of the thresholds in use

**Status:** accepted (week 5), with the result stated: it fixed what it was built to fix and did not improve the drafts' match to the real trial.

## Context

On 30 comparison trials, 93% of the real trial's thresholds were used by some trial the search was allowed to see, and 48% were in the passages handed to the drafter. Two cheaper fixes were tried without a model on 40 other trials. Adding the trial's indication to the query changed nothing. Doubling the passages per topic from 8 to 16 raised coverage from 0.41 to 0.52 at twice the reading cost. A ranked list of the most relevant passages is the wrong shape for this: it repeats the commonest threshold and leaves out the others.

## Decision

1. For each checklist topic that carries a number, one database query over the stored facts returns the thresholds in use for each measurement, separately for inclusion and exclusion, with the number of trial **families** using each and the shortest passage that states it.
2. The five most used per measurement are kept, and only those used by at least two families. Sister trials share text, errors included; counting them once is the point.
3. The same filters as the search apply: phase, indication, and the leakage guards. The trial being drafted and its family cannot appear.
4. Each row's passage joins the evidence for the topic, so it is cited and checked like any other. The table is a guide to passages; the prompt forbids citing the table or taking a number from it that the cited passage does not state.
5. The instruction for the table is part of the user prompt for numeric topics only. The system prompt and every other topic's prompt are byte for byte unchanged, so they are answered from the cache and the experiment changes one thing.

## Consequences

- Coverage on the 30 comparison trials rose from 48% to 77% of the real thresholds.
- Threshold recall did not move (+0.01 and +0.00, within noise). Shown the right threshold among five, the drafter picks it about four times in ten; which threshold a trial uses is a design decision the description rarely states.
- Every threshold in a draft is now one its evidence states. The gate passes more claims and flags fewer.
- About 100 more passages are read per draft.
- The table is kept because it is what the reviewer needs to see, and the review screen should show it directly: the options with their counts, not only the one the drafter picked.
- Units are shown as stored (creatinine in µmol/L) while the cited passage may use another; the gate compares after conversion, so this is cosmetic.
