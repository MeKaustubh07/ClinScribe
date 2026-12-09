# Chapter 6 — Verification: the three-way gate

## The problem this part solves

A language model asked to cite its sources will usually do so, and will sometimes be wrong: it changes a number, flips an operator, merges two criteria, or cites a passage that says something nearby but different. In this domain a single wrong character matters. "eGFR < 30" excludes patients with severe kidney disease. "eGFR > 30" excludes nearly everyone else.

The verification gate checks every claim in the draft against the passage it cites, independently of the model that wrote it, before a human sees it. It answers one question per claim: *does the cited evidence actually support this?*

## Concepts from first principles

### Hallucination, and the two error types

A **hallucination** here means a claim not supported by the provided sources. Its opposite failure is an **omission**: something that should be in the draft and is not. Verification deals only with the first. Omission is measured in evaluation (chapter 8), because it cannot be seen by looking at the draft alone.

### Atomic claims

A sentence can hold several checkable facts: "Adults aged 18–80 with LVEF ≤ 40% and NYHA class II–IV" contains at least four. If one is wrong and three are right, a sentence-level check has no good answer. An **atomic claim** is a statement that carries one checkable fact. Verification works on atomic claims so each can be judged true or false on its own.

### Entailment

**Textual entailment**, also called natural language inference (NLI), is a three-way relation between a *premise* (the evidence) and a *hypothesis* (the claim):

- **Entailment:** if the premise is true, the hypothesis must be true.
- **Contradiction:** if the premise is true, the hypothesis must be false.
- **Neutral:** the premise does not settle it.

Entailment is directional and strict. Premise "LVEF ≤ 35%" does not entail "LVEF ≤ 40%" as a *criterion*, because the two criteria admit different patients, even though every patient meeting the first meets the second. For eligibility text the right question is "do these define the same condition?", and the prompt says so.

### Why language models are unreliable at numbers

Models are good at meaning and weak at exact symbols. "≤ 40%" and "< 40%" look almost the same to them. So do "30 mL/min" and "30 mL/min/1.73 m²". Code is the reverse: perfect at symbols, useless at meaning. A sound design gives each kind of check to the tool that is good at it.

### Deterministic checks

A **deterministic** check is ordinary code: same input, same output, no model call. It is free, instant, testable, and can be explained line by line.

### Guardrails

A **guardrail** is an independent filter on the input or output of a model. Amazon Bedrock Guardrails is a managed service with several policy types. The two used here are **denied topics** (block text on defined subjects) and the **contextual grounding check** (score whether an answer is grounded in supplied source text).

## How ClinScribe implements it

Each claim passes through four stages. Later stages run only if earlier ones do not already settle the verdict.

As built in week 4, the exact rules are in ADR 0010 and the code is in `src/clinscribe/verification/`. Two points differ from the outline below: a kind (polarity) mismatch is a flag that makes the claim *uncertain*, not a failure, and a number the code cannot place is likewise a flag. Only a threshold that provably differs from its citation is a definite failure.

### Stage 1 — Citation integrity (code)

- Every cited passage ID exists and was in the set retrieved for this draft. A model cannot cite something it was not shown.
- At least one citation is present.

Failure → **unsupported**.

### Stage 2 — Structured fact comparison (code)

A parser extracts *facts* from both the claim and the cited passage: `(variable, operator, value, unit)`, for example `(LVEF, ≤, 40, %)`. Variables are mapped to a small controlled list (LVEF, NYHA class, eGFR, NT-proBNP, BNP, potassium, systolic blood pressure, age, haemoglobin, body-mass index and others). Units are converted to a canonical unit with fixed factors (creatinine mg/dL × 88.4 = µmol/L; NT-proBNP pg/mL × 0.118 = pmol/L).

Then, for each fact in the claim:

| Check | Example failure |
|---|---|
| Value matches after unit conversion | Claim 40, passage 35 |
| Operator matches | Claim ≤, passage ≥ |
| Unit is compatible | Claim mg/dL, passage mmol/L with no valid conversion |
| Polarity matches | Claim is an exclusion, passage is an inclusion |
| No invented numbers | Claim has a number that appears nowhere in the passage |

