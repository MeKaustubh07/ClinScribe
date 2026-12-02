# Chapter 2 — Ingestion and parsing

## The problem this part solves

Everything downstream depends on the corpus. If a record is silently missing, duplicated, out of date or mangled, retrieval and evaluation are wrong in ways that are very hard to see later. Ingestion gets the registry data into the database reliably and repeatably, keeps a record of exactly what was fetched and when, and turns each trial's block of eligibility text into individual, citable, structured criteria.

## Concepts from first principles

### APIs, pagination and tokens

An **API** (application programming interface) lets a program request data over the web. Large results are returned in pages. ClinicalTrials.gov API v2 uses **cursor pagination**: each response includes a `nextPageToken`, and you send it back as `pageToken` to get the next page. When no token is returned, you have everything. A cursor is safer than "page 3 of 14" because the data can change while you read it.

### Retries, backoff and rate limits

Network calls fail. A client should **retry** temporary failures (timeouts, HTTP 5xx, HTTP 429 "too many requests") and should wait longer after each failure: **exponential backoff**, with a little randomness (**jitter**) so that many clients do not retry in step. It should not retry permanent errors such as HTTP 400.

A **rate limit** is the maximum request rate a server allows. The registry does not publish one in its API specification, so the client limits itself to about one request per second and honours `Retry-After` if it is ever told to slow down.

### Idempotency and resumability

An operation is **idempotent** if doing it twice has the same effect as doing it once. If ingestion is idempotent, a crashed run can simply be run again. **Resumable** means it continues from where it stopped, by saving the cursor after each page.

### Incremental sync

Fetching everything every day is wasteful. Each record has a last-update date, so a sync can ask only for records updated since the previous successful run.

### Schema validation

Data from outside is checked against an expected shape before use. A record that fails is set aside with the reason (**quarantined**), not dropped and not allowed to crash the run.

### Content hashing, versioning and provenance

A **content hash** is the SHA-256 fingerprint of a record's canonical bytes. Two uses: if the hash is unchanged, the record is unchanged and can be skipped; and the hash is a permanent name for *that exact version*.

Registry records are edited over time. **Versioning** means keeping every version seen, never overwriting. **Provenance** is the record of where each piece of data came from: source address, API version, the registry's own data timestamp, fetch time and the ingestion run. With these, a result from March can be reproduced in June even though the registry has moved on.

### Atomic statements

The registry's eligibility field is one block of lightly marked-up text:

```
Inclusion Criteria:

* Men or women aged more than 18 years
* LVEF ≥ 30% and ≤ 45% or for patients with a LVEF \> 45%:

  * an increased left ventricular end-diastolic size ...
```

To cite and check criteria one at a time, the block must be split into individual statements, each tagged inclusion or exclusion, with nesting preserved (a sub-bullet depends on its parent).

### Unit normalisation

The same quantity is written in different units in different countries. Creatinine is in mg/dL in the United States and µmol/L in Europe (multiply by 88.4). Without converting to one canonical unit, "≤ 2.5 mg/dL" and "≤ 221 µmol/L" look like different criteria when they are the same.

## How ClinScribe implements it

### Verified facts about the API (2 December 2026)

| Fact | Value |
|---|---|
| Base | `https://clinicaltrials.gov/api/v2`, version 2.0.5 |
| Page size | Default 10; maximum 1,000 (larger values are reduced to 1,000) |
| Pagination | `pageToken` / `nextPageToken` |
| Filtering | `filter.advanced` with expressions such as `AREA[Phase]PHASE2`, and `AREA[LastUpdatePostDate]RANGE[2026-01-01,MAX]` |
| Refresh | Daily, Monday to Friday; `/version` returns a `dataTimestamp` |
| Rate limit | Not documented officially |
| Eligibility field | `protocolSection.eligibilityModule.eligibilityCriteria`, a markup string |
| Protocol documents | `documentSection.largeDocumentModule.largeDocs[]` with `hasProtocol` and `filename` |
| Bulk alternative | A full zip download of all records exists |
| Terms | Free to use and redistribute with attribution, the processing date shown, and modifications described |

The whole target corpus is 1,323 records, about 3 MB. At the maximum page size that is **two requests**. The pagination, retry and resume logic is still built and tested properly, using a small page size and a simulated server that fails on purpose, because the engineering is the point and the corpus will grow when a second indication is added.

