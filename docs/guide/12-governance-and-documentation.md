# Chapter 12 — Governance and documentation

## The problem this part solves

In a regulated industry, working software is half the job. The other half is showing that you knew what it was for, thought about how it could fail, decided things for stated reasons, tested it against written requirements, and told users what it must not be used for. An AI system without that paperwork does not get used. This chapter covers the documents ClinScribe produces and the ideas behind them.

Writing them from the start, alongside the code, is itself the practice being demonstrated. Documents written at the end describe what was built. Documents written at the start shape it.

## Concepts from first principles

### Responsible AI

A loose term for building AI systems that are safe, fair, transparent, accountable and respectful of privacy. In practice it means concrete artefacts: a stated intended use, known limits, measured error rates, human oversight and records.

### Risk-based governance and the EU AI Act

The common approach in industry is **risk tiering**: every AI use case is classified, and the controls required grow with the tier. A typical internal scale is *low, mid, high, forbidden*.

The **EU AI Act** is the European Union's law on AI. It also works by risk level:

| Level | Meaning | Examples |
|---|---|---|
| Prohibited | Not allowed | Social scoring, manipulative systems |
| High-risk | Allowed with strict obligations: risk management, data governance, technical documentation, logging, human oversight, accuracy and robustness | AI in medical devices, hiring, credit, critical infrastructure |
| Limited risk | Transparency duties | Chatbots must say they are AI |
| Minimal risk | No specific duties | Spam filters |

It also places separate duties on providers of general-purpose AI models. The Act applies in stages over several years; check the current dates before quoting any.

A drafting aid whose output is fully reviewed by a qualified person before use does not obviously fall into the Act's listed high-risk uses. But it operates inside a regulated process, and an error that slipped through review could affect who enters a trial. That is the reasoning behind the working classification of **mid** on an internal scale. Being able to argue a tier, including why it is not higher and what would raise it, matters more than the label.

### Computerised system validation

In GxP work (chapter 7), a computer system must be **validated**: shown by documented evidence to do what it is intended to do. The classic chain is:

```
requirements → design → build → tests that trace back to each requirement
```

**Qualification tests** are the tests that provide that evidence. The modern approach is risk-based: test most heavily what matters most.

### Requirements traceability matrix (RTM)

A table linking each requirement to the design element that implements it and the test that proves it. It answers two questions quickly: is any requirement untested, and does any test not correspond to a requirement?

| ID | Requirement | Implemented in | Verified by |
|---|---|---|---|
| R-012 | Every displayed claim cites a retrieved passage | `verification/citation.py` | `test_citation_integrity.py`; red-team case CO-03 |
| R-020 | Audit rows cannot be updated or deleted | migration `0004` | `test_audit_immutable.py` |

### Architecture decision records (ADRs)

An **ADR** is a short note recording one significant decision: the context, the decision, the alternatives considered and the consequences. ADRs are numbered and never rewritten. If a decision is reversed, a new ADR supersedes the old one. Their value is that, months later, anyone can see *why* something is the way it is.

### Threat model

Covered in chapter 9: the system's trust boundaries, what could go wrong at each, and the mitigations.

### Model cards and system cards

A **model card** documents a machine-learning model: intended use, training data, performance, limits. ClinScribe does not train a model; it assembles a system from models and other parts. So it has a **system card**: what the system is for and not for, its components and model versions, its data sources, its measured performance including failures, its known limits, its human-oversight design, and its risk tier with the reasoning.

### Human oversight

A recurring requirement in AI regulation and in GxP: people must be able to understand, check and override the system. Chapter 7 is the implementation.

## How ClinScribe implements it

### Documents and when they are written

| Document | Started | Content |
|---|---|---|
| Requirements list | Week 1 | Numbered functional and non-functional requirements, from the brief |
| ADRs (`docs/adr/`) | Week 1, then one per decision | At least: workflow not agents; Postgres for both search legs; exact vector search; three-way verdict; rule-based parsing; hash-chained audit log; Phoenix; ECS Fargate; own metrics |
| Threat model | Week 1 draft, finished week 7 | Chapter 9 |
| Traceability matrix | Week 1, a row added with each feature | Requirement → code → test. A CI check fails if a requirement has no test |
| System card | Week 5 draft, finished week 7 | As above, with the risk tier |
| Evaluation report | Week 2 baseline, grows weekly | Chapter 8, including failures |
| Cost report | Week 5, finished week 7 | Cost per section by component and model; infrastructure cost |
| Reviewer guide | Week 6 | One page for medical writers: what the verdicts mean, what the tool does not check, how to review |
| README | Throughout | Written for a scientist, not an engineer: what it does, what it does not, results, how to run |

### Tests as qualification evidence

Tests carry the ID of the requirement they verify, as a marker. A small script reads the markers and builds the matrix, so it cannot fall out of date. This is the "qualification tests alongside development" practice at project scale.

### What the system card will say about limits

- Not for clinical use; not validated.
- One indication; public registry data that summarises, and may lag, full protocols.
- "Supported" means faithful to a precedent, not clinically appropriate.
- Annotations were made by an engineer, not a clinician.
- Measured hallucination, omission and attack-success rates, with intervals, and what was not tested.
- The model versions used, and that behaviour may change with other versions.

### Honest language

The project *follows the principles of* ALCOA+ and risk-based validation. It does not claim to be compliant with any regulation. Compliance is a property of a validated system operated by an organisation under its own procedures, and a portfolio project cannot have it. Saying this plainly is more credible than overclaiming.

## Trade-offs and rejected alternatives

| Choice | Why | What was rejected |
|---|---|---|
| Short documents kept current | Read and trusted | Long documents written once at the end |
| Matrix generated from test markers | Cannot drift from the tests | A hand-maintained spreadsheet |
| System card | It is a system, not a trained model | Model card |
| One ADR per decision, a page each | Low cost to write, high value later | One large design document that goes stale |
| State the tier with reasoning | The reasoning is what is examined | A bare label |

## What can go wrong

- **Documentation theatre.** Documents that exist to be counted. The test: did writing the document ever change the design? In this project the threat model produced the "no tools" decision and the family-exclusion rule came from writing down what "leakage" means.
- **Drift.** The code changes and the document does not. Generated artefacts and CI checks reduce this.
- **Overclaiming.** "Compliant", "secure", "validated". Avoided throughout.
- **Legal detail quoted wrongly.** Regulations change and have staged dates. The documents reference them at the level of principle and give the date checked.
- **Tier complacency.** "Mid" is a working assumption. Removing the human review step, or using the output directly for patient selection, would change it, and the system card says what would.

## Questions an interviewer is likely to ask

1. *What risk tier is your system and why? Why not low? What would make it high?*
2. *How does the EU AI Act classify systems? Where would this sit?*
3. *What is a traceability matrix? Show me one requirement traced through to its test.*
4. *Pick one ADR and defend it. What did you reject?*
5. *What does your system card say the system must not be used for?*
6. *What would be needed before this could be used on a real protocol?*
7. *How do you make sure humans stay in control?*
8. *Which decision would you change if you started again?* (Have a real answer ready from the build.)
