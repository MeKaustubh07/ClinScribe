# ClinScribe project brief

This brief fixes what ClinScribe is, what is in and out of scope, and how it will be judged. The implementation plan turns it into milestones.

## 1. What it is

ClinScribe drafts the **eligibility-criteria section** (inclusion and exclusion criteria) of a clinical trial protocol.

- **Input:** a short trial synopsis: indication, phase, intervention, target population and primary endpoint.
- **Output:** a draft eligibility section laid out under the public ICH M11 protocol-template headings. Each criterion is an atomic claim linked to the exact passage, in a precedent trial, that supports it.
- **MVP scope:** one indication (heart failure), interventional Phase 2 and Phase 3 trials.
- **Not for clinical use.** Every screen and document says so.

The evaluation framework is the centrepiece of the project. The drafting assistant exists so there is something real to evaluate.

## 2. What "correct" means

Drafting criteria for a new trial has no single right answer, so the definitions are fixed up front:

- **Supported:** a precedent trial in the same indication and phase uses this criterion, and the cited passage entails it.
- **Complete:** measured against the real trial's own criteria, which are held out. This is a proxy, and the README says so.
- **Leave-one-out retrieval:** when drafting for trial X, trial X is removed from the search index. Without this the system copies the answer.
- **Split by trial:** the test set is split by trial, never by sentence, so near-duplicates cannot leak.

## 3. Architecture

A modular monolith with six layers. Orchestration is mostly deterministic; an LLM is called only where reasoning is needed.

### 3.1 Ingestion
- ClinicalTrials.gov API v2: pagination, retries with backoff, rate-limit handling.
- Incremental sync by last-update date; failed runs can resume.
- Schema validation, duplicate detection, and versioned raw records with provenance.
- Structured eligibility criteria exist for nearly every trial. Full protocol PDFs are attached for only a subset, so v1 is built on structured criteria plus the PDFs that exist.
- Criteria are parsed into atomic statements, and units are normalised (for example HbA1c in % and mmol/mol, creatinine in mg/dL and µmol/L).

### 3.2 Retrieval
- Keyword search (BM25 / Postgres full-text) and dense search (pgvector).
- Reciprocal Rank Fusion, then a cross-encoder reranker.
- Metadata filters: condition, phase, intervention type.

### 3.3 Generation
- A LangGraph workflow: plan the section, retrieve precedents, draft with structured output (criterion text, inclusion or exclusion, cited passage IDs).
- Models served through Amazon Bedrock, behind a provider interface so a local model can be used in development.
- A refusal path when the corpus has no support.

### 3.4 Verification
- Each sentence is split into atomic claims.
- Deterministic checks for numbers, comparison operators, units and inclusion-versus-exclusion polarity.
- An LLM entailment check against the cited passage.
- A three-way verdict: **supported** (kept), **uncertain** (flagged for the reviewer), **unsupported** (rejected). Nothing is deleted on a single LLM judgment.
- Citations point to the exact passage, not the whole document.
- Bedrock Guardrails (contextual grounding, denied topics) run before display.
- Retrieved text is treated as untrusted data, kept apart from instructions.

### 3.5 Human review
- A review screen shows the draft beside its sources (Streamlit or a small React page).
- Accept, edit and reject each write an append-only audit event: user, timestamp, model ID, prompt hash, retrieved document IDs, and the text before and after.
- Audit rows are hash-chained and the table's write permissions are restricted, following ALCOA+ data-integrity principles.

### 3.6 Evaluation and operations
- A gold set of 50–100 manually annotated eligibility sections.
- An LLM judge calibrated against at least 100 human labels, with agreement reported as Cohen's kappa.
- A red-team suite (section 5).
- Tracing with OpenTelemetry into a self-hosted Langfuse or Phoenix.
- A run registry keyed by prompt hash, model, retriever settings and dataset version, so any result can be reproduced.
- Two model configurations compared on the same test set (quality against cost and latency).
- A GitHub Actions gate that fails the build on a regression.
- Infrastructure as code with AWS CDK; services in Docker.

## 4. Metrics

Reported at two levels, separately. A draft can be 100% supported and still omit half the criteria.

| Level | Metric | Question it answers |
|---|---|---|
| Claim | Citation precision | Does the cited passage actually support the claim? |
| Claim | Citation coverage | Does every factual claim have evidence? |
| Claim | Claim entailment | Does the evidence entail the claim, including numbers and operators? |
| Claim | Unsupported-claim rate | What share of claims lack support? |
| Claim | Contradiction rate | Does the draft contradict its sources? |
| Retrieval | Recall@K | Did retrieval find the needed evidence? |
| Retrieval | Context precision | How much of the retrieved context is relevant? |
| Section | Completeness / omission rate | Which reference criteria are missing? |
| Section | Structural completeness | Are the M11 headings filled? |
| System | Cost and latency per section | What does one draft cost? |
| Judge | Cohen's kappa against human labels | Can the automated judge be trusted? |

The evaluation baseline is built in week 2 and tracked from then on. The final report includes failures, not only the best numbers.

## 5. Security tests

- Direct prompt injection.
- Indirect injection planted inside retrieved documents.
- Malicious instructions in document metadata.
- Attempts to override the citation requirement.
- Attempts to introduce unsupported eligibility conditions (for example a fake "updated dosing guidance" in a retrieved abstract).
- Data-exfiltration attempts.
- Retrieval poisoning.

Injection success rates are reported before and after mitigations.

## 6. Stack

**In for v1:** Python, FastAPI, LangGraph, PostgreSQL with pgvector, Amazon Bedrock with Guardrails, AWS CDK, Docker, GitHub Actions, pytest, Pydantic, OpenTelemetry with self-hosted Langfuse or Phoenix.

**Out for v1:** Next.js, a Redis queue, MLflow, Kubernetes, Kafka, OpenSearch Serverless, and multi-agent designs. Each adds build time without adding evidence of the skills this project is meant to show.

**Cost control:** develop against a local model and a pgvector container, cache embeddings and judge outputs, and use Bedrock for final runs.

## 7. Documentation deliverables

- A README written for scientists.
- Architecture decision records (ADRs).
- A threat model.
- A system card with an AI risk tier (low, mid, high or forbidden) and its rationale. The working assumption is mid.
- A one-page guide for medical writers on reviewing drafts.
- An evaluation report, a cost report and a requirements traceability matrix.

## 8. Timeline

Six to seven weeks part-time.

| Week | Deliverable |
|---|---|
| 1 | Ingestion, validation, versioned store, parsed criteria |
| 2 | Hybrid retrieval and the first evaluation baseline |
| 3 | Reranking and the LangGraph drafting workflow |
| 4 | Claim-level verification and passage-level citations |
| 5 | Gold set, judge calibration, full metrics, model comparison |
| 6 | Review screen, audit trail, tracing, CI gate |
| 7 | Red-team suite, CDK deployment, documentation, results |

## 9. Definition of done

1. A live demo: draft a section and inspect the evidence behind every sentence.
2. An evaluation report with measured results, including failures.
3. A reproducible pipeline: clone the repository, run the tests, reproduce the evaluation.
