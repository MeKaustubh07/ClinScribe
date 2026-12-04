# ADR 0005: Sydney region, and local models for reranking and development embeddings

**Status:** accepted (week 2). Supersedes the region and reranker choices in the implementation plan.

## Context
The plan assumed the US East (N. Virginia) region, where every Bedrock model it uses is offered, including a managed reranking model.

The cloud account used for this project turned out to be fixed to one region, Asia Pacific (Sydney), by an account-level rule that cannot be changed without irreversible account upgrades that also remove the spending cap. Checked against the provider's documentation on 4 December 2026:

| Needed | In Sydney |
|---|---|
| The two drafting models | Yes, through cross-region inference profiles, at the same list price through the global profile |
| Titan text embeddings | Yes |
| Guardrails (denied topics, content filters) | Yes. The contextual grounding check is unconfirmed and will be tested in week 4 |
| A managed reranking model | No, and the account rule blocks calling one in another region |

## Decision
1. Use the Sydney region (`ap-southeast-2`) for everything. The region is one setting.
2. Call the drafting models through the global inference profile.
3. Run the reranker inside the application, using an open-source cross-encoder executed with ONNX Runtime (the `fastembed` library). No managed reranker.
4. Provide a local embedding model through the same library, alongside the Bedrock one, both behind the `Embedder` interface. Vectors are stored per model, so the two can be compared on the same test.

## Why
- It keeps the spending cap, which matters more for a personal project than region choice.
- ONNX Runtime avoids a deep-learning framework of about 2 GB in the container image.
- A local embedding model lets the whole retrieval evaluation run with no cloud account, which makes the baseline reproducible by anyone who clones the repository and lets CI exercise real embeddings if wanted.
- The reranker and embedder remain interfaces, so a managed service can replace either by configuration if the account situation changes.

## Alternatives rejected
- **Upgrade the account to unlock other regions.** Irreversible, removes the spending cap, and still requires editing an account rule.
- **An external reranking API from another vendor.** Adds a second vendor, a second secret and data leaving the cloud account. Kept as a possible later comparison.
- **No reranker.** Decided by measurement in week 3, not assumed.

## Consequences
- Reranking uses the application's own CPU, so it is slower than a managed service and the deployed container needs more memory. Latency and memory are measured in week 3 and the cost estimate is updated then.
- Whether every service in the week 7 deployment is available on this account type is unverified and must be checked before that week. The fallback is the single-server option in the plan.
- Whether account credits cover the drafting models (billed through a marketplace) is unverified.
