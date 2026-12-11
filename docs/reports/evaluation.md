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

**Precision: 93 of 100 correct (93%), against a target of at least 90%.** The sample is [`eval/checks/week1_fact_sample.csv`](../../eval/checks/week1_fact_sample.csv): 100 facts chosen by a fixed hash order. A fact counts as correct when its variable, comparison, value and unit all match what the sentence says.

How the labels were produced, stated plainly because it limits what the number proves:

1. The project owner labelled all 100 and marked 3 as wrong.
2. The extractor's developer then labelled the same 100 independently and marked 7 as wrong.
3. The two agreed on 94 of 100. Cohen's kappa for that first pass is 0.37, which is low: with so few errors in the sample, a handful of disagreements moves kappa a great deal.
4. The six disagreements were reviewed together. Five were real extractor errors the first pass had missed; one was a correct fact that the labelling page had highlighted misleadingly. The final labels, in the `correct_y_n` column, record 7 errors. The first-pass labels are kept in `first_pass_y_n`.

So the 93% is an adjudicated figure in which the developer's reading weighed heavily. It is not an independent two-annotator result, and neither reader is a clinician.

The seven errors:

| Sentence says | Extracted | Cause |
|---|---|---|
| "equal or less than 40%" | LVEF < 40 | "equal or" not recognised, so <= became < |
| "at or lower than 45%" | LVEF < 45 | "at or" not recognised |
| "Class greater than or equal to II" | NYHA = 2 | The NYHA rule reads symbols but not comparison words |
| "infants <6 months of age" | age < 6 years | Months read as years when the value comes before the word "age" |
| "eGFR<30ml/min, or ALT/AST>120U/L" | eGFR > 120 | A second number borrowed from the next laboratory test |
| "Bone age <= 11 years for boys, and <= 10 years for girls" | age <= 10 years | Bone age is not the patient's age |
| "systolic ... minus diastolic blood pressure ... greater than 60 mm Hg" | diastolic > 60 | The value is pulse pressure |

Four further facts match the wording but are not conditions on the patient (an age that marks a sub-group, an age at diagnosis, the size range of a belt, an age listed as a risk factor). They are counted as correct here because the extraction matches the text. Counted as errors, precision would be 89%. Telling such cases apart needs an understanding of the sentence that rules do not have, and is left to the entailment check in week 4.

All seven have since been fixed, and each sentence is now a test. Across the corpus the fixes removed 42 extracted facts and added 18 (5,046 before, 5,022 after): mostly `<` corrected to `<=`, and ages that were really months, days or bone age no longer extracted. The recorded figure stays at 93%, because it describes the extractor as it was when the sample was drawn.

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

## Week 2 — Retrieval baseline

Reproduce with `make embed baseline`. Every run is stored in the run registry (`eval_run`, `run_config`, `eval_item`) with its configuration hash, corpus version and code version. Runs can be compared with `uv run clinscribe compare-runs A B`.

### What was measured

No human labels exist yet, so this baseline uses **automatic ("silver") labels**: the numeric facts extracted in week 1.

For each of 200 development trials, the trial and its family are removed from the index. Each numeric criterion the trial really used, for example "LVEF ≤ 40% as an inclusion", becomes a reference fact (1,171 in total). For each variable, the system searches with a query that names the variable and describes the trial but does not contain the threshold.

- **Concept recall@K:** a top-K passage is about the same variable.
- **Exact recall@K:** a top-K passage has the same variable, the same inclusion or exclusion kind, the same operator and the same value. In other words, retrieval surfaced a precedent using the very threshold the real trial chose.
- **Ceiling:** the share of reference facts for which any allowed passage in the corpus is an exact match. No retriever can exceed it.

Scores are averaged per trial. Intervals are 95% bootstrap intervals, resampled by trial.

### Results

Embedding model for these runs: `BAAI/bge-small-en-v1.5`, an open model run locally (384 dimensions).

| Run | Method | Concept@10 | Exact@10 | Exact@50 | Median / p95 latency |
|---|---|---|---|---|---|
| 1 | Keyword: Postgres full-text | 0.839 | 0.263 [0.235, 0.291] | 0.499 [0.467, 0.532] | 339 / 988 ms |
| 2 | Keyword: BM25 | 0.803 | 0.319 [0.287, 0.354] | 0.602 [0.570, 0.633] | 13 / 23 ms |
| 3 | Dense (embeddings) | 0.859 | 0.358 [0.325, 0.392] | 0.588 [0.552, 0.622] | 44 / 60 ms |
| 4 | **Hybrid: BM25 + dense, fused** | 0.867 | **0.368** [0.336, 0.401] | **0.628** [0.596, 0.659] | 61 / 82 ms |
| 6 | Hybrid: Postgres + dense, fused | 0.904 | 0.333 [0.303, 0.365] | 0.568 [0.536, 0.601] | 412 / 1,127 ms |
| — | Ceiling | | 0.903 | 0.903 | |

Paired differences on the same 200 trials (an interval that excludes zero is a real difference):

| Comparison | Exact@10 | Exact@50 |
|---|---|---|
| BM25 minus Postgres full-text | +0.056 [+0.024, +0.088] | +0.103 [+0.074, +0.132] |
| Hybrid minus BM25 alone | +0.049 [+0.026, +0.074] | +0.026 [+0.007, +0.047] |
| Hybrid minus dense alone | +0.010 [−0.015, +0.035] | +0.040 [+0.020, +0.061] |
| Dense minus BM25 | +0.040 [+0.008, +0.072] | −0.014 [−0.043, +0.016] |

### What the numbers say

- **BM25 beats Postgres full-text search** on exact recall and is about 25 times faster. The keyword leg is BM25 from here on (ADR 0006).
- **Hybrid is the best at both depths.** It clearly beats BM25 alone. Against dense alone it is clearly better at 50 but not distinguishable at 10.
- **Dense is stronger near the top; BM25 catches up deeper.** Dense beats BM25 at 10, and the two are level at 50. Fusion gets the benefit of both.
- **There is a large gap to the ceiling.** A matching precedent exists for 90% of reference facts, but only 37% are in the top 10 and 63% in the top 50. This is the gap the reranker in week 3 is meant to close, and the number it will be judged against.

