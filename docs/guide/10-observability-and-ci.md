# Chapter 10 — Operations: tracing, the run registry and the CI gate

## The problem this part solves

Three practical questions come up as soon as the system runs:

1. *This draft is wrong. Which step went wrong?* That needs a record of what happened inside one request.
2. *Last week the number was 91%. Now it is 86%. What changed?* That needs a record of exactly which configuration produced each result.
3. *Will this change make things worse?* That needs an automatic check before the change is merged.

Tracing answers the first, the run registry the second, and the continuous-integration gate the third.

## Concepts from first principles

### Observability: logs, metrics, traces

- A **log** is a line of text about one event.
- A **metric** is a number tracked over time (requests per minute, cost per draft).
- A **trace** follows one request through every step. It is made of **spans**: each span is one operation with a start time, a duration, attributes, and a parent. Together they form a tree: the request, inside it the retrieval, inside that the keyword query and the dense query, and so on.

For a language-model application the trace is the most useful of the three, because the usual question is "what exactly did the model see, and what did it return?".

### OpenTelemetry

**OpenTelemetry (OTel)** is the vendor-neutral standard for producing traces, metrics and logs. Code is instrumented once, and the data can be sent to any compatible backend using its wire protocol, **OTLP**. An **auto-instrumentor** is a package that adds spans for a library (LangGraph, the Bedrock client) without changes to your code.

For language-model spans there are agreed attribute names for the model, prompt, completion and token counts, so different tools can display them.

### Tracing backends

A backend stores and displays traces. Two self-hosted options were named in the brief, and their current requirements were checked:

| | Phoenix | Langfuse |
|---|---|---|
| Containers | One | Six or more (web, worker, Postgres, ClickHouse, Redis, object store) |
| Storage | SQLite or Postgres | Postgres + ClickHouse + Redis + S3-compatible store |
| Stated minimum | Small | 4 CPUs, 16 GB memory |
| Licence | Elastic License 2.0 (free to self-host; not an OSI open-source licence) | Open-source core |

### Latency percentiles

Average latency hides the bad cases. **p50** is the median: half of requests are faster. **p95** is the value 95% of requests beat. Users remember the slow ones, so p95 is reported next to p50.

### Reproducibility and a run registry

A result is **reproducible** if someone else can obtain it again. For this kind of system the result depends on the code, the prompts, the model and its parameters, the retrieval settings and the data. A **run registry** records all of these for every evaluation run, so any number in a report can be traced to its exact cause, and two runs can be compared knowing what differs.

### Continuous integration and regression gates

**Continuous integration (CI)** runs checks automatically on every proposed change. **GitHub Actions** is GitHub's CI service. A **regression** is a change that makes something worse. A **gate** is a check that blocks merging when it fails.

Ordinary tests are exact: 2 + 2 must be 4. Evaluation metrics are noisy: the same system can score 90.1% and 89.6% on two runs. A gate on a noisy number needs a **tolerance**, or it fails at random and people learn to ignore it.

### OIDC federation

CI needs AWS access for runs that call Bedrock. Storing long-lived AWS keys in GitHub is a risk. With **OpenID Connect (OIDC)** federation, GitHub proves its identity to AWS for each job and receives short-lived credentials for one narrowly scoped role. No secret is stored.

## How ClinScribe implements it

### Tracing

- OpenTelemetry in the API service, with auto-instrumentation for LangGraph and the Bedrock client, plus manual spans for retrieval, reranking, each verification stage and the guardrail call.
- Each span carries the draft ID and the run configuration hash, so a trace links to the registry and to audit events.
- Backend: **Phoenix**, one container, using the same Postgres. Langfuse's stack would cost more to run than the application itself and would bring in a Redis that the brief excludes. (Decision D5 in the plan.)
- The synopsis and retrieved text are public data, so full prompts are stored in traces. A real deployment with confidential synopses would need redaction, and the system card says so.

### Cost and latency

Token counts come back with every model response. Cost is computed from a versioned price table in configuration (prices change) and attached to the span and to the draft record. The evaluation report gives cost per section and p50/p95 latency for each model configuration, broken down by step.

### The run registry

Two tables:

