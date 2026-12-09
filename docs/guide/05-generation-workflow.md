# Chapter 5 — Generation: the drafting workflow

## The problem this part solves

Retrieval has found precedent criteria. Something now has to turn a short synopsis plus those precedents into a draft section: choose which criteria apply, adapt wording to this trial, sort them into inclusion and exclusion, and attach the passage each one came from. That needs language understanding, so a language model does it. The engineering problem is to get that from a model in a form that code can check, at a known cost, and in a way that can be reproduced.

## Concepts from first principles

### Large language models, tokens and cost

A **large language model (LLM)** predicts the next piece of text given the text so far. Text is measured in **tokens**, pieces of roughly three-quarters of an English word. Providers charge per million input tokens and per million output tokens, and output is several times dearer. Cost and latency are therefore engineering quantities you can estimate before running anything.

**Temperature** controls randomness. At 0 the model picks the most likely continuation each time, which is as repeatable as these systems get. It is still not guaranteed identical between runs.

### Retrieval-augmented generation (RAG)

Put the retrieved passages in the prompt and instruct the model to answer from them. The model supplies language skill; the passages supply facts. RAG reduces invention but does not eliminate it, which is why chapter 6 exists.

### Amazon Bedrock

**Amazon Bedrock** is the AWS service that offers models from several providers behind one API, billed to an AWS account, with AWS access control and logging. Three terms matter:

- **Model ID**: the name of a model, for example `anthropic.claude-haiku-5-5`.
- **Inference profile**: a routing name that lets AWS serve the request from one of several regions, for example `us.anthropic.claude-haiku-5-5` (United States regions) or `global.…`. The current models can only be called through a profile in most regions.
- **Converse API**: one request format that works across models, so switching model is a configuration change.

### Structured output

Free text is hard for code to use. **Structured output** means the model must return data matching a schema, for example:

```json
{"criteria": [
  {"kind": "inclusion",
   "text": "Left ventricular ejection fraction ≤ 40%",
   "cited_passage_ids": ["NCT01234567:inc:3"],
   "adapted": false}
]}
```

There are three ways to get it, in increasing reliability:

1. Ask for JSON in the prompt and hope. Output sometimes fails to parse.
2. **Tool calling**: describe a "function" with a parameter schema and have the model "call" it. The arguments come back as JSON.
3. **Constrained decoding** (now offered natively as "structured outputs"): the provider restricts the model, token by token, to outputs that fit the JSON Schema. The result always parses and always fits the schema.

A schema guarantees *shape*, never *truth*. A perfectly formed object can cite the wrong passage.

**Pydantic** is the Python library that defines such schemas as classes and validates data against them. The same class produces the JSON Schema sent to the model and validates what comes back.

### Workflows versus agents

- A **workflow** is a fixed sequence of steps decided by the developer. Model calls happen at specific steps.
- An **agent** is a loop in which the model itself decides what to do next and which tools to call, until it decides it is finished.
- A **multi-agent system** has several such loops handing work to each other.

Agents suit tasks whose steps cannot be known in advance. They are harder to test, cost a variable amount, and can fail in more ways. If you can draw the flowchart beforehand, a workflow is the better engineering choice. Drafting an eligibility section has a known flowchart.

### LangGraph

**LangGraph** is a Python library for writing such flows as a **graph**: *nodes* are functions, *edges* say which node runs next, and a shared *state* object is passed along and updated. It supports conditional edges (branching), bounded loops, **checkpointing** (saving state after each node so a run can resume) and **interrupts** (pausing for a human). It can express both workflows and agents. ClinScribe uses it for a workflow.

### Prompt hashing

The prompt text is part of the program. A **prompt hash** (SHA-256 of the template) identifies exactly which wording produced a result, the way a Git commit identifies code.

## How ClinScribe implements it

### The graph

```
validate_synopsis → plan_facets → retrieve → rerank → draft
      → verify (chapter 6) → [repair once, if a facet has nothing supported]
      → assemble under M11 headings → persist + audit event → wait for reviewer
```

As built in week 3 the graph is `validate → plan_facets → retrieve → draft → assemble`; verification and the reviewer pause join it in weeks 4 and 6. Reranking happens inside `retrieve`. The choices that differ from the plan are in ADR 0009.

Only three nodes call a language model: `plan_facets` (optionally), `draft`, and the entailment step inside `verify`. Everything else is ordinary code.

