# Chapter 8 — Evaluation

This is the centre of the project. The drafting assistant exists so that there is something real to measure.

## The problem this part solves

"It looks good" is not evidence. Language-model output is fluent whether or not it is right, so reading a few drafts tells you little. Evaluation replaces impressions with numbers that can be reproduced, compared between versions, and used to block a change that makes things worse.

It has to answer four separate questions:

1. Did retrieval find the right evidence?
2. Is each claim in the draft supported by what it cites?
3. Is the section complete?
4. Can the automatic grader be trusted?

## Concepts from first principles

### Gold set, development set and test set

A **gold set** is a collection of examples with answers a human has checked. It is the ruler.

Nothing is trained in this project, but prompts and settings are tuned, and tuning against a set of examples fits the system to those examples. So the gold set is split:

- **Development set:** look at it as much as you like while improving the system.
- **Test set:** run rarely, for reported numbers. Never tune on it.

### Splitting by group

If sentences from one trial are in both sets, the test is contaminated: the system has effectively seen the answers. So the split is by trial. Sister trials from the same sponsor and drug reuse criteria nearly word for word, so the split goes one step further and keeps each **trial family** on one side.

### Precision and recall

Both are fractions.

- **Precision:** of what the system produced, how much was right?
- **Recall:** of what should have been produced, how much was?

They pull against each other. A draft with one certain criterion has perfect precision and terrible recall. This is why the brief insists on reporting claim-level and section-level metrics separately: a draft can be 100% supported and omit half the criteria.

### The metrics

| Metric | Definition |
|---|---|
| **Recall@K** (retrieval) | Share of reference criteria for which at least one equivalent passage appears in the top K retrieved |
| **Context precision** | Share of retrieved passages that are relevant to some reference criterion |
| **Citation coverage** | Share of draft claims that carry at least one citation |
| **Citation precision** | Share of citations whose passage really supports the claim |
| **Claim entailment rate** | Share of draft claims entailed by their cited passages, numbers and operators included |
| **Unsupported-claim rate** | Share of draft claims shown as supported that a human labels not supported (the hallucination rate) |
| **Contradiction rate** | Share of draft claims that contradict their cited passage |
| **Omission rate** | Share of reference criteria with no matching claim in the draft (1 − completeness) |
| **Structural completeness** | Share of required template headings that are filled or explicitly marked "no precedent" |
| **Cost and latency per section** | Dollars from token counts; seconds at the median and 95th percentile |

### LLM-as-judge

Labelling every claim of every run by hand is impossible, so a language model is used as a grader: given a claim and a passage, it returns a label. This is cheap and scales. It is also a model, so it has its own error rate and biases. It must be **calibrated**: its labels compared with human labels on a sample, before its numbers are believed.

### Cohen's kappa

The obvious agreement measure is the share of items on which two raters agree. It misleads when one label is common. If 90% of claims are "supported", a grader that always says "supported" agrees with a human 90% of the time while knowing nothing.

**Cohen's kappa (κ)** corrects for agreement expected by chance:

```
κ = (p_o − p_e) / (1 − p_e)
```

`p_o` is observed agreement. `p_e` is the agreement two raters would reach by chance given how often each uses each label.

Worked example, 100 claims, two labels:

|  | Judge: supported | Judge: not |
|---|---|---|
| **Human: supported** | 80 | 5 |
| **Human: not** | 5 | 10 |

- `p_o` = (80 + 10) / 100 = 0.90
- Each rater says "supported" 85% of the time, so `p_e` = 0.85 × 0.85 + 0.15 × 0.15 = 0.745
- κ = (0.90 − 0.745) / (1 − 0.745) = 0.61

So 90% raw agreement is a kappa of only 0.61. A common reading (Landis and Koch): 0.41–0.60 moderate, 0.61–0.80 substantial, above 0.80 almost perfect. These bands are conventions, not laws.

Kappa is low when a class is rare even if the grader is decent, so the calibration sample is built to contain enough negative examples.

### Confidence intervals and the bootstrap

A test set of 40 trials gives an estimate with noise. The **bootstrap** measures the noise: resample the 40 trials with replacement many times, recompute the metric each time, and take the middle 95% of the results as the interval. Resampling is by trial, not by claim, because claims within a trial are not independent. A difference between two configurations is only claimed when the interval for the paired difference excludes zero.

## How ClinScribe implements it

### What is labelled