### Family exclusion made almost no difference

| Run | Leakage setting | Exact@10 | Exact@50 | Ceiling |
|---|---|---|---|---|
| 4 | Target and its family removed | 0.368 | 0.628 | 0.903 |
| 5 | Target only removed | 0.370 | 0.631 | 0.914 |
| | Paired difference | +0.002 [−0.000, +0.004] | +0.003 [+0.001, +0.006] | |

This is a finding against expectation. Sister trials do share criteria word for word, but on this measure removing them changes almost nothing. The likely reasons are that only 267 of 1,323 trials belong to a multi-trial family, and that numeric thresholds such as "LVEF ≤ 40%" are common across unrelated trials anyway. Family exclusion stays on, because the cost is negligible and the effect may be larger for non-numeric criteria, which this measure cannot see. It will be re-measured with human labels in week 5.

### Limits of this baseline

- **Numeric criteria only.** About 17% of passages carry a fact. Criteria such as "history of stroke" are invisible here.
- **It inherits the fact extractor's errors**, on both the reference side and the retrieved side.
- **Exact match is strict.** A precedent with "LVEF < 40%" does not count for a reference of "LVEF ≤ 40%".
- **Queries are built from a fixed phrase per variable plus the trial's title, conditions and interventions.** The drafting workflow in week 3 will build queries differently, so these numbers are a baseline for the retrieval machinery, not a prediction of end-to-end quality.
- **A small local embedding model was used.** Amazon Titan embeddings will be run as a second configuration for comparison once cloud access is set up.
- **Concept recall is close to saturated** and mostly shows that the query contains the variable's name. Exact recall is the informative measure.

### Pilot labelling: ten trials, 207 rules

The labelled file is [`eval/gold/v1/pilot_sections.csv`](../../eval/gold/v1/pilot_sections.csv), following the [annotation guideline](../../eval/gold/v1/GUIDELINE.md).

**How the labels were produced.** The developer labelled all 207 rules first. The project owner then reviewed every rule individually, in about 37 minutes, with the first labels visible, and changed none. The file records both roles in `first_label_by` and `reviewed_by`. Reviewing with the first labels visible tends to raise agreement compared with labelling blind, so this is a reviewed set, not two independent readings. Neither person is a clinician; the labels concern what the text says.

| Question | Result | What it measures |
|---|---|---|
| Filed under the right heading (inclusion or exclusion) | 206 of 207 (99.5%) | The parser's heading detection |
| Topic guess accepted | 156 of 207 (75.4%) | The rule-based topic guesser |
| Numbers handled correctly | 200 of 207 (96.6%): 6 thresholds missed, 1 extracted wrongly | The fact extractor, on every rule including those with no numbers |
| A single condition | 191 of 207 (92.3%); 16 hold several conditions | How often a rule needs further splitting |
| Heading-like or procedural lines kept as rules | 10 of 207 (4.8%) | Noise the parser lets through |

What this shows:

- **Heading detection is reliable.** The one error is a requirement ("women … will be required to use adequate contraception") that the sponsor listed under exclusion, so the parser followed the record faithfully.
- **The topic guesser is the weakest part: a quarter of its guesses were changed.** Common causes: a keyword that misleads ("adrenal" contains "renal"; "portal hypertension" read as blood pressure), a broad word matching first ("cardiomyopathy" sending structural disease to the diagnosis topic), and gaps in the topic list itself (prohibited medicines, planned surgery and compliance have no home and went to "other"). The drafting workflow in week 3 uses topics to decide what to search for, so this needs improving before then.
- **Missed thresholds are mostly unusual wording:** a decimal comma ("1,73"), "ventricular rate" for heart rate, ">18 years" with no word "age", "at 180 mmHg or above". One was extracted wrongly: "above/equal 18.0 and below/equal 29.9" became BMI ≤ 18.
- **About 1 rule in 13 holds several conditions.** These will need the claim-splitting step planned for week 4 before they can be matched one to one.
- **About 1 line in 20 is not a rule at all** but a heading or a procedural note. They are harmless for search and would inflate the count of "reference criteria" in completeness scoring, so the evaluation should exclude them.

The guideline has since been revised to version 1 with these cases (see its last section). In particular, "Numbers right?" was reworded: "Missed" was easy to misread as "nothing was extracted" when it means "a real threshold was overlooked".

## Week 3 — Topic rules and reranking

### Topic guesser, after the pilot corrections

The 51 corrections from the pilot were used to revise the topic rules (`src/clinscribe/evaluation/facets.py`). Reproduce with `uv run python scripts/score_facets.py`.

| | Agreement with the labelled topic |
|---|---|
| Rules used in the pilot | 156 of 207 (75.4%) |
| Revised rules | 193 of 207 (93.2%) |

**This is not a test result.** The rules were revised by looking at these same 207 criteria, so 93% is how well the rules fit the examples they were written from. The honest estimate comes from the next ten trials, which the rules have not seen; it will be reported here and is expected to be lower.

The 14 remaining disagreements are mostly rows that hold several topics at once ("adrenal insufficiency, SIADH or cirrhosis"), where a first-match rule has no right answer, and distinctions that need the meaning of the sentence (a *planned* operation is not a *recent* event). They are left as they are: adding a rule for each would fit the examples without improving the method.

### Reranker

A reranker reads the query and each candidate passage together and re-orders the fused list. The model is `Xenova/ms-marco-MiniLM-L-6-v2`, an open cross-encoder run locally. Same 200 development trials and reference facts as the week 2 baseline; reproduce with `uv run clinscribe eval-retrieval --rerank --rerank-pool 50`.

| Configuration | Concept@10 | Exact@10 | Exact@50 | Median / p95 latency |
|---|---|---|---|---|
| Hybrid, no reranker | 0.867 | 0.369 [0.337, 0.401] | 0.629 [0.597, 0.660] | 41 / 52 ms |
| **Reranker reads 50 candidates** | 0.965 | **0.402** [0.369, 0.435] | 0.629 [0.597, 0.660] | 1,228 / 2,919 ms |
| Reranker reads 100 candidates | 0.969 | 0.417 [0.385, 0.451] | 0.649 [0.616, 0.679] | 2,072 / 5,235 ms |
| Ceiling | | 0.904 | 0.904 | |

