# Calibration labels: does the cited text support the criterion? (version 1)

These labels are the ruler for the automatic checks. Each item is one drafted eligibility criterion (the claim, marked inclusion or exclusion) and the passage or passages it cites. The gate's verdicts and the second model's judgements are later compared with these labels.

Judge only what the text says. Do not use medical knowledge to fill gaps, and do not judge whether the criterion is sensible.

Ask: would the claim admit or exclude the same patients as what the passages say?

| Label | When |
|---|---|
| `supported` | The passages state this condition. Rewording, reordering, and leaving out *other* conditions the passage also lists are fine. Numbers, comparisons and units match (a correct unit conversion counts as matching). The kind matches. |
| `partially_supported` | The main condition is in the passages, but the claim adds, drops or changes a detail that changes who qualifies: a time window, a named drug or test, a qualifier ("symptomatic", "at screening", "may be" for "is"), or it merges passages into something none of them says. |
| `unsupported` | The passages do not say this. They are about something else, or the claim's main condition is not there. |
| `contradicted` | The passages say something incompatible: a different number, a reversed comparison ("<" for ">"), a unit that changes the value, or the opposite kind (the same condition cited from an exclusion passage but written as an inclusion, or the reverse). |

Rules for hard cases:

- **Several passages cited.** The claim is supported if the passages together state it. If the passages disagree on a threshold and the claim picks one of them, that is `supported`.
- **"≤ 40" against "< 40".** Different comparisons: `contradicted`.
- **A claim narrower than the passage** (the passage lists five conditions, the claim takes one): `supported`.
- **A claim broader than the passage** (adds an alternative the passage does not have): `partially_supported`.
- **Kind.** "Pregnant women" as an exclusion, cited from an exclusion passage: `supported`. "Negative pregnancy test required" as an inclusion, cited from "pregnant women are excluded": `partially_supported` (related, not the same statement). The identical sentence with the kind flipped: `contradicted`.
- **Unsure between two.** Choose the lower one (less support) and say why in the note.

## Where the 100 pairs come from

- 67 are real: criteria from four drafts written by the small drafting model (one example trial and three library trials, each drafted with that trial and its family removed from the search). All criteria the gate flagged or removed are included, plus a random sample of those it passed, so the set has more doubtful cases than a draft normally would.
- 33 are made by damaging a real criterion in one known way and citing the original (a changed number, a reversed comparison, a swapped unit, a flipped kind) or by citing a different criterion. Their correct label is known by construction. They guarantee enough negative examples, without which an agreement score means little.

The labeller is not told which pairs are which.

## How this batch is labelled

A first answer is filled in for each pair and is visible to the reviewer, who checks every pair and changes what they disagree with. Seeing a first answer tends to raise agreement compared with labelling blind, and the first answers come from a language model of the same family as the one being measured. Both facts are stated wherever results from these labels are reported.
