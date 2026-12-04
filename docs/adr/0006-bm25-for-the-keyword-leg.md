# ADR 0006: True BM25 for the keyword leg

**Status:** accepted (week 2), decided by measurement

## Context
The plan left open which keyword search to use: Postgres full-text search, whose ranking has no inverse document frequency and so is not BM25, or an in-memory BM25 index. Both were built behind the `KeywordRetriever` interface and measured on the same 200 development trials and 1,171 reference facts, with the target trial and its family removed from the index.

## Result

| Keyword search | Exact recall@10 | Exact recall@50 | Median latency |
|---|---|---|---|
| Postgres full-text | 0.263 | 0.499 | 339 ms |
| BM25 in memory | 0.319 | 0.602 | 13 ms |
| Paired difference (BM25 minus Postgres) | +0.056 [+0.024, +0.088] | +0.103 [+0.074, +0.132] | |

Both intervals exclude zero. Inside the hybrid retriever the advantage holds: +0.035 at 10 and +0.060 at 50.

## Decision
Use the in-memory BM25 index as the keyword leg. Keep the Postgres implementation in the repository as the recorded comparison.

## Why
Better recall and about 25 times lower latency. The likely reasons: BM25 weights rare terms such as drug names and "NT-proBNP" above common ones, and its tokeniser keeps hyphenated terms and comparison symbols that the Postgres English configuration splits or drops. The Postgres query is slow because the long OR query matches most of the corpus and every match is then ranked.

## Consequences
- The index is built at start-up (about half a second for 24,000 passages) and lives in memory. That is fine at this size and would need revisiting above a few million passages.
- A new or changed passage is not searchable by keyword until the index is rebuilt. Ingestion is a batch job, so the application rebuilds on start.
- The measurement uses automatic labels on numeric criteria only. It will be re-checked against human labels in week 5.