The baseline row differs in the third decimal from the week 2 table because the fact extractor was corrected in between (5,046 facts became 5,022).

| Paired comparison | Exact@10 | Exact@50 |
|---|---|---|
| 50 candidates minus no reranker | +0.034 [+0.004, +0.062] | 0 |
| 100 candidates minus no reranker | +0.049 [+0.018, +0.077] | +0.020 [+0.001, +0.038] |
| 100 minus 50 candidates | +0.015 [−0.001, +0.032] | +0.020 [+0.001, +0.038] |

What this shows:

- **The gain is real and small.** About three to five more reference facts in every hundred have an exact precedent in the top 10.
- **The reranker is good at topic, which is its job.** Top-10 lists that are on the right topic rise from 87% to 97%.
- **It did not close the gap to the ceiling, and the reason is structural.** The query names the variable and describes the trial but does not contain the threshold. Several on-topic passages with different thresholds are equally relevant to it. Choosing among them is not something ranking can do; the drafting step handles it by showing the model the spread of thresholds and how many trials use each.
- **It is expensive in time:** roughly 30 times slower per search at 50 candidates. Latency was measured on a laptop on battery with other programs running, so the absolute figures are an upper estimate.
- **Decision:** keep the reranker at 50 candidates ([ADR 0008](../adr/0008-keep-the-reranker-at-50-candidates.md)). Doubling the pool is not distinguishably better at 10.

Limits: the same as the week 2 baseline (numeric criteria only, automatic labels). One reranker model was tried. With exact@50 fixed by construction at a pool of 50, the comparison at 50 says nothing about that configuration.

## Week 4 — The verification gate (code checks)

How the gate decides is in [ADR 0010](../adr/0010-verification-gate.md). This section reports the part that needs no model.

### Errors made on purpose

A real criterion cited as its own source is supported by construction. Damage it in one known way and the right answer is known without a human label. 1,000 criteria carrying a readable threshold were sampled; reproduce with `uv run clinscribe eval-gate --n 1000 --seed gate-v1-large`.

| Case | Cases | Rejected | Flagged for a person | Passed unnoticed | Not shown as supported |
|---|---|---|---|---|---|
| Untouched | 1,000 | 0 | 0 | 1,000 | (false alarms: 0%) |
| Number changed | 863 | 858 | 5 | 0 | 100% |
| Comparison reversed | 692 | 691 | 0 | 1 | 99.9% |
| Unit swapped | 103 | 62 | 39 | 2 | 98.1% |
| Kind flipped | 1,000 | 0 | 1,000 | 0 | 100% |
| Cites a different criterion | 1,000 | 106 | 874 | 20 | 98.0% |

- **Target met** for the three error types the plan names (number, comparison, kind): at least 95% required.
- **The one reversed comparison that passed** is a sentence with three blood-pressure thresholds, where reversing one produced a threshold another part of the sentence already states. The two unit swaps that passed are similar multi-threshold sentences.
- **The 20 different-criterion cases that passed are mostly correct to pass:** the other criterion states the same threshold.

### What this does not show

- **It is the favourable case.** The damaged claim keeps the source's wording, so both sides are read alike. Real drafts are reworded. The share of numeric claims the code could not check on real drafts is the number that matters, and it is not measured yet.
- **About four criteria in five have no threshold the code can read.** For those the verdict depends on the second-model check, which has been built and tested with a stand-in only.
- **No human labels are involved,** so nothing here measures false rejections of correctly reworded claims.

### The first draft through the whole gate

One example trial (`examples/hfref_phase3.json`), drafted by Claude Haiku 4.5 and checked by the code and by a second Haiku call per claim. One draft is an illustration, not a measurement.

| | Before the gate (week 3) | With the gate |
|---|---|---|
| Criteria in the draft | 43 | 31 |
| Shown as supported | (no verdicts) | 26 |
| Flagged for the reviewer | (none) | 5 |
| Removed, kept on record | (none) | 1 |
| Model calls | 24 | 56 (24 drafting, 32 checking) |
| Cost | $0.063 | $0.118 |
| Time | about 20 s | about 35 s |

The draft is shorter mainly because the prompt now asks for one criterion per topic unless the precedents hold separate conditions.

What the gate did with the 32 claims it judged:

| Check | Pass | Flag | Fail | Nothing to check |
|---|---|---|---|---|
| Citation | 32 | | 0 | |
| Kind (inclusion/exclusion) | 31 | 1 | | |
| Thresholds | 11 | | 0 | 21 |
| Other numbers | 10 | 0 | | 22 |
| Second model | 29 entails | 2 neutral | 1 contradicts | |

- **The removed claim was a real alteration.** The source excludes patients whose signs "prove that chronic heart failure is aggravated and intravenous drug therapy is required". The draft wrote "indicate … may be required", which widens who is excluded, and did not declare the change. No number was involved, so only the second model could catch it.
- **The flipped kind was caught.** "A negative pregnancy test is required", written as an inclusion, cites an exclusion passage. It is flagged, not removed, because it may be a fair restatement.
- **Three flags are the drafter's own declared changes** (for example a diastolic limit it altered), which always go to the reviewer.
- **Two of three claims had no threshold for code to check** (21 of 32). For those the verdict rests on the second model alone, which is why its agreement with human labels is the next thing to measure.
- **Every numeric claim was checkable** after one fix: the draft wrote "18 years of age or older", which the fact extractor could not read. That wording is now handled (44 criteria in the corpus gain an age fact; 22 sampled, all correct), taking the corpus from 5,022 to 5,066 facts. The week 2 and 3 retrieval figures were measured before this change and have not been re-run.

### Found while building it

- Running several first model calls at the same instant crashed the Python interpreter inside the TLS library's certificate check (seen twice; identified from the operating system's crash report). The first connection is now made by one thread alone.
- A draft run in which no model call succeeded (an expired key) was being stored as a refused draft. It is no longer stored.


## Week 5 — Second labelling batch: ten trials the rules had not seen

The labelled file is [`eval/gold/v1/batch2_sections.csv`](../../eval/gold/v1/batch2_sections.csv): 210 criteria from ten trials chosen by a seeded shuffle, none of them in the pilot. Reproduce the topic score with `uv run python scripts/score_facets.py batch2`.

