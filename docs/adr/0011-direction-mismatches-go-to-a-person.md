# ADR 0011: A threshold that runs the opposite way to its source goes to a person

**Status:** accepted (week 5). Supersedes one row of [ADR 0010](0010-verification-gate.md): a direction mismatch is no longer removed by code.

## Context

The gate removed any claim whose threshold differed from its cited passage, and the workflow then asked the drafter to try again "exactly as in the passage". In the three-way comparison this did harm. Two sister trials in the registry define uncontrolled hypertension as "diastolic blood pressure at 110 mmHg or below", an obvious typing error for "or above". The large model corrected it. The gate removed the corrected claim, the retry copied the error, and the copy passed as supported in 11 of 30 drafts.

The gate was right that draft and source disagree. It was wrong to act as if it knew which one was at fault. A model does flip comparisons; registry text does contain errors. Code can detect the disagreement and nothing more.

## Decision

1. **A direction mismatch is flagged, not removed.** When a claim's threshold has the same measurement and the same number as a threshold in its cited passage but the opposite direction, the facts check returns "flag". The claim stays in the draft with the verdict **uncertain**. A different number, or a strict comparison where the source has a non-strict one, is still a definite error and is still removed.
2. **Both versions are kept with the claim:** what the draft says, what the source says, the passage ID, and the passage's words as they were when checked.
3. **Nothing lifts it to supported.** Not the second model, not a retry. No retry is triggered, because the claim was not removed.
4. **A person decides, and the decision is a record of its own.** `claim_review` holds one row per decision: what was decided (accept the draft's wording, accept the source's, edit, reject), whose error it was (source, model, neither, undetermined), the two texts, the final wording, the reviewer and a note. The table is append-only, enforced by a database trigger; a change of mind is a new row. The claim's row and its gate verdict are never changed by a review.
5. **A claim with a direction mismatch and another definite error is still removed,** with the mismatch on its record.
6. **A number the source states but code could not read there is "could not check", not "wrong".** If the claim's number is written in the cited passage and no threshold with that number was read from the passage, the claim is not failed on it. This was added after replaying the change on the real drafts: in 11 of 12 cases the model had also spelt out "systolic blood pressure" where the source says only "systolic", and that unread threshold was being counted as a second, definite error.

## Consequences

- A flipped comparison made by the model now reaches the reviewer as a flagged line with both versions, instead of being deleted. On 1,000 criteria with one deliberate error each, flipped comparisons went from 691 of 692 removed to 698 of 699 flagged; one still passes unnoticed, as before. Nothing gets through that did not before, but the reviewer has more lines to look at.
- Source errors and drafting errors can be counted separately once decisions exist (`review_summary`), which the earlier design could not do: it recorded every disagreement as the drafter's fault.
- The record preserves the source wording at the time of the decision, so a later correction of the registry record does not make the decision unreadable.
- The review screen (week 6) is the intended way to enter decisions. Until then there are two commands, `clinscribe mismatches` and `clinscribe review-claim`.
- Replayed on the 30 comparison drafts: the corrected claim is kept as uncertain with both versions in all 12 drafts where it occurred; the source's erroneous wording is passed as supported in none (11 before).
- The cost of rule 6: on 1,000 criteria with a deliberately changed number, 857 of 865 are removed and 8 flagged, against 860 and 5 before. None passes unnoticed.
- Not covered: the hash chain over review events (R-050) is week 6 work; the append-only rule is already in place. No review decisions have been recorded yet.
