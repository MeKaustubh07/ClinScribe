# ADR 0010: How the verification gate decides

**Status:** accepted (week 4); amended by [ADR 0011](0011-direction-mismatches-go-to-a-person.md): a threshold with the source's number and the opposite direction is flagged for a person, not removed. The code checks are measured. The model check has run on one real draft; its agreement with human labels is still to be measured.

## Context
The first real draft (week 3) showed what a drafting model gets wrong even when told not to: it filed an exclusion passage as an inclusion, repeated itself in different words, and changed thresholds it marked as "adapted". Every criterion cited a real passage, so citation checking alone caught none of this.

## Decision

Each claim is checked in a fixed order and leaves with one of three verdicts.

| Check | Done by | Looks at | Can say |
|---|---|---|---|
| Citation | code | cited IDs are among the passages retrieved for the topic | pass, fail |
| Polarity | code | the claim's kind (inclusion/exclusion) against its citations' | pass, flag |
| Facts | code | every threshold on a known variable: variable, comparison, value, unit (after conversion) | pass, fail, not checked, not applicable |
| Numbers present | code | every other number in the claim is written in a citation | pass, flag, not applicable |
| Entailment | a second model call | whether the cited text states the claim; sees only the claim and its citations | entails, neutral, contradicts |

| Verdict | When | What happens |
|---|---|---|
| **Unsupported** | citation fails, or a threshold provably differs from the citation (both decided by code) | removed from the draft, kept in the record with the reason |
| **Supported** | every code check passes or does not apply, and the second model says "entails" | shown normally |
| **Uncertain** | anything else | shown with the reasons, for a person to decide |

Further rules:

0. **Only code removes a claim** (changed after calibration; see the end of this record). The second model's "contradicts" makes a claim uncertain and shows its reason.
1. **Code first; the model is not asked when code has already proved an error.** It saves the call, and it means a persuasive second opinion can never overrule a wrong number.
2. **"Fail" is reserved for what code is sure of.** A kind mismatch, a number the citation does not contain, or a threshold the code could not read are flags: they make the claim uncertain, never unsupported.
3. **A claim the drafter declared "adapted" is always uncertain** (unless its citation is invalid). A deliberate change is a judgement about this trial, so a person makes it; it is neither deleted as an error nor waved through.
4. **One repair.** If a topic is left with nothing usable, it is drafted once more, with the failed checks quoted in the prompt. Then the workflow stops. The first attempt's failures stay in the record.
5. **Repeats.** Criteria of the same kind whose embeddings are at least 0.90 similar are treated as one; the later is dropped. The threshold is a first value and has not yet been tuned on real drafts.

## Measured: the code checks on errors made on purpose

1,000 real criteria that carry a threshold, each cited as its own source (supported by construction), then damaged one way at a time. No model call. `uv run clinscribe eval-gate --n 1000 --seed gate-v1-large`.

| Case | Cases | Rejected (definite) | Flagged (to a person) | Passed unnoticed |
|---|---|---|---|---|
| Untouched (a false alarm would be rejected or flagged) | 1,000 | 0 | 0 | 1,000 |
| Number changed | 863 | 858 | 5 | 0 |
| Comparison reversed | 692 | 691 | 0 | 1 |
| Unit swapped, number kept | 103 | 62 | 39 | 2 |
| Kind flipped (inclusion ↔ exclusion) | 1,000 | 0 | 1,000 | 0 |
| Cites a different criterion | 1,000 | 106 | 874 | 20 |

The plan's target was at least 95% of number, comparison and kind errors not shown as supported; the result is 100%, 99.9% and 100%, with no false alarms on untouched text.

Read with care:
- **The 20 "wrong citation" cases that passed are mostly not errors.** The other criterion happened to state the same threshold ("LVEF ≤ 40%" cited to another trial's "LVEF ≤ 40%").
- **This is the easy case for the code.** The claim is the passage's own wording with one edit, so the extractor reads both sides the same way. A drafting model rewords, and rewording is where the extractor may fall silent. That shows up as "not checked", which is measured on real drafts next.
- **Only criteria with a threshold the extractor can read are sampled** (about one in five). For the rest, the code checks have little to say and the verdict rests on the second model.
- Unit swaps are caught less often as a definite error because a nonsensical unit makes the extractor stay silent; those become flags.

## Not done yet
- Entailment against human labels. On the one real draft so far it said "entails" for 29 of 32 claims, "neutral" for 2 and "contradicts" for 1 (see the evaluation report); whether those calls are right needs the calibration labels.
- The false-rejection rate on human-labelled supported pairs (plan target: at most 10%).
- The managed guardrail (grounding and denied topics). It needs a cloud resource created on the account, which the current plan level does not allow from the tools available; it is moved to the deployment week.

## Changed after calibration (week 5)

The first version removed a claim when the second model said "contradicts". The 100 reviewed pairs in `eval/calibration/v1/support_pairs.csv` showed what that did in practice on real drafts:

| What the gate did | Reviewed label | Count |
|---|---|---|
| Removed (second model said "contradicts") | partly supported | 5 of 5 |
| Removed | contradicted | 0 of 5 |

Every removal was a claim with a softened or added detail ("may be required" for "is required"; a named drug where the source says "study drug"). Those are worth flagging, but a reviewer may well accept them with an edit, and deleting them hides the choice. Across all eight claims the model called "contradicts", the reviewer agreed on two.

So the rule is now: only code removes. This is five cases from four drafts, so it is weak evidence for a rate; it is enough to show the direction of the error, and the change is the cautious one, since it moves claims from "deleted" to "shown with a warning".

## The second model's labels (week 5)

The second model now answers entails, partial, neutral or contradicts, after listing the differences it found. Only "entails" allows a supported verdict; the other three make the claim uncertain and show the reason. The revised prompt passes fewer partly supported claims (13% of what it passes, down from 25%) and flags more fully supported ones (35%, up from 3%), measured on the pairs it was written from. The trade-off and a rejected third wording are in the evaluation report.

