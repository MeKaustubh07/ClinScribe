# ADR 0007: Drafting models are Claude Sonnet 4.6 and Claude Haiku 4.5

**Status:** accepted (before week 3). Replaces decision D2 in the implementation plan.

## Context
The plan compared two model configurations on the same test set: a mid-tier model (Sonnet 5.5) and a small one (Haiku 5.5).

Tested in the cloud console on 4 December 2026, on the account this project uses:

| Model | Result |
|---|---|
| Claude Haiku 5.5 | Refused: "not available for this account" (HTTP 403) |
| Claude Haiku 4.5 | Works |
| Claude Sonnet 4.6 | Works |

The newest models are restricted on this account type. This is an account-level limit, not a configuration error.

## Decision
- Configuration A ("quality"): Claude Sonnet 4.6 drafts.
- Configuration B ("economy"): Claude Haiku 4.5 drafts.
- Haiku 4.5 runs the in-pipeline entailment check in both. Sonnet 4.6 is the offline judge.

Model identifiers and inference profiles are configuration values, recorded with every run in the run registry.

## Why
- It keeps the comparison the plan intended: a stronger and a cheaper model from one family, on Amazon Bedrock.
- Both are confirmed to work, so week 3 is not blocked.

## Consequences
- **Cost is higher than planned.** Haiku 4.5 lists at $1 / $5 per million input / output tokens, ten times Haiku 5.5. The Sonnet 4.6 price has not been re-checked against the price list and must be before its first run. Estimated cost per drafted section: about $0.06 (B) and $0.18 (A), against $0.006 and $0.12 in the plan.
- To stay within budget: development and tuning use configuration B with a response cache; configuration A is used for the final test-set comparison and for judging; every evaluation run has a maximum-cost stop.
- Whether these older models support schema-constrained output through the Converse API is unverified. The provider will try it and fall back to tool-based structured output, and the report will state which was used.
- Whether account credits cover these marketplace-billed models is still unverified; the billing page will show it after the first calls.
- An inexpensive third configuration from another vendor may be added if it is available on the account. It is optional.