- **`validate_synopsis`** checks the input against a Pydantic model (indication, phase, intervention, population, primary endpoint) and length limits, and applies the input guardrail.
- **`plan_facets`** decides what the section must cover. It starts from a fixed checklist of facets for heart-failure trials (age, diagnosis and duration, ejection fraction, functional class, natriuretic peptides, background therapy, renal function, potassium, blood pressure, recent cardiac events, pregnancy and contraception, consent and others). The model may add facets specific to the synopsis. A fixed base list makes structural completeness testable.
- **`retrieve`** and **`rerank`** run per facet (chapters 3 and 4).
- **`draft`** makes one model call per facet (the plan said per group; see ADR 0009). The prompt contains the synopsis, the passages for those facets in a delimited block with their IDs, and the rules: use only the passages, cite passage IDs, set `adapted: true` if any number or wording was changed to fit the synopsis, and return an empty list for a facet with no suitable precedent.
- **`assemble`** places criteria under the template headings, numbers them, and adds the refusal notes.

### The refusal path

For any facet where retrieval found too little (chapter 4) or the model returned nothing, the draft states: "No supported precedent found for: [facet]". If most facets fail, the whole draft is refused with an explanation. A visible gap is better than a confident invention.

### The provider interface

```python
class LLMProvider(Protocol):
    def generate(self, messages, schema: type[BaseModel], config: ModelConfig) -> LLMResult: ...
```

`LLMResult` carries the parsed object, token counts, latency, cost and the model ID. Implementations: Bedrock (Converse API; structured output by a required tool call), a **caching** wrapper that stores answers in the database so a repeated request costs nothing, and a **fake** provider that returns recorded responses, used by unit tests and by the CI smoke evaluation so they need no credentials and cost nothing.

### Two model configurations

The same test set is run with two configurations, a mid-tier and a small-tier model, to show quality against cost and latency. At current list prices the small model is about twenty times cheaper per token. Whether it is good enough is an empirical question the report answers.

## Trade-offs and rejected alternatives

| Choice | Why | What was rejected |
|---|---|---|
| Deterministic workflow | Testable, bounded cost, reproducible, explainable | A free-running agent; a multi-agent "planner / writer / critic" design |
| LangGraph | Checkpointing, the human pause, and tracing hooks come ready-made; widely used | Plain Python functions (fewer dependencies, but those features would be rebuilt by hand) |
| Native structured output | Always valid; no retry-on-parse-error logic | Forced tool calls (not available on some current models), JSON-by-prompt |
| Draft per facet group | Smaller prompts, parallel calls, a failure affects one group | One giant call (cheaper in overhead, but long outputs drift and one failure loses everything) |
| Passage IDs as citations | Checkable by code | The provider's built-in citation feature (cannot be combined with structured output, and ties the design to one provider) |

When *would* an agent be right? If the system had to decide for itself whether to search the literature, query a safety database, or ask the user a question. That is a plausible later version. It is not this one.

## What can go wrong

- **Valid shape, wrong content.** Handled by verification.
- **The model ignores "use only the passages"** and writes from memory. Caught because a claim without a valid citation fails stage 1 of the gate.
- **Silent adaptation.** The model changes 40% to 35% and leaves `adapted: false`. Caught by the number check.
- **Schema limits.** Constrained decoding supports a subset of JSON Schema and has limits on optional fields. The schemas are kept flat and small.
- **Model retirement.** Model IDs are withdrawn on a published schedule. The ID lives in configuration and in the run registry, never in code.
- **Local model weakness.** Small local models are poor at structured output. They are for wiring and plumbing, not for judging quality.
- **Non-determinism.** Two runs can differ slightly even at temperature 0. Evaluation reports confidence intervals, and responses are cached by a hash of model, prompt and parameters so a re-run of the same configuration is exact.

## Questions an interviewer is likely to ask

1. *Why a workflow and not an agent? When would you switch?*
2. *Why LangGraph if the flow is fixed?*
3. *How do you guarantee the output parses? What does that guarantee not cover?*
4. *Walk me through one request: which steps call a model, and what does each cost?*
5. *What happens when there is no evidence?*
6. *How do you change model? What breaks?*
7. *How do you test code that calls a language model?* (Fake provider with recorded responses for unit tests; an evaluation set for behaviour.)
