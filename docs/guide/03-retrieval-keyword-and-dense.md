# Chapter 3 — Retrieval, part 1: keyword search and dense search

## The problem this part solves

The drafting model must not write criteria from memory. It has to be shown real criteria from precedent trials and asked to work from them. Retrieval is the step that picks which passages to show.

The corpus is every atomic criterion from every heart-failure Phase 2/3 trial: about 23,000 short passages from 1,323 trials. The model can read perhaps 40 of them per drafting step. Retrieval chooses those 40. If the right passage is not among them, nothing later in the pipeline can recover it. This is why retrieval gets its own metric (recall@K) and its own baseline in week 2.

## Concepts from first principles

### Lexical (keyword) search and BM25

Keyword search scores a passage by the words it shares with the query. The simplest version counts shared words. That fails in two ways: common words ("patients", "with") dominate, and long passages win just by being long.

**TF-IDF** fixes the first problem. *Term frequency* (TF) is how often a word appears in the passage. *Inverse document frequency* (IDF) is a weight that is high for rare words and low for common ones. "Sacubitril" appears in few passages, so matching it is strong evidence. "Patients" appears in most, so matching it is worth almost nothing.

**BM25** ("Best Match 25", from the Okapi system of the 1990s) is TF-IDF with two corrections:

- **Saturation.** The tenth occurrence of a word adds much less than the first. A parameter `k1` (typically 1.2–2.0) controls how fast the score flattens.
- **Length normalisation.** Scores are scaled down for passages longer than average. A parameter `b` (typically 0.75) controls how strongly.

For one query term the score is roughly:

```
IDF(term) × tf × (k1 + 1) / (tf + k1 × (1 − b + b × passage_length / average_length))
```

and the passage score is the sum over query terms.

BM25 is strong exactly where clinical text is awkward: abbreviations and codes (`NT-proBNP`, `eGFR`, `NYHA`), drug names, and numbers. It is weak when the same idea is written in different words. "Reduced ejection fraction" and "LVEF ≤ 40%" share no terms.

### Postgres full-text search is not BM25

Postgres has built-in full-text search: text is turned into a `tsvector` (a list of normalised word stems with positions), queries into a `tsquery`, and a GIN index makes matching fast. Its ranking functions `ts_rank` and `ts_rank_cd` use term frequency and proximity but **do not use IDF across the corpus**, so they are not BM25. People often say "Postgres BM25" loosely. An interviewer who knows search will check whether you know the difference.

### Dense search and embeddings

An **embedding model** turns a piece of text into a list of numbers (a vector), for example 1,024 numbers. The model is trained so that texts with similar meaning land close together. "Reduced ejection fraction" and "LVEF ≤ 40%" end up near each other even with no shared words.

Closeness is usually measured by **cosine similarity**: the cosine of the angle between two vectors, from −1 to 1. If vectors are scaled to length 1, cosine similarity equals the dot product.

Dense search embeds the query, then finds the passages whose vectors are closest. Its weaknesses mirror BM25's strengths. Embeddings blur exact tokens: "LVEF ≤ 40%" and "LVEF ≥ 40%" are almost identical vectors, though they mean opposite things. Rare drug names and codes may be poorly represented.

### pgvector, exact search and approximate search

**pgvector** is a Postgres extension that adds a `vector` column type and distance operators (`<=>` for cosine distance). With no index it compares the query to every row. That is **exact** search: perfect recall, cost proportional to the number of rows.

For millions of rows that is too slow, so people add an **approximate nearest neighbour (ANN)** index. **HNSW** (Hierarchical Navigable Small World) builds a layered graph and walks it greedily towards the query. **IVFFlat** clusters the vectors and searches only the nearest clusters. Both trade a little recall for a lot of speed.

### Hybrid search

Run both searches and combine the results. Each covers the other's blind spot. How the two lists are combined is the subject of the next chapter.

## How ClinScribe implements it

- **Unit of retrieval:** one atomic criterion (a "passage"), with its trial ID, inclusion/exclusion type, and position. Passages are short, so no chunking strategy is needed. This is a real simplification compared with retrieval over long documents.
- **Keyword leg:** two implementations behind one `KeywordRetriever` interface. One uses Postgres full-text search. The other builds a true BM25 index in memory at start-up (the corpus is small enough). Week 2 measures both on the same queries and keeps the better one. The loser stays in the repository as a recorded ablation.
- **Dense leg:** embeddings stored in a `passage_embedding` table keyed by passage and embedding-model name, so a local development model and the Bedrock model can coexist. Embeddings are computed once and cached by content hash.
- **Exact search, no ANN index.** 23,000 vectors of 1,024 dimensions take roughly 100 MB and a full scan takes milliseconds. An HNSW index would add tuning parameters and a recall loss for no benefit. The plan records the row count at which this should be revisited (around 500,000).
- **Query construction:** the query is not the whole synopsis. The workflow issues one query per *facet* (for example "cardiac function threshold", "renal function", "background therapy"), built from the synopsis fields. Chapter 5 covers this.
- **Tokenisation care:** the keyword leg keeps hyphenated terms and symbols that matter (`NT-proBNP`, `≥`). Default tokenisers split or drop them.

## Trade-offs and rejected alternatives

| Choice | Why | What was rejected |
|---|---|---|
| Postgres for both legs | One database to run, back up and deploy | OpenSearch (a second system; serverless version has a high minimum cost), a dedicated vector database |
| Exact dense search | Perfect recall, nothing to tune at this size | HNSW from day one |
| Passage = atomic criterion | Citations can point to an exact sentence | Whole-trial chunks (citations become vague), fixed-size token windows (cut criteria in half) |
| General-purpose embedding model | Available on Bedrock, cheap, good enough to measure | Fine-tuning a biomedical embedding model (weeks of work, and the baseline may show it is not needed) |

## What can go wrong

- **Leakage.** If the target trial is in the index, retrieval returns the answer. Chapter 4 covers the leave-one-out filter and the sister-trial problem.
- **Boilerplate dominance.** "Written informed consent" and "pregnancy" appear in hundreds of trials and can crowd out specific criteria. Retrieval per facet, and de-duplication of near-identical passages, reduce this.
- **Operator blindness in dense search.** "≤ 40%" versus "≥ 40%". Retrieval is allowed to return both; the verification gate (chapter 6) is what checks operators.
- **Tokeniser damage.** A stemmer that turns "NYHA class III–IV" into unhelpful tokens, or strips "≥".
- **Embedding-model mismatch.** Querying with one model against vectors made by another returns noise. The table key includes the model name to make this impossible to do by accident.

## Questions an interviewer is likely to ask

1. *Explain BM25. What do `k1` and `b` do?*
2. *Is Postgres `ts_rank` BM25? What is missing?* (IDF.)
3. *Why hybrid? Give one query where BM25 wins and one where dense wins in your data.*
4. *Why no vector index? When would you add one, and which?*
5. *How did you choose what a "chunk" is?*
6. *How would this change at 10 million passages?* (ANN index, pre-filtering by metadata, possibly a dedicated search service; measure recall loss against exact search.)
7. *How do you know retrieval is good?* (Recall@K against held-out criteria, measured before any generation exists.)