**How the labels were produced.** As in the pilot: first answers were filled in by the developer following guideline version 1, and the project owner reviewed every criterion with those answers visible. The owner changed four answers, all on the "one condition?" question. This is a reviewed set, not two independent readings.

### The honest score for the topic guesser

| Sheet | Rules were tuned on it? | Topic guess matches the label |
|---|---|---|
| Pilot, original rules | no | 156 of 207 (75.4%) |
| Pilot, revised rules | **yes** | 193 of 207 (93.2%) |
| **Batch 2, revised rules** | **no** | **156 of 210 (74.3%)** |

**The revision did not generalise.** On trials it had not seen, the revised guesser is no better than the original was on the pilot. The 93% was fit to the examples, as the week 3 section warned it might be. Leaving out the 16 heading and procedural rows gives 142 of 194 (73.2%).

Where the 54 misses fall:

| Guess → label | Count | What happened |
|---|---|---|
| other → pulmonary | 11 | Mostly one trial of pulmonary hypertension in heart failure, written in abbreviations (mPAP, PVR, PAWP) the rules do not know |
| other → background therapy | 5 | Heart-failure medicines named without the words the rule looks for |
| other → valvular structural | 5 | One trial in patients with Fontan circulation, a congenital condition the rules have no word for |
| recent event → HF diagnosis | 3 | "Hospitalisation" for heart failure read as a cardiovascular event |
| HF diagnosis → other | 3 | Signs of fluid overload mentioning heart failure in passing |
| All other pairs | 27 | One or two each |

Two things follow. First, a keyword list fitted to ten trials mostly learns those ten trials: half the misses come from two trials with their own vocabulary. Second, this does not block the workflow, which does not use the guesser to draft (topics come from the fixed checklist and its search phrases); it is used to pre-fill labelling sheets and, later, to match draft criteria to reference criteria by topic. For that second use 74% is too low, so matching in week 5 will rest on the embedding and the language-model judge, with the rule-based topic as a hint only. The rules are **not** being revised again on this batch, because that would repeat the mistake; the batch stays as the held-out check.

### The other judgements

| Question | Pilot | Batch 2 |
|---|---|---|
| Filed under the right heading | 206 of 207 | 210 of 210 |
| Numbers handled correctly | 200 of 207 (6 missed, 1 wrong) | 204 of 210 (5 missed, 1 wrong) |
| A single condition | 191 of 207 | 188 of 210 (22 hold several) |
| Heading-like or procedural lines | 10 of 207 | 16 of 210 |

- **The five missed thresholds are again unusual spellings**, not unusual ideas: "< or = 35%", "> or = 18 years", "gm/dl", "kg/m*2", and a unit written once for two measurements ("NT-proBNP ≥ 300 or BNP ≥ 100 pg/mL"). Four of the five are now fixed, each with a test ("< or =", "> or =", ">/=", "gm/dl", "kg/m*2"): 55 more criteria gain a threshold (16 sampled, all correct). A sixth gap turned up while writing the threshold score for week 5: "GFR" written without the "e" was not recognised, which 61 criteria use (14 sampled, all correct). Together these take the corpus to 5,189 facts. The fifth is left alone on purpose: borrowing a unit from the next measurement would be a guess.
- **The one "wrong" is debatable**: the text gives a kidney value in mL/min and the extractor reported the standardised unit mL/min/1.73m². The numbers and comparisons are right.
- **About one row in ten holds several conditions** (22 of 210), a little more than in the pilot. The guideline now has a table for this (version 1.1), added because the reviewer found the first answers too lenient.
- **One row in thirteen is not a criterion** (headings and procedural lines), also a little more than in the pilot. These are removed before completeness is scored.

### A page fault during review

Four of the 210 "checked" marks did not save although the reviewer clicked them (two cards had no saved record at all; two had saved answers but no mark). The fault could not be reproduced in a test browser. The four were marked on the reviewer's statement that every card had been checked, and are recorded as such in the page's data. The page now keeps a mark saved from another window instead of dropping it.

## Week 5 — Calibration: the gate and the second model against reviewed labels

The labelled file is [`eval/calibration/v1/support_pairs.csv`](../../eval/calibration/v1/support_pairs.csv), following [its guideline](../../eval/calibration/v1/GUIDELINE.md): 100 pairs of a criterion and the passages it cites, each labelled supported, partly supported, unsupported or contradicted.

**How the labels were produced, and what that limits.** First answers were filled in by the developer and were visible to the project owner, who reviewed every pair and changed none. The first answers came from a language model of the same family as the one being measured. The labels are therefore reviewer-confirmed first answers, not an independent reading, and agreement figures below are likely to flatter the model. They are reported as a first calibration, to be repeated on pairs labelled without a visible first answer before any figure is quoted as the judge's accuracy.

### The 33 pairs altered on purpose

All 33 were labelled as constructed: 27 contradicted (changed number, reversed comparison, swapped unit, flipped kind) and 6 unsupported (wrong citation). The labeller was not told which pairs these were.

### The 67 real pairs: what the gate did, against the label

These come from four drafts by the small model. Every claim the gate flagged or removed is included, and 37 of the 82 it passed, so the rows below are not in the proportions of a normal draft.

| Gate verdict | Supported | Partly supported | Contradicted | Total |
|---|---|---|---|---|
| Supported (shown normally) | 31 | 6 | 0 | 37 |
| Uncertain (shown with a warning) | 9 | 13 | 3 | 25 |
| Unsupported (removed) | 0 | 5 | 0 | 5 |

- **Nothing the reviewer called contradicted was shown as supported.** The three contradicted claims were all ones the drafter had declared as adapted, which always go to the reviewer.
- **About one in six claims shown as supported was only partly supported** (6 of 37). In each the drafter added or dropped a detail: a time anchor, a drug name, a qualifier. Neither the code nor the second model caught these. This is the gate's main weakness.
- **No fully supported claim was removed** (plan target: at most 10%). But 9 of the 40 supported claims were flagged, six of them only because the drafter marked them adapted when it had changed nothing that mattered.
- **All five removals were partly supported, not contradicted.** As a result the rule was changed: only code removes a claim now (ADR 0010).

### The second model alone

