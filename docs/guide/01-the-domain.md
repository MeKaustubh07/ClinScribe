# Chapter 1 — The domain: trials, protocols and eligibility criteria

## The problem this part solves

You cannot evaluate a system whose output you do not understand. Before any engineering, you need to know what a clinical trial protocol is, what eligibility criteria do, why they are hard to write, and why a wrong one matters. This chapter is the vocabulary for everything that follows.

## Concepts from first principles

### Clinical trials and phases

A **clinical trial** is an experiment in people to learn whether a treatment is safe and whether it works. An **interventional** trial assigns a treatment. An **observational** study only watches. ClinScribe covers interventional trials.

New medicines move through phases:

| Phase | Typical size | Main question |
|---|---|---|
| 1 | Tens of people, often healthy volunteers | Is it safe? What dose can be tolerated? |
| 2 | Tens to a few hundred patients | Does it seem to work? Which dose? |
| 3 | Hundreds to thousands of patients | Does it work well enough, and safely enough, to be approved? |
| 4 | After approval | How does it behave in wide use? |

Phase 2 and Phase 3 are where eligibility criteria for *patients with the disease* are most developed, which is why they are the project's scope. Some trials are registered as combined "Phase 1/2" or "Phase 2/3".

Other terms you will meet: the **sponsor** is the organisation responsible for the trial. The **indication** is the disease being treated. An **endpoint** is what is measured to decide the result; the **primary endpoint** is the main one. **Randomised** means chance decides who gets which treatment. **Blinded** (or masked) means participants, doctors or both do not know who gets which.

### The protocol

The **protocol** is the trial's master document. It states the objectives, design, who can take part, what treatment is given, what is measured and when, how safety is monitored and how results will be analysed. A Phase 3 protocol often runs to 100 pages or more. Regulators and ethics committees must approve it before the trial starts, and the trial must then follow it.

A change after approval is a **protocol amendment**. Amendments cost months and a great deal of money, because every site and committee must re-approve. Eligibility criteria are one of the most common reasons for amendments.

A **synopsis** is a one-to-two-page summary of the planned trial, written first. It is ClinScribe's input.

### Eligibility criteria

Eligibility criteria define who may enter the trial.

- **Inclusion criteria** must *all* be true. Example: "Left ventricular ejection fraction ≤ 40%".
- **Exclusion criteria** must *all* be false. Example: "eGFR < 30 mL/min/1.73 m²".

They do three jobs: protect people who could be harmed, select people in whom the effect can be measured, and keep the group uniform enough for a clear result. There is a real tension. Strict criteria give a cleaner signal but make recruitment slow and the results less applicable to ordinary patients. Loose criteria do the opposite. Writing them is a matter of judgement, informed heavily by what earlier trials in the same disease did. That reliance on precedent is what makes retrieval a sensible approach.

Note the trap that drives much of the design: whether a criterion is an inclusion or an exclusion, and whether its operator is "<" or ">", changes its meaning completely, and the two forms look almost identical.

### ICH and the M11 template

The **International Council for Harmonisation (ICH)** brings together medicines regulators (including those of the United States, the European Union and Japan) and industry to agree common guidelines. Its guideline **E6** is *Good Clinical Practice (GCP)*, the basic standard for running trials.

**ICH M11**, the *Clinical electronic Structured Harmonised Protocol (CeSHarP)*, is a standard protocol template plus a technical specification, so that protocols have the same sections in the same order and can be exchanged electronically. It was adopted by ICH regulators on 19 November 2025, and the European regulator set 11 June 2026 as its date of coming into effect.

The template has fourteen top-level sections. Section 5 is **Trial Population**:

| Heading | In ClinScribe v1 |
|---|---|
| 5.1 Description of Trial Population and Rationale | Not drafted |
| **5.2 Inclusion Criteria** | Drafted |
| **5.3 Exclusion Criteria** | Drafted |
| 5.4 Contraception | Contraception-related criteria found in precedents are routed here |
| 5.5 Lifestyle Restrictions | Not drafted |
| 5.6 Screen Failure and Rescreening | Not drafted |

Headings that are not drafted appear in the output marked as such, so the structure is always complete and nothing is implied.

### ClinicalTrials.gov