A definite mismatch → **unsupported**, with the reason recorded. A deliberate adaptation is allowed only if the model declared it (chapter 5: the `adapted` flag), and that claim is forced to **uncertain** so a human decides.

The parser will not understand every sentence. If it cannot extract facts from a claim that contains numbers, the result is "not checked", never "passed".

### Stage 3 — Entailment (language model)

A second model call is given only the claim and the cited passage text, and asked for a label (entails / contradicts / neutral) with a one-sentence reason, as structured output. It does not see the drafting prompt or the rest of the draft. A different model configuration from the drafter is preferred, so the two are less likely to share the same mistake.

### Stage 4 — Verdict (code)

| Condition | Verdict |
|---|---|
| Stage 1 or stage 2 definite failure, or entailment says *contradicts* | **unsupported** — removed from the draft, kept in the record |
| All checks pass and entailment says *entails* | **supported** — shown as normal |
| Anything else: neutral entailment, facts "not checked", declared adaptation, checks disagree | **uncertain** — shown with a flag and the reason |

Nothing is deleted on the word of the language model alone except a contradiction, and even then the claim stays in the database and the audit trail. The reviewer can open the list of rejected claims.

### Before display

- **Bedrock Guardrails** is applied to the draft one facet group at a time (the grounding check accepts at most 5,000 characters of response and 100,000 of source per call): the contextual grounding check as a second, independent opinion on grounding, and denied topics for content that should never appear (for example treatment advice addressed to a patient). A guardrail intervention downgrades the affected claim to uncertain. It does not silently rewrite text.
- **Untrusted text handling.** Passage text is data. It is placed in a clearly delimited block, never in the instruction part of the prompt, and anything in it that looks like an instruction is treated as content. Chapter 9 covers this.

### One bounded repair

If a facet ends with no supported claims, the workflow retries drafting for that facet once, telling the model which checks failed. There is exactly one retry. Then it stops and reports.

## Trade-offs and rejected alternatives

| Choice | Why | What was rejected |
|---|---|---|
| Three-way verdict | The honest middle answer exists; forcing binary creates either false trust or needless deletion | Binary pass/fail |
| Code for numbers, model for meaning | Each does what it is good at; the code path is fully testable | Model-only verification (misses operator flips), code-only (cannot judge paraphrase) |
| Verify against the *cited* passage only | Tests the citation the reader will see | Verifying against all retrieved text (a claim could be "supported" by a passage it does not cite) |
| Guardrails as a second opinion | Independent managed check, cheap | Guardrails as the only check (not auditable at claim level, no operator logic) |
| Separate verifier call | Independence | Asking the drafter to "double-check itself" in the same call |

## What can go wrong

- **Parser gaps.** Ranges ("18–80"), compound thresholds ("≥ 400 pg/mL, or ≥ 600 if in atrial fibrillation"), words for operators ("at least", "no more than", "within 3 months"). Each becomes a unit test as it is found. The share of numeric claims the parser could not check is a reported number.
- **Verifier and drafter agree on a wrong answer.** Reduced by a different model and by the code checks; measured by judge calibration.
- **Over-flagging.** If 60% of claims are "uncertain" the tool is useless. The share of uncertain claims is a tracked metric with a target.
- **Supported is not the same as appropriate.** A criterion can be perfectly supported by a precedent and still wrong for this trial. The gate checks faithfulness to evidence. Suitability is the human reviewer's job, and the screen says so.

## Questions an interviewer is likely to ask

1. *Why three verdicts and not two? What happens to "uncertain" claims?*
2. *Why not let the model check the numbers?*
3. *Show me a claim your gate caught, and one it missed.* (Keep real examples from the evaluation report.)
4. *What is your false-rejection rate? How do you know?* (Gate verdicts compared with human labels on the calibration set.)
5. *How is this different from Bedrock's contextual grounding check? Why have both?*
6. *What does "supported" not tell you?*
7. *How do hallucination rate and omission rate trade off in your system?* (A stricter gate lowers one and raises the other; the report shows both.)