| Second model said | Supported | Partly supported | Contradicted |
|---|---|---|---|
| Entails | 38 | 13 | 0 |
| Neutral | 1 | 4 | 1 |
| Contradicts | 0 | 6 | 2 |

Treating "entails" as a claim of support and comparing with "supported" or not: agreement 51 of 65 (78%), Cohen's kappa 0.51, conventionally "moderate". The disagreement is almost all one kind: the model says "entails" for claims that add or soften a detail (13 cases), and says "contradicts" for some of the same kind (6 cases). It separates right from wrong well and handles the middle category poorly.

### What follows

- The second model's prompt needs an explicit instruction to look for added and dropped details, with examples from these pairs, and a "partly" answer of its own. That change will be tested on pairs it has not seen, since these 67 are now tuning data.
- The "adapted" flag is noisy: 6 of 19 adapted claims were fully supported. The drafting prompt should say what counts as a change.
- 65 pairs from four drafts is a small sample; every figure here is a direction, not a rate.

### A revised prompt for the second model, and what it traded

The second model's prompt was rewritten to make it list what the claim adds, drops or changes before choosing a label, and to give it a "partial" answer. Scored with `uv run python scripts/score_judge.py` on the same 100 pairs. **These pairs were used to write the prompt, so this is a fit to tuning data, not a test.**

On the 67 real pairs (the first prompt has a label for 65 of them):

| | First prompt | Revised prompt |
|---|---|---|
| Claims it passed as supported | 51 | 30 |
| ...of which only partly supported | 13 (25%) | 4 (13%) |
| Fully supported claims it flagged | 1 of 39 (3%) | 14 of 40 (35%) |
| Supported-or-not agreement | 78%, kappa 0.51 | 73%, kappa 0.47 |
| Four-label agreement | not applicable | 70%, kappa 0.45 |

On the 33 altered pairs the revised prompt labelled all 33 as constructed.

- **The revision did not make the model more accurate; it moved the error.** It lets through far fewer partly supported claims and flags far more fully supported ones. Overall agreement is slightly lower.
- **For a gate, that is the safer side to err on**, and the list of differences it now writes is shown to the reviewer, which is useful in itself. The cost is reviewer time: about a third of good claims would carry a warning.
- **Most of the new false flags are one kind:** the claim takes some items from a longer list in the passage, and the model calls the left-out items a difference although the guideline says a narrower claim is supported.
- **An attempt to fix that was rejected.** A third wording that spelled out "a narrower claim is still supported" left the real pairs almost unchanged (13 false flags instead of 14) and made the model pass two altered pairs with wrong numbers as supported. The altered pairs exist to catch exactly this, so that wording was dropped.
- **The revised prompt is adopted for now**, with the over-flagging stated. Further tuning on these pairs would only fit them more closely. The next step is new pairs, labelled without a visible first answer, to see which of these figures hold.

One engineering note: the small model sometimes returned a list field as a single string, which failed validation and lost the judgement. The field is now plain text.


## Week 5 — Three-way comparison: model alone, with retrieval, with the gate

The question this project has to answer plainly: what does the workflow add over asking the same model directly? Three setups were run on the same 30 test trials, with two models each, using `uv run clinscribe eval-drafts --n 30` (run 20 in the run registry, seed `threeway-v1`, total spend $10.06).

- **Model alone:** the model gets the trial description and writes the criteria. No precedent trials, no citations.
- **With retrieval:** the full drafting workflow (topic checklist, search of precedent trials, every criterion cited to a passage), without the gate.
- **With the gate:** the same draft, then the verification gate.

Each draft is scored against the criteria the real trial used, which the system never sees. A "threshold" is a number with its measurement and direction, such as "ejection fraction at most 40%". The 30 trials hold 205 of them.

- **Threshold recall:** of the real trial's thresholds, the share the draft reproduced (same measurement, same direction, value within 1%).
- **Threshold precision:** of the draft's thresholds, the share that match the real trial.
- **Variable recall:** of the measurements the real trial set a threshold on, the share the draft set any threshold on.
- **Traceable:** the share of criteria that point to a source passage a reviewer can open.

Figures are means over the 30 trials with 95% intervals from resampling the trials.

| Model | Setup | Criteria | Threshold recall | Threshold precision | Variable recall | Traceable | Cost per draft | Seconds |
|---|---|---|---|---|---|---|---|---|
| Small | alone | 25.4 | 0.30 [0.23, 0.37] | 0.19 [0.15, 0.24] | 0.73 [0.64, 0.80] | 0% | $0.007 | 5 |
| Small | retrieval | 24.8 | 0.29 [0.23, 0.35] | 0.15 [0.11, 0.19] | 0.77 [0.70, 0.84] | 100% | $0.067 | 21 |
| Small | gate | 24.8 | 0.29 [0.23, 0.35] | 0.15 [0.11, 0.19] | 0.76 [0.68, 0.84] | 100% | $0.089 | 26 |
| Large | alone | 33.8 | 0.36 [0.29, 0.44] | 0.23 [0.17, 0.28] | 0.79 [0.70, 0.86] | 0% | $0.025 | 10 |
| Large | retrieval | 23.9 | 0.32 [0.25, 0.40] | 0.17 [0.12, 0.21] | 0.78 [0.71, 0.85] | 100% | $0.194 | 11 |
| Large | gate | 23.9 | 0.32 [0.24, 0.39] | 0.17 [0.13, 0.21] | 0.78 [0.71, 0.85] | 100% | $0.214 | 15 |

Differences on the same trials (paired, 95% interval):

| Comparison | Threshold recall | Threshold precision |
|---|---|---|
| Small: retrieval minus alone | -0.02 [-0.07, +0.04] | -0.04 [-0.07, -0.01] |
| Large: retrieval minus alone | -0.04 [-0.10, +0.02] | -0.06 [-0.10, -0.02] |
| Small with gate minus large alone | -0.08 [-0.13, -0.02] | -0.08 [-0.12, -0.04] |
| Large with gate minus small with gate | +0.03 [-0.00, +0.06] | +0.02 [-0.00, +0.04] |

What the gate did with the cited drafts:

| Model | Passed as supported | Flagged for the reviewer | Removed |
|---|---|---|---|
| Small | 54% | 45% | 1.2% |
| Large | 80% | 18% | 1.8% |

