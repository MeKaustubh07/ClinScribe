# Annotation guideline (version 0, pilot)

This guideline is for labelling the **gold sections**: the real eligibility criteria of a trial, cleaned up so they can be used as the reference when measuring completeness. Version 0 is a pilot on ten trials. Expect it to change after you have used it; note every case where you were unsure.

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
- **A heading-like line** ("Patients must meet all of the following:") is `other`. Say so in `note`.
- **Unsure between two.** Pick one and name the other in `note`. These cases are how the guideline improves.

### 3. Are the facts correct?

Look at `proposed_facts` and the text.

| Write | When |
|---|---|
| `y` | Every proposed fact is right, and no number with a clear meaning was left out. Also `y` when there are no numbers and none were proposed |
| `n` | A proposed fact is wrong: wrong variable, operator, value or unit |
| `missed` | The proposed facts are right, but a clear threshold in the text was not extracted |

Examples:

| Text | Proposed | Answer |
|---|---|---|
| LVEF ≤ 40% | `lvef <= 40 %` | `y` |
| Age ≥ 18 and ≤ 80 years | `age >= 18 years` | `missed` (the upper bound) |
| Urine output ≤ 125 ml/hr | `heart_rate <= 125 bpm` | `n` |
| History of stroke within 3 months | (none) | `y` (a time window is not one of our variables) |
| Creatinine > 2.5 | (none) | `y` (no unit, so the extractor is right to stay silent) |

Only these variables count: LVEF, age, NYHA class, eGFR or creatinine clearance, creatinine, NT-proBNP, BNP, potassium, sodium, systolic and diastolic blood pressure, heart rate, haemoglobin, BMI, HbA1c.

### 4. Is it atomic?

`y` if the row is one criterion.

`n` if it contains two or more separate conditions that could each be true or false on their own, such as "Age ≥ 18 years, LVEF ≤ 40% and NYHA class II–IV". A single condition with a qualifier ("LVEF ≤ 40% measured by echocardiography") is still `y`.

## How to work

- Do one trial at a time, top to bottom. Reading the whole trial first helps.
- Do not look anything up. If the text alone does not settle it, say so in `note`.
- Aim for about 20 seconds a row. Ten trials should take about two hours.
- Keep a list of rules you wish the guideline had. Send it with the sheet.

## What happens next

Your answers measure three things: how often the parser files a criterion under the right heading, how accurate the fact extractor is, and how good the facet guesses are. Rows marked `atomic = n` show how often a second splitting step is needed. The guideline is then revised to version 1 and used for the remaining fifty trials.
