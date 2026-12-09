# ADR 0009: Choices made while building the drafting workflow

**Status:** accepted (week 3). Three of these differ from the implementation plan.

## 1. Search for the topic alone, not the topic plus the trial description

**Context.** The week 2 baseline searched with a topic phrase followed by the trial's title, conditions and interventions. The first run of the drafting workflow did the same.

**Measured.** For one example trial, 24 topics, 8 passages each (192 passages), counting how many passages were on the topic searched for (judged by the rule-based topic guesser, so approximate):

| Query | Passages on topic |
|---|---|
| Topic phrase + trial description | about 70 of 192 |
| Topic phrase alone | 168 of 192 |

With the description appended, a search for "written informed consent" returned passages about reduced ejection fraction: the description was longer than the topic and outweighed it, in both the search and the reranker.

**Decision.** The query is the topic phrase. The trial shapes the result in two other places: the filters (phase, intervention type) and the prompt, where the model reads the full description and chooses among the precedents.

**Consequence.** The week 2 and week 3 retrieval numbers were measured with the longer query, so they describe the retrieval machinery, not this workflow. The limits section of the week 2 report already said the workflow would build queries differently.

## 2. A score floor for "no precedent"

With topic-only queries the reranker's score separates clearly: on-topic passages scored above 0, and searches for topics absent from the corpus scored −7 and lower. A passage counts as evidence only at 0 or above, and a topic is drafted only if at least two trials stand behind its evidence. Trials are counted, not passages, because a criterion used word for word by many trials is stored as one passage with a support count.

The floor is specific to this reranker model and must be re-derived if the model changes. It was set from one example trial and will be checked against the labelled trials.

## 3. Structured output by tool calling

The plan named the provider's schema-constrained output. Whether the two models available on this account support it through the Converse API could not be confirmed (ADR 0007). Tool calling with a required tool is long established for these models and gives the same thing: the answer arrives as an object, and it is validated against the Pydantic class before use. An answer that fails validation fails that topic only.

## 4. Checkpointing deferred to week 6

The plan put checkpointing in Postgres in week 3. Its purpose is the pause for a human reviewer, which arrives in week 6. A draft takes under a minute and is cheap to repeat (answers are cached), so there is nothing yet worth resuming. The graph is compiled without a checkpointer for now.

## 5. One model call per topic

The plan said one call per *group* of topics. One per topic keeps each prompt short and on a single subject, lets a failure or an empty answer affect one topic, and makes the cost stop precise. The cost is repeated instructions: about 24 calls per draft. To be revisited if cost per draft is above the estimate.