### What the numbers say

- **Retrieval did not make the drafts closer to the real trial.** Threshold recall is the same within noise for both models, and precision is lower by 4 to 6 points, an interval that excludes zero. The workflow does not win on this measure, and this report does not claim it does.
- **A small model with the workflow did not catch up with a large model alone.** It was 8 points lower on both recall and precision. The idea that the workflow lets a cheaper model match a dearer one is not supported here.
- **What the workflow does add is checkability.** Every criterion in the workflow drafts points to a passage in a named precedent trial; none of the model-alone criteria point to anything. A reviewer of the model-alone draft has to verify 25 to 34 criteria from their own knowledge. A reviewer of the gated draft can open the source for each, and is told which ones to look at first.
- **The gate changed almost nothing in the scores, as expected.** It removed 1 to 2% of criteria. Its job is sorting, not rewriting. With the large model, 80% of criteria passed clean; with the small model only 54% did, so the small model's draft costs the reviewer more attention.
- **The workflow costs 8 to 10 times more per draft** (still under a quarter of a dollar) and, for the small model, four times longer.

### Why the comparison is harder on the workflow than it looks

These are possible explanations, listed so they can be tested. None has been tested yet.

- **The model may have seen these trials.** The registry is public, and 27 of the 30 trials were posted before 2025, early enough to be in both models' training data. The model-alone setup may partly be recalling the real criteria, which the workflow is forbidden to see (the target trial and its family are excluded from search). A fair test needs trials posted after the models' training cut-off.
- **The score rewards matching one trial's choices.** Whether a trial used an ejection fraction of 35 or 40 is a design choice. Precedent trials disagree with each other, so a draft built from precedents reproduces the common choice, not this trial's. Low precision partly measures that.
- **The workflow writes one criterion per checklist topic.** The large model alone wrote 34 criteria; under the workflow it wrote 24. Fewer criteria means fewer chances to match.
- **The thresholds the workflow missed may not be in the search results at all.** How often the right number was in the retrieved passages (the ceiling) was not measured in this run.
- **The score counts only numeric thresholds.** About seven per trial. Criteria without a number (most of them) are not compared, because matching those needs the criterion-matching step that is not built yet.

### What this does not show

- Whether the model-alone criteria are *correct*. The comparison scores closeness to the real trial, not whether a claim is true or sourced. Nothing checked the model-alone drafts for invented thresholds, because there is no passage to check them against. That absence is the point of the workflow, but it is an argument, not a measurement.
- Whether a reviewer is faster or more accurate with the gated draft. That needs a review study, planned with the review screen.
- 30 trials is a small sample: intervals are about ±0.07.

### What follows

- Measure the ceiling: for each real threshold, was it in the retrieved evidence? This separates "search did not find it" from "the model did not use it".
- Re-run on trials posted after the models' training cut-off, if the corpus has enough.
- Build criterion matching so criteria without numbers are scored too.
- Count unsupported specifics in the model-alone drafts by checking each of its thresholds against the whole corpus: a threshold no precedent trial has ever used is a candidate invention.
- One prompt change was made just before this run: the drafting prompt now says rewording or shortening is not an "adaptation". Its effect was not measured separately.

## Week 5 — Why the comparison came out flat: two checks that need no model

The three-way comparison left two questions. Both were answered from the stored drafts with `uv run clinscribe diagnose-drafts 20`, which re-runs the searches (they are deterministic) and calls no model.

### Where the real trial's thresholds were lost

Each of the 205 thresholds in the 30 real trials was followed through the workflow.

| Stage | Thresholds | Share of 205 |
|---|---|---|
| In the real trials | 205 | 100% |
| Used by at least one trial the search was allowed to see | 190 | 93% |
| In the passages the search handed to the drafter | 98 | 48% |
| Then written into the draft (small model) | 59 | 29% |
| Then written into the draft (large model) | 65 | 32% |

For comparison, the models alone reproduced 62 (small) and 77 (large).

- **The search is the bottleneck, not the corpus and not the drafter.** The corpus holds 93% of the thresholds. The drafter only ever saw 48%. No draft built from that evidence can score above 0.48, and the large model alone scored 0.38.
- **The drafter used about two thirds of what it was shown** (59 and 65 of 98). It almost never wrote a matching threshold that was not in its evidence (1 and 0 cases), which is the behaviour asked of it.
- **Why the search misses** was tested next, and the first guess was wrong; see "More evidence, or a more specific query" below.

### Where the drafts' thresholds came from

Each threshold in each draft was sorted by who else uses it. "Another trial" means the same measurement, direction and value appears in at least one corpus trial outside the target's family.

| Draft | Thresholds | Real trial uses it | In the evidence shown | Two or more other trials | One other trial | No trial in the corpus |
|---|---|---|---|---|---|---|
| Small model alone | 329 | 62 | — | 257 | 6 | 4 |
| Large model alone | 345 | 77 | — | 258 | 6 | 4 |
| Small, retrieval | 406 | 60 | 339 | 7 | 0 | 0 |
| Small, gate | 403 | 60 | 337 | 6 | 0 | 0 |
| Large, retrieval | 407 | 66 | 315 | 26 | 0 | 0 |
| Large, gate | 396 | 65 | 328 | 3 | 0 | 0 |

- **The models alone did not invent thresholds.** About 1% of their thresholds appear in no corpus trial, and another 2% in only one. The claim "a model alone makes numbers up" is not supported for numeric thresholds in this field. The models know the common cut-offs.
- **So the workflow's value here is not catching invented numbers.** It is that the reviewer can see which trial each number came from. This narrows what the project can honestly claim.
- **The gate did bring the large model's drafts back to their evidence:** thresholds that were in the corpus but not in the passages shown fell from 26 to 3.

### The gate enforced a typing error in a source

Twelve of the 13 claims the gate removed from the large model's drafts were the same case. Two precedent trials (sister trials) define uncontrolled hypertension as "systolic at 180 mmHg or above and/or diastolic blood pressure at 110 mmHg **or below**". That is plainly an error in the registry text; it should read "or above".