### Pipeline

1. **Fetch.** An HTTP client with timeouts, retries with backoff and jitter, a self-imposed rate limit, and a descriptive user-agent. Each page's cursor is saved to the `ingest_run` row.
2. **Validate.** Each record is parsed into a Pydantic model covering only the fields the project uses. Failures go to a quarantine table with the error.
3. **Store raw.** The untouched JSON is saved in `raw_study` keyed by NCT ID and content hash. An existing hash means "unchanged, skip". A new hash for a known trial is a new version.
4. **Derive.** A `trial` row is built from the latest version: conditions, phases, intervention types, sponsor, dates, whether heart failure is a named condition, and a `family_id` (normalised sponsor plus normalised intervention names) used for leakage control.
5. **Parse criteria.** A rule-based parser:
   - undoes the markup escapes (`\>` becomes `>`);
   - finds the inclusion and exclusion headings, in their many spellings;
   - splits on bullets and numbering, keeping parent–child links;
   - records each statement's character offsets in the original text, so a citation can be shown highlighted in context.
6. **Extract facts.** A second rule-based step finds `(variable, operator, value, unit)` in each statement using a small dictionary of heart-failure variables and their synonyms, and converts to canonical units.
7. **Embed.** New or changed passages are embedded (chapter 3) and cached by content hash.

Every passage gets a stable, readable ID such as `NCT01234567:inc:3`, tied to the raw version's hash.

### What the rules cannot parse

About 3% of records have no bullets and about 2% lack one of the headings. For these the parser falls back to sentence splitting and marks the passages as low-confidence. A language-model parser is deliberately not the default: a deterministic parser gives the same passage IDs on every run, which citations and the gold set depend on. The share of records that needed the fallback is a reported number.

### Protocol PDFs

194 trials have one. Their role in v1 is limited (decision D7 in the plan): a time-boxed study on a sample, comparing the registry summary with the full protocol's eligibility section to measure how much the summary leaves out. They are not committed to the repository, since sponsors may hold copyright.

### Reproducibility

The registry changes daily, so someone cloning the repository next year would fetch different data. The exact snapshot used for the reported results is published as a release file with a manifest (NCT IDs, content hashes, the registry's data timestamp), with attribution as the terms require.

## Trade-offs and rejected alternatives

| Choice | Why | What was rejected |
|---|---|---|
| Keep raw JSON, derive everything else | Parsers improve; re-deriving needs no re-fetch | Storing only parsed fields |
| Rule-based parsing | Deterministic, free, stable IDs, testable | LLM parsing as the default (variable output, cost, unstable IDs) |
| API with a targeted query | Small, incremental, shows real client engineering | The bulk zip (hundreds of thousands of records to get 1,323) |
| Hand-written conversion table for about fifteen variables | Each factor is visible and unit-tested; some conversions depend on the molecule, which generic libraries do not know | A general units library alone |
| Postgres JSONB for raw records | One database | A separate object store in v1 |

## What can go wrong

- **Silent truncation.** A page is lost and nobody notices. Each run compares the number stored with the `totalCount` the API reports.
- **Markup surprises.** Escaped characters, nested lists, criteria written as paragraphs, headings such as "Key Inclusion Criteria" or none at all.
- **Operators in words.** "At least", "no more than", "greater than or equal to", "within the last 3 months". The fact extractor grows by test cases.
- **Ambiguous units.** "mg" with no "/dL"; eGFR with and without "/1.73 m²"; potassium in mmol/L and mEq/L (numerically equal).
- **Wrong conversions.** A wrong factor silently corrupts the deterministic checks. Every factor has a test with a published reference value.
- **Family IDs.** Sponsor names are inconsistent. Test-set families are reviewed by hand.
- **Changing records.** A passage ID must always mean the same text. IDs are bound to the raw version hash.

## Questions an interviewer is likely to ask

1. *How does your ingestion handle a failure halfway through?*
2. *How do you know you have all the records?*
3. *A record changed after you built your test set. What happens?*
4. *Why not use a language model to parse the criteria?*
5. *How do you normalise units? Show me a conversion and its test.*
6. *What is provenance, and where is it stored?*
7. *What are the licence terms of the data, and how do you comply?*
8. *The corpus fits in two API calls. Why build pagination and resume at all?*
