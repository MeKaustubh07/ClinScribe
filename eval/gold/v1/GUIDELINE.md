# Annotation guideline (version 1.1)

This guideline is for labelling the **gold sections**: the real eligibility criteria of a trial, cleaned up so they can be used as the reference when measuring completeness.

Version 0 was piloted on ten trials (207 criteria). Version 1 keeps the same four judgements and adds the rules the pilot showed were missing. The changes are listed at the end. Note every case where you are unsure; that is how the next version improves.

You are judging **text**, not medicine. You do not need to decide whether a criterion is clinically sensible, only what it says.

## The sheet

`pilot_sections.csv` has one row per criterion as the parser split it. The first columns are filled in by the machine. You fill in the last five.

| Column | Filled by | Meaning |
|---|---|---|
| `nct_id`, `passage_id` | machine | Which trial and which criterion |
| `kind` | machine | `inclusion` or `exclusion`, from the heading it was under |
| `text` | machine | The criterion |
| `proposed_facet` | machine | A guess at the topic |
| `proposed_facts` | machine | Numbers the extractor found, as `variable operator value unit` |
| `kind_correct` | **you** | `y` or `n` |
| `facet` | **you** | Leave blank if the proposal is right; otherwise write the correct facet |
| `facts_correct` | **you** | `y`, `n`, or `missed` (see below) |
| `atomic` | **you** | `y` if this is one criterion; `n` if it holds several |
| `note` | **you** | Anything you were unsure about |

## The four judgements

### 1. Is the kind correct?

`y` if the criterion really belongs to the group the heading says.

Write `n` when the text was filed under the wrong heading. The common case is a record with no "Exclusion" heading, where exclusions are listed under inclusion.

A criterion can be an *inclusion* phrased negatively ("No history of stroke" under Inclusion). That is still `y`: we record where the trial put it.

### 2. What is the facet?

The facet is the topic. Use exactly one from this list:

`age`, `sex`, `consent`, `hf_diagnosis`, `lvef`, `nyha`, `natriuretic_peptide`, `background_therapy`, `renal`, `potassium`, `blood_pressure`, `heart_rhythm_device`, `recent_cv_event`, `valvular_structural`, `transplant_mcs`, `hepatic`, `hematology`, `diabetes_metabolic`, `pulmonary`, `malignancy_life_expectancy`, `infection_immune`, `allergy_contraindication`, `pregnancy_contraception`, `other_trial_participation`, `substance_psychiatric`, `other`

Rules for hard cases:

- **Two topics in one criterion.** Choose the one the threshold or main condition is about. "LVEF ≤ 40% within 6 months" is `lvef`.
- **A list of unrelated conditions in one row** ("adrenal insufficiency, SIADH, cirrhosis or hyperthyroidism"). If no single topic covers most of it, use `other`, mark `atomic = n`, and name the topics in `note`.
- **A treatment rule that mentions an organ.** "eGFR ≤ 25 must be on a stable dose of …" is `background_therapy`: the rule is about the treatment, and the kidney value only says who it applies to.
- **A contraindication or allergy that lists reasons.** "Contraindication to beta-blockers (heart rate < 45, systolic pressure < 100)" is `allergy_contraindication`. If the row names an allergy *and* a separate disease ("severe hypersensitivity or severe hepatic impairment"), choose the disease and mark `atomic = n`.
- **Hospital admission.** Admission *for heart failure* is `hf_diagnosis` (it defines the patient). Admission or a procedure for another heart event (heart attack, stroke, stent, bypass) is `recent_cv_event`.
- **The cause of heart failure.** "Heart failure due to valve disease, amyloid, myocarditis …" is `valvular_structural` when one structural cause is named, and `hf_diagnosis` when the row is about the cause in general ("etiologies other than …").
- **Hypertension that is not blood pressure in the arm.** Portal hypertension is `hepatic` (or `other` in a mixed list); pulmonary hypertension is `pulmonary`.
- **Planned, not past.** "Planned major surgery" is `other`. `recent_cv_event` is for things that have already happened.
- **A heading-like line** ("Patients must meet all of the following:", "At least one additional risk factor:") is `other`. Write `heading` in `note`: these rows are removed from the reference before completeness is measured, because no draft should be marked down for leaving out a heading.
- **A procedural line** that is not about the patient's health ("Willing to attend all visits") is `other`. Write `procedural` in `note`.
- **Unsure between two.** Pick one and name the other in `note`.

### 3. Are the facts correct?

Look at `proposed_facts` and the text.

| Write | When |
|---|---|
| `y` | Every proposed fact is right, and no number with a clear meaning was left out. Also `y` when there are no numbers and none were proposed |
| `n` | A proposed fact is wrong: wrong variable, operator, value or unit |
| `missed` | The proposed facts are right as far as they go, but a threshold **for one of the listed variables, with a number and a unit**, is in the text and was not extracted |