1. The large model silently corrected it and wrote "110 mmHg or above".
2. The code check compared the claim with its cited passage, found the directions opposed, and removed the claim. By its rules that is correct: the claim does not say what the source says.
3. The repair step asked the model to try again. The model copied the source word for word, error included.
4. That version passed as **supported** and is in 11 of the 30 final drafts.

The gate checks that a draft is faithful to its sources. It does not check that the sources are right, and here faithfulness made the draft worse. Two trials agreeing did not help, because sister trials share their text. This is the clearest reason the human review step is not optional, and it sets three follow-ups:

- When the code check finds a direction opposite to the source, flag the claim with both versions shown instead of removing it and asking for a copy.
- Count agreement by trial family, not by trial, when deciding how well a threshold is supported.
- Show the reviewer how many unrelated trials use the opposite direction for the same measurement. Among exclusion criteria on diastolic pressure in the corpus, 81 trials exclude high values and 28 exclude low ones.

The small model's final drafts do not contain the erroneous wording; in the one draft where it used it, the claim was removed.

### More evidence, or a more specific query

Two guesses for why only half the thresholds reach the drafter: the search returns too few passages per topic (eight), or the query is too general because it names the topic and nothing about the trial. Both were tested with `uv run clinscribe eval-coverage --n 40 --skip-run 20`, on 40 trials that were not in the comparison, so the 30 comparison trials stay unseen. No model is involved: the measure is the share of the real trial's thresholds found in the passages the drafter would be handed.

| Query | Passages per topic | Thresholds in the evidence | Change from the current setting | Passages per draft |
|---|---|---|---|---|
| Topic only (current) | 8 | 0.41 [0.34, 0.48] | | 191 |
| Topic only | 16 | 0.52 [0.45, 0.60] | +0.12 [+0.08, +0.16] | 364 |
| Topic + the trial's indication | 8 | 0.40 [0.32, 0.47] | −0.01 [−0.08, +0.05] | 146 |
| Topic + the trial's indication | 16 | 0.51 [0.43, 0.57] | +0.10 [+0.04, +0.16] | 261 |

- **Adding the trial's indication to the query did not help.** The guess that the search fails because it does not know which kind of heart failure the trial studies is not supported.
- **Doubling the passages helps by about 12 points, at twice the reading cost for the drafter.** That is a real gain and a poor exchange rate: half the thresholds are still missing, against 93% present in the corpus.
- **The limit looks structural.** A list of the eight or sixteen most relevant passages cannot show every threshold trials have used for a measurement; there are too many variants, and passages that repeat the commonest one crowd the list. Ranking better does not fix that either: the reranker results above move this by a few points.
- **What would address it** is to stop relying on passages alone for numbers. The corpus already holds every threshold as a structured fact. For each topic that carries a number, the drafter can be given a short table of the thresholds in use and how many trial families use each, with a passage to cite for each row. That is one database query, costs a few lines of prompt, and would put most of the 93% in front of the drafter. It is the next change to build and then test on the 30 comparison trials.

## Week 5 — Retrieval numbers re-run, and other reranker models

### The week 2 and 3 numbers on the corrected extractor

The fact extractor was corrected several times after the retrieval numbers were first measured (the corpus went from 5,022 to 5,189 facts), so the two headline runs were repeated on the same 200 development trials. Reference facts rose from 1,168 to 1,178.

| Configuration | Concept@10 | Exact@10 | Exact@50 | Median / p95 latency | Run |
|---|---|---|---|---|---|
| Hybrid, no reranker | 0.860 | 0.372 [0.341, 0.404] | 0.633 [0.602, 0.664] | 42 / 54 ms | 21 |
| Reranker reads 50 candidates | 0.967 | 0.415 [0.383, 0.448] | 0.633 | 1,077 / 2,554 ms | 22 |
| Ceiling | | 0.907 | 0.907 | | |

Paired, reranker minus none: exact@10 +0.043 [+0.015, +0.071]. The earlier figures were 0.369, 0.402 and +0.034. Nothing changed in substance: the conclusions of weeks 2 and 3 stand, and the reranker's gain is a little clearer.

### Three reranker models on the same 60 trials

Until now one reranker model had been tried. Three were compared on the first 60 of the development trials, all reading 50 candidates, all run locally.

| Reranker | Size | Concept@10 | Exact@10 | Median latency | Run |
|---|---|---|---|---|---|
| None | | 0.844 | 0.404 [0.347, 0.461] | 45 ms | 23 |
| `Xenova/ms-marco-MiniLM-L-6-v2` (in use) | 80 MB | 0.985 | 0.428 [0.370, 0.483] | 1,154 ms | 24 |
| `Xenova/ms-marco-MiniLM-L-12-v2` | 120 MB | 0.998 | 0.483 [0.429, 0.533] | 2,305 ms | 25 |
| `jinaai/jina-reranker-v1-turbo-en` | 150 MB | 0.889 | 0.366 [0.314, 0.422] | 1,352 ms | 26 |

| Paired comparison (60 trials) | Exact@10 |
|---|---|
| 12-layer minus 6-layer | +0.055 [+0.005, +0.110] |
| 6-layer minus none | +0.025 [−0.030, +0.079] |
| Jina minus 6-layer | −0.062 [−0.114, −0.011] |

- **The 12-layer model of the same family is better and twice as slow.** The gain is about five points, with an interval that only just clears zero on 60 trials.
- **The Jina model is worse than the one in use**, and on exact matches no better than no reranker.
- **No change is made on this evidence.** 60 trials is too few to switch a default when the lower end of the gain is half a point. The 12-layer model is the candidate to confirm on all 200 trials, and it matters more now that the search has been shown to be the bottleneck for drafting.
- **Not tried:** `BAAI/bge-reranker-base` (1 GB) and a biomedical cross-encoder. The first is too slow to evaluate on the 8 GB laptop this runs on in reasonable time; the second is not available in the local runtime used here and would need a separate export. Both are left for the deployment machine.
- With only 60 trials the 6-layer model's gain over no reranker is within noise here; on 200 trials it is not (see above). This is the same model and the same method, and shows how much 60 trials can and cannot tell.

## Week 5 — Threshold table, and a gate that no longer picks a side