**ClinicalTrials.gov** is the public registry run by the US National Library of Medicine. Most trials must be registered there, and each gets an identifier like `NCT01234567` (the **NCT ID**). A record has structured fields (conditions, phase, interventions, outcomes, dates, sponsor) and a free-text **eligibility criteria** field.

Two facts shape the project:

1. The registry's eligibility text is usually a **summary** of the protocol's full criteria, written by the sponsor. It is real but often shorter and less precise than the protocol.
2. Full protocol documents are attached only for some trials, mostly those that have posted results.

### A little heart failure

**Heart failure** is a condition in which the heart does not pump enough blood for the body's needs. The terms that fill its eligibility criteria:

| Term | Meaning |
|---|---|
| **LVEF** (left ventricular ejection fraction) | The percentage of blood pushed out of the main pumping chamber per beat. Normal is roughly 50–70%. "Reduced" (HFrEF) is ≤ 40%; "preserved" (HFpEF) is ≥ 50% |
| **NYHA class** I–IV | A four-step scale of how much symptoms limit activity; IV is the worst |
| **NT-proBNP** and **BNP** | Blood markers that rise when the heart is under strain |
| **eGFR** | An estimate of kidney function, in mL/min/1.73 m². Many heart drugs are risky with poor kidneys |
| **Potassium** | Several heart-failure drugs raise it; high levels are dangerous |
| **Background therapy** | The standard medicines a patient must already be on (ACE inhibitors, beta-blockers and others) |

You do not need to be a clinician. You need to recognise these as *variables with thresholds and units*, because the system parses and compares them.

## How ClinScribe implements it

- **Scope:** heart failure, interventional, Phase 2 and Phase 3 (including combined 1/2 and 2/3).
- **Corpus, measured on the live registry on 2 December 2026:** 1,323 trials match. Of those, 1,117 name heart failure or cardiomyopathy as a condition; the rest only mention it. All 1,323 have eligibility text; 1,293 have both an "Inclusion" and an "Exclusion" heading. The median record has 16 bulleted criteria. 194 (15%) have a protocol document attached.
- **Input:** a synopsis with five fields (indication, phase, intervention, target population, primary endpoint).
- **Output:** sections 5.2 and 5.3 (and 5.4 where applicable), each criterion with its source passage.
- **"Not for clinical use"** on every screen and document.

## Trade-offs and rejected alternatives

| Choice | Why | What was rejected |
|---|---|---|
| Eligibility section only | Short, structured, checkable claims with numbers; data exists for every trial | Whole-protocol drafting (most sections have no public ground truth) |
| One indication | A fixed vocabulary of variables makes deterministic checks and a facet checklist feasible | "Any disease" (the parser and gold set would be shallow everywhere) |
| Heart failure | Large public corpus, highly numeric criteria, well-known landmark trials | Oncology (criteria depend on biomarkers and prior lines of therapy, far harder to parse) |
| Registry text as the main corpus | Present for every trial, already structured | Protocol PDFs as the main corpus (only 15% coverage; scanned and inconsistent) |

## What can go wrong

- **Registry text is a summary.** The "reference" used for completeness is itself incomplete.
- **Old precedents.** Standards of care change. A 2005 trial's background therapy is out of date. Retrieval can prefer recent trials, and the reviewer sees each precedent's year.
- **Precedent is not correctness.** That twenty trials excluded older patients does not make it right for the next trial. The tool proposes; an expert decides.
- **Protocol documents are skewed.** They exist mainly for completed trials with posted results, clustered around 2015–2021.
- **Mislabelled scope.** A condition search for "heart failure" returns trials that are really about something else. The corpus is filtered on the condition field itself.

## Questions an interviewer is likely to ask

1. *What is a clinical trial protocol, and who reads it?*
2. *What are eligibility criteria for? Why not make them as strict as possible?*
3. *What is ICH M11 and why does a standard template matter for automation?*
4. *Why did you choose eligibility criteria and heart failure?*
5. *Where does your data come from, and what are its limits?*
6. *What does "supported by precedent" not tell you about a criterion?*
7. *Who is the user, and what do they do with the output?* (A medical writer or clinical scientist, who reviews every line. It is a first draft, not a decision.)