**A. Gold sections (60 trials; stretch 100).** For each trial, its real eligibility text is broken into atomic criteria, each with a type (inclusion/exclusion), a facet (from the fixed list), and structured facts. A model proposes; the human corrects. This is what completeness is measured against.

**B. Calibration labels (300; the brief's minimum is 100).** Two kinds of pair:

- *Support pairs* (claim, cited passage) → `supported` / `partially_supported` / `unsupported` / `contradicted`.
- *Match pairs* (draft claim, reference criterion) → `equivalent` / `same_concept_different_threshold` / `different`.

About a third are **synthetic perturbations**: a real supported pair with the number changed, the operator flipped, the unit swapped, or the polarity reversed. Their correct label is known by construction, and they guarantee enough negatives.

### How one person can do it

- Labels are entered in a spreadsheet-like file, one row per item, with a written guideline and worked examples for each label.
- The human labels **before** seeing the judge's label, to avoid being steered.
- 50 items are relabelled after at least a week. Agreement between the two passes (intra-rater kappa) shows how consistent the human is. It is an upper bound on what the judge can be expected to reach.
- The work is spread across weeks 2–5, about ten trials a week, not left to week 5.
- Estimated effort: about 15 hours in total (plan section 5).

One honest limit, stated in the report: the annotator is an engineer, not a clinician. The labels are about whether text supports text. They are not judgements of clinical suitability.

### The run

1. Take each test trial's registry record and derive a synopsis from its public fields (conditions, phase, interventions, brief summary, primary outcome). The eligibility text is withheld.
2. Draft with that trial and its family removed from retrieval.
3. Score retrieval, claims and the section.
4. Write every result to the run registry (chapter 10) keyed by configuration and dataset version.

### Week 2 baseline, before the gold set exists

Retrieval recall@K is first measured with **silver labels**: facts extracted by the rule-based parser. A reference criterion `(LVEF, ≤, 40, %)` counts as found if a retrieved passage has the same variable. This is crude, automatic, and available on day one. Ten hand-labelled trials are added the same week to check the silver numbers and to pilot the guideline.

### Comparing two models

Same test set, same retrieval, same prompts, two model configurations. Reported side by side with intervals: quality metrics, cost per section, median and 95th-percentile latency.

### The report includes failures

A section of the evaluation report lists the worst drafts and categorises their errors (retrieval miss, wrong citation, numeric error, over-refusal, parser gap), with examples.

## Trade-offs and rejected alternatives

| Choice | Why | What was rejected |
|---|---|---|
| Own metrics, defined in the repository | Each can be explained and defended line by line | Adopting an evaluation library's scores wholesale (definitions change between versions and are hard to defend in an interview) |
| Real trials' criteria as the completeness reference | Free, objective, large | Expert-written ideal sections (unavailable). The README states that this is a proxy |
| Three-level labels | "Same concept, different threshold" is the most common and most interesting case | Binary labels |
| Calibrate the judge, report kappa | The judge's numbers are otherwise unfounded | Trusting the judge |
| 60 trials with intervals | Feasible for one person | 500 auto-labelled trials presented as gold |

## What can go wrong

- **Tuning on the test set**, even indirectly by re-running until it looks good. The run registry records every test run, so the count is visible.
- **The reference is imperfect.** Registry criteria are often a summary of the full protocol. A draft criterion absent from the reference may still be right. This inflates the measured unsupported or "extra" rate and is discussed in the report.
- **Judge drift.** A new judge model or prompt changes the ruler. The judge configuration is versioned, and calibration is re-run when it changes.
- **Small numbers.** With 40 test trials, a two-point change is probably noise. Intervals are always shown.
- **Derived synopses leak.** A registry "brief summary" sometimes restates eligibility ("in patients with LVEF below 40%"). That is fair for inclusion basics, since a real synopsis would say the same, but it is noted.

## Questions an interviewer is likely to ask

1. *How do you know your system works?*
2. *Define hallucination rate and omission rate as you measured them. What are the numerators and denominators?*
3. *Why Cohen's kappa instead of accuracy? Compute it for this table.*
4. *Your judge has κ = 0.7. What does that let you claim, and what not?*
5. *How big is your test set? Is a three-point difference between models real?*
6. *How did you avoid leakage?*
7. *What is the biggest weakness of your evaluation?* (The reference is a proxy, and the annotator is not a clinician.)
8. *Show me a failure.*