Two changes followed from the diagnostics above. Both were re-measured on the same 30 comparison trials. Runs: 30 (search passages only) and 31 (with the threshold table), both under the changed gate; drafting calls that had not changed were answered from the cache, and the new ones cost $4.68 in total.

Two smaller fixes were made on the way and apply to every figure in this section: the fact extractor no longer reads "BNP ≥ 300 or N-terminal pro-BNP (NT-proBNP) > 300" as two limits on NT-proBNP (the corpus went from 5,189 to 5,176 facts), and the gate no longer treats a number it could not read in the source as proof that the draft is wrong.

### The threshold table: more evidence reached the drafter; the drafts did not get closer

For each topic that carries a number, the drafter is now also given a table built from the stored facts: the thresholds precedent trials set, how many unrelated trial families used each, and a passage to cite for each row ([ADR 0012](../adr/0012-threshold-table.md)). The table size was chosen on 40 other trials, without a model: five rows per measurement put 0.71 of the real thresholds in front of the drafter, against 0.41 without (0.68 with three rows, 0.74 with eight).

On the 30 comparison trials:

| Stage | Search only | With the table |
|---|---|---|
| Thresholds in the real trials | 205 | 205 |
| In what the drafter was shown | 98 (48%) | 158 (77%) |
| Written into the draft, small model | 60 | 61 |
| Written into the draft, large model | 66 | 68 |
| For comparison: small / large model alone | 62 / 77 | 62 / 77 |

| With the table minus search only (paired, 30 trials) | Small model | Large model |
|---|---|---|
| Threshold recall | +0.01 [−0.03, +0.04] | +0.00 [−0.04, +0.05] |
| Threshold precision | +0.02 [+0.00, +0.04] | +0.01 [−0.02, +0.04] |
| Criteria per draft | +1.4 | +2.2 |

| What the gate did | Small: search only | Small: table | Large: search only | Large: table |
|---|---|---|---|---|
| Passed as supported | 54% | 61% | 80% | 88% |
| Flagged | 45% | 39% | 20% | 12% |
| Removed | 0.9% | 0% | 0.1% | 0% |

- **The question was whether better numerical evidence makes a better draft. On this measure it does not.** Sixty more of the real thresholds reached the drafter, and it wrote one or two more of them. The search was a bottleneck; removing it exposed the next one.
- **The next one is choice, and it may not be removable.** The drafter is now shown the real trial's threshold three times in four, alongside four other thresholds that other trials used, and it picks the real one about four times in ten. It is told to prefer the most used unless the trial description says otherwise, and the description usually does not say. Whether a trial takes patients with an ejection fraction up to 35 or up to 40 is a decision its designers made. It cannot be read off precedent, and the model alone does no better (0.30 and 0.36 overall).
- **So "reproduces the real trial's thresholds" has a low ceiling for any drafter,** and the workflow should not be judged, or sold, on it. What it can be judged on is whether the reviewer is shown the right options: 77% of the real thresholds are now among the cited options on the page, against 48% before, and none for a model alone.
- **Smaller real gains:** every threshold in a workflow draft is now one its evidence states (before, 26 of the large model's were not); the gate passes more and flags less, so there is less for the reviewer to check; the small model's precision rose two points.
- **The workflow still does not beat the same model alone** on threshold recall (small −0.01, large −0.04, both within noise) and is still below it on precision for the large model (−0.05 [−0.09, −0.01]). A small model with the workflow is still below a large model alone (−0.07 recall).
- Cost per draft is not reported for these runs: most calls came from the cache, so the recorded figures understate a fresh run. The table adds roughly 100 passages of reading per draft.

### The gate on the source error

The gate now flags a threshold that has its source's number and the opposite direction, keeps both versions, and leaves the claim uncertain for a person ([ADR 0011](../adr/0011-direction-mismatches-go-to-a-person.md)). Re-running the search-only comparison under it (run 30) replays the case that prompted the change, because the drafting calls are the cached originals.

| The "110 mmHg or below" source error, large model, 30 drafts | Before | After |
|---|---|---|
| Model's corrected version removed, retry copied the error | 12 | 0 |
| Source's erroneous wording passed as **supported** | 11 | 0 |
| Corrected version kept, **uncertain**, both versions shown | 0 | 12 |

- The first version of the change rescued only 1 of the 12. In the other 11 the model had also expanded "systolic at 180 mmHg" to "systolic blood pressure at 180 mmHg", which the extractor reads in the draft and not in the source, and that counted as a second, definite error. The rule is now: a number that is written in the cited passage but could not be read there as a threshold is "could not check", not "wrong".
- The 13 claims with a direction mismatch in this run are listed by `uv run clinscribe mismatches` and are waiting for a reviewer. **No review decisions have been recorded yet**, so nothing can be said about how often the source is the one in error. One case is known, by reading it.
- What the gate still removed in run 30 were eight claims that definitely differ from what they cite: seven with a number that is in no cited passage (for example "diastolic < 50" where the passages say "< 60"), and one with "at or above 160" where the passage says "above 160".

The deliberate-error test on 1,000 criteria, repeated with the changed gate (run 29):

| Error made on purpose | Cases | Removed | Flagged | Passed unnoticed |
|---|---|---|---|---|
| None | 1,000 | 0 | 0 | 1,000 |
| Number changed | 865 | 857 | 8 | 0 |
| Comparison reversed | 699 | 0 | 698 | 1 |
| Inclusion/exclusion swapped | 1,000 | 0 | 1,000 | 0 |
| Unit changed | 100 | 60 | 38 | 2 |
| Wrong citation | 1,000 | 97 | 883 | 20 |

Reversed comparisons moved from removed (691 of 692 before) to flagged. Three more changed numbers are flagged where they used to be removed, because the new number happens to be written elsewhere in the passage. Nothing passes unnoticed that did not before; the reviewer sees more lines.

### What this changes

- The claim to make for this project is not "drafts closer to the real protocol than a model alone". Three runs now say it does not, and the last one says why it probably cannot on this measure.
- The claim the data supports: every line is sourced; the reviewer is shown the precedent options with how many trial families used each; errors of copying are caught; disagreements between draft and source are shown with both versions and the decision is recorded.
- The next measurement that would matter is a reviewer study: time and errors reviewing a gated draft with the options table, against reviewing a model-alone draft. That belongs with the review screen.