- `run_config` — keyed by a hash of: prompt template hashes, model IDs and parameters, embedding model, keyword and dense settings, RRF constant, reranker and its cut-off, leakage settings, verification thresholds, guardrail version. The hash is the configuration's name.
- `eval_run` — one row per run: configuration hash, dataset version (a hash of the gold set and corpus manifest), split, Git commit, start and end time, metrics as JSON, cost, latency.

Per-item results are stored too, so two runs can be compared trial by trial, not only in aggregate.

A response cache keyed by (model, prompt, parameters) makes re-running an unchanged configuration free and exact.

### The CI gate

Two tiers, because calling real models on every commit would be slow, costly and unavailable to outside contributors.

**Tier 1 — every pull request, no credentials, a few minutes:**

- formatting, linting, type checks;
- unit tests (parser, unit conversion, RRF, deterministic checks, hash chain);
- integration tests against a Postgres container;
- a **smoke evaluation** on ten development trials using recorded model responses. It catches broken plumbing and any change in the deterministic parts;
- the audit-chain verification;
- the red-team suite's deterministic cases.

**Tier 2 — nightly and on demand, with Bedrock through OIDC:**

- the full development-set evaluation and the full red-team suite against real models;
- comparison with the stored baseline for the main branch;
- failure if any gated metric is worse than baseline by more than its tolerance, or below its absolute floor.

Thresholds are in the plan (section 6). The baseline is updated only by a deliberate, reviewed commit, so it cannot drift downwards unnoticed.

The test set is not used by the gate. It is run by hand for reports.

## Trade-offs and rejected alternatives

| Choice | Why | What was rejected |
|---|---|---|
| Phoenix | One container | Langfuse (heavier stack); a hosted tracing service (the brief asks for self-hosted) |
| Run registry in Postgres | Two tables; no new service | MLflow (excluded in the brief; built for training experiments) |
| Two-tier CI | Fast and free on every change; real models nightly | Real model calls on every commit; no model-based checks at all |
| Tolerance from measured noise | A gate people can trust | A fixed "must not drop" rule on a noisy metric |
| OIDC | No stored secrets | AWS access keys in repository secrets |

## What can go wrong

- **Recorded responses go stale.** A prompt change means the recordings no longer match. The smoke test detects a cache miss and fails with a clear message asking for re-recording.
- **Flaky gate.** Tolerances set tighter than the noise. They are set from repeated runs of an unchanged system.
- **Baseline creep.** Many small accepted drops add up. The floor values stop this.
- **Trace volume and cost.** Full prompts in every span grow the database. Retention is limited.
- **Forgotten configuration.** A setting that affects results but is not in the hash makes two different runs look identical. A test asserts that every field of the settings object is included.

## Questions an interviewer is likely to ask

1. *A user reports a bad draft. How do you debug it?*
2. *What is in a trace for one request? What is a span?*
3. *How do you track cost and latency? What does one draft cost, and where does the money go?*
4. *How would you reproduce a number from your evaluation report?*
5. *How does your CI gate deal with non-deterministic model output?*
6. *How does CI get AWS access? Why not access keys?*
7. *Why Phoenix over Langfuse? Why not MLflow?*

## As built: the quality gate

`evaluation/quality.py` measures ten figures on the reviewed files in `eval/`: how many thresholds the extractor reads, how many deliberate errors the code checks notice, false alarms, good claims wrongly removed, and the topic guesser's score on trials it was not tuned on. They need no database, network or model, and give the same answer every time, so the tolerance is zero. `tests/unit/test_quality_gate.py` compares them with `eval/baselines/quality.json` on every push.

- **Prompts.** Their effect cannot be measured for free. The gate stores each prompt's fingerprint next to the figures measured with it and fails when a prompt changes, until someone measures it again and records the result. It enforces that the step is not forgotten; it cannot check that the recorded result is honest.
- **Accepting a new figure** is deliberate: `python scripts/quality_gate.py --accept`, with the reason in the commit.
- **Not covered:** retrieval quality and the finished drafts. Those need the library and a model, and are measured by the evaluation commands.
- The checks themselves run in a shared pipeline ([golden-pipeline](https://github.com/MeKaustubh07/golden-pipeline)), which also scans for secrets and vulnerable dependencies and signs a record of each run on `main`.