`missed` does **not** mean "nothing was extracted". Most criteria have no number at all, and an empty proposal is then correct: write `y`. Before writing `missed`, check three things: the variable is in the list below, the text gives a number, and the text gives a unit (or the variable needs none, like NYHA class). If any of the three fails, the extractor was right to stay silent and the answer is `y`.

Examples:

| Text | Proposed | Answer |
|---|---|---|
| LVEF ≤ 40% | `lvef <= 40 %` | `y` |
| Age ≥ 18 and ≤ 80 years | `age >= 18 years` | `missed` (the upper bound) |
| Urine output ≤ 125 ml/hr | `heart_rate <= 125 bpm` | `n` |
| History of stroke within 3 months | (none) | `y` (a time window is not one of our variables) |
| Creatinine > 2.5 | (none) | `y` (no unit, so the extractor is right to stay silent) |
| ALT or AST > 3 times the upper limit of normal | (none) | `y` (liver enzymes are not in the list) |
| eGFR < 45 mL/min/1.73m2 | `egfr < 45 mL/min/1.73m2` | `y` (the unit simply continues past where the highlight ends) |
| NYHA class greater than or equal to II | `nyha >= 2 class` | `y` (II and 2 are the same class) |
| Creatinine clearance ≤ 50 cc/min | `egfr <= 50 mL/min` | `y` (clearance is filed under eGFR; cc and mL are the same volume) |
| Creatinine > 3.0 mg/dL | `creatinine > 265.2 umol/L` | `y` (converted to the standard unit: 3.0 × 88.4) |
| No hospitalisation in the past 6 months; LVEF ≤ 40% | `age <= 6 years` | `n` (a time window read as an age) |

Only these variables count: LVEF, age, NYHA class, eGFR or creatinine clearance, creatinine, NT-proBNP, BNP, potassium, sodium, systolic and diastolic blood pressure, heart rate, haemoglobin, BMI, HbA1c.

### 4. Is it atomic?

`y` if the row is one criterion.

`n` if it contains two or more separate conditions that could each be true or false on their own, such as "Age ≥ 18 years, LVEF ≤ 40% and NYHA class II–IV". A single condition with a qualifier ("LVEF ≤ 40% measured by echocardiography") is still `y`.

"Same topic" is not the test. A row can be entirely about valve disease and still hold several conditions. The topic answers the facet question; this question is only about how many conditions there are.

| The row says | Atomic? |
|---|---|
| One condition plus a qualifier or a method ("LVEF ≤ 40% by echocardiography") | `y` |
| One condition plus examples of it ("severe lung disease, e.g. needing home oxygen") | `y` |
| Several conditions joined by "and", "or", "and/or", each possible on its own ("mitral and/or aortic valve disease") | `n` |
| A condition with a different limit for different groups ("≥ 300 in sinus rhythm, ≥ 900 in atrial fibrillation") | `n` |

This matters when a draft is scored: a row marked `n` is split before the draft is compared with it, so marking it `y` would make a draft that covers one part look complete.

## How to work

- Do one trial at a time, top to bottom. Reading the whole trial first helps.
- Do not look anything up. If the text alone does not settle it, say so in `note`.
- Aim for about 20 seconds a row. Ten trials should take about two hours.
- Keep a list of rules you wish the guideline had. Send it with the sheet.

## What the labels are used for

Your answers measure three things: how often the parser files a criterion under the right heading, how accurate the fact extractor is, and how good the facet guesses are. Rows marked `atomic = n` show how often a second splitting step is needed. The labelled criteria, minus the rows noted `heading` or `procedural`, become the reference a draft is compared with.

## What changed in version 1.1

The table under "Is it atomic?" was added after the second batch. The reviewer found the first-pass answers too lenient on rows that list several conditions under one topic ("mitral and/or aortic valve disease … including outflow obstruction") and changed four of them.

## What changed from version 0

The pilot results are in [the evaluation report](../../docs/reports/evaluation.md).

| Change | Why |
|---|---|
| `missed` now has a three-part test, and says outright that an empty proposal is usually right | "Missed" was being read as "nothing extracted" |
| Six worked examples added under facts: unit carried past the highlight, roman numerals, creatinine clearance, unit conversion, liver enzymes, a time window read as an age | Each was a question raised while checking the first hundred facts |
| Nine facet rules added for hard cases | 51 of 207 proposed facets were corrected in the pilot; most fell into these cases |
| `heading` and `procedural` notes | 10 of 207 rows were not criteria about the patient, and must not count against a draft |
| Mixed lists are `other` with `atomic = n` | 16 of 207 rows held several conditions |
