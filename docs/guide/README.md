# The ClinScribe guide

A chapter-by-chapter explanation of the system, written to be read before any code exists. Each chapter covers one part, in the order someone would learn it, and has the same six sections:

1. the problem this part solves;
2. the concepts, from first principles;
3. how ClinScribe implements it;
4. the trade-offs, and the alternatives rejected;
5. what can go wrong;
6. the questions an interviewer is likely to ask.

| # | Chapter | Main concepts |
|---|---|---|
| 1 | [The domain](01-the-domain.md) | Trial phases, protocols, eligibility criteria, ICH M11, the registry, heart-failure vocabulary |
| 2 | [Ingestion and parsing](02-ingestion-and-parsing.md) | Pagination, retries, idempotency, content hashing, provenance, atomic statements, unit normalisation |
| 3 | [Retrieval 1: keyword and dense search](03-retrieval-keyword-and-dense.md) | TF-IDF, BM25, embeddings, cosine similarity, pgvector, exact versus approximate search |
| 4 | [Retrieval 2: fusion, reranking, leakage](04-retrieval-fusion-reranking-leakage.md) | Reciprocal Rank Fusion, cross-encoders, metadata filters, leave-one-out, trial families |
| 5 | [Generation](05-generation-workflow.md) | Tokens, RAG, Bedrock, structured output, workflows versus agents, LangGraph |
| 6 | [Verification](06-verification.md) | Atomic claims, entailment, deterministic checks, the three-way verdict, guardrails |
| 7 | [Human review and the audit trail](07-human-review-and-audit-trail.md) | Human-in-the-loop, ALCOA+, append-only logs, hash chains, least privilege |
| 8 | [Evaluation](08-evaluation.md) | Gold sets, precision and recall, LLM-as-judge, Cohen's kappa, bootstrap intervals |
| 9 | [Security and red-teaming](09-security-and-red-teaming.md) | Prompt injection, retrieval poisoning, threat modelling, attack success rate |
| 10 | [Operations](10-observability-and-ci.md) | Traces and spans, OpenTelemetry, the run registry, regression gates |
| 11 | [Deployment](11-deployment-on-aws.md) | Containers, infrastructure as code, CDK, IAM, cost and budget alarms |
| 12 | [Governance and documentation](12-governance-and-documentation.md) | Risk tiers, the EU AI Act, validation, traceability, ADRs, system cards |

## How to use it

Read a chapter, then close it and answer its interview questions aloud. Where you cannot, reread that section. After a part is built, come back and replace the general examples in your answers with real ones from the code and the evaluation report: an actual claim the gate caught, an actual number before and after the reranker.

Facts about external services (API limits, model names, prices) were checked on 2 December 2026 and will change. The implementation plan lists what was verified and what was not.

Trial data comes from ClinicalTrials.gov, a service of the US National Library of Medicine. ClinScribe is not for clinical use.
