# Chapter 7 — Human review and the audit trail

## The problem this part solves

The system drafts; a person decides. Two things follow.

First, the person needs a screen that makes checking fast: the claim, the evidence, and the gate's verdict side by side.

Second, there must be a trustworthy record of who decided what, when, on the basis of which model output. In regulated work, "the AI wrote it" is not an acceptable answer to "why does the protocol say this?". The record has to show that a named person accepted, changed or rejected each line, and it has to be impossible to quietly alter afterwards.

## Concepts from first principles

### Human-in-the-loop

A **human-in-the-loop** system cannot complete its task without a person's decision. This is different from "human-on-the-loop", where a person can watch and intervene but the system proceeds by default. ClinScribe is in-the-loop: no criterion has the status *approved* until a reviewer event says so.

### Automation bias

People tend to accept what a machine proposes, more so when it is usually right. A review step that is just an "Approve all" button gives the appearance of oversight without the substance. Design choices can push against this: showing evidence next to each claim, sorting uncertain claims first, and requiring a decision per claim.

### GxP and data integrity

**GxP** is shorthand for the "good practice" regulations in medicines: Good Clinical Practice (GCP), Good Manufacturing Practice (GMP), Good Laboratory Practice (GLP). A system used in such work must be shown to do what it is meant to do and to keep records that can be trusted.

**ALCOA+** is the standard checklist for trustworthy records. The original five letters, then the "plus":

| Principle | Meaning | In ClinScribe |
|---|---|---|
| **A**ttributable | Who did it | `actor` on every event |
| **L**egible | Readable, permanently | Plain text and JSON columns |
| **C**ontemporaneous | Recorded when it happened | Database timestamp set by the server at insert |
| **O**riginal | The first record, not a copy | Events are written once, never updated |
| **A**ccurate | Correct and unaltered | Hash chain; text before and after stored in full |
| Complete | Nothing missing, including rejections | Rejected and unsupported claims are kept |
| Consistent | In order | Monotonic sequence number; chain order |
| Enduring | Lasts | Database backups; periodic export |
| Available | Can be retrieved for review | Read API and an export command |

The usual regulatory references are the US FDA's 21 CFR Part 11 and the EU's Annex 11, both about electronic records and audit trails.

### Append-only logs and event sourcing

An **append-only** table accepts new rows and never changes or removes old ones. The current state (is claim 12 accepted?) is worked out by reading the events in order. Keeping the events as the source of truth, and deriving state from them, is called **event sourcing**.

### Cryptographic hashes and hash chains

A **hash function** such as SHA-256 turns any input into a fixed-length fingerprint (64 hexadecimal characters). The same input always gives the same fingerprint. Changing one character of the input changes the fingerprint completely, and it is not feasible to find a different input with the same fingerprint.

A **hash chain** stores, in each row, the hash of that row's content *together with the previous row's hash*:

```
row_hash(n) = SHA-256( prev_hash  +  canonical_json(row n's fields) )
prev_hash   = row_hash(n − 1)
```

If someone edits row 5, its hash no longer matches. If they recompute row 5's hash, row 6's stored `prev_hash` no longer matches, and so on to the end. Tampering anywhere breaks every later link, so it is detectable by recomputing the chain. This is the mechanism underneath Git commits and blockchains.

A chain makes tampering **evident**, not impossible. Someone with full database control could rewrite the whole chain from the edited row onwards. The defence is to **anchor** the latest hash somewhere they cannot write: an object store with write-once retention, or simply a published log line.

**Canonical JSON** matters: the same data must always serialise to the same bytes (sorted keys, fixed number and date formats, UTF-8), or honest rows will fail verification.

### Least privilege

An account should have only the permissions its job needs. The application's database account can insert into the audit table and read it. It cannot update or delete.

## How ClinScribe implements it

### The review screen

A Streamlit page (decision D4 in the plan), talking only to the FastAPI service, never to the database directly. For each claim, grouped under the ICH M11 headings:

- the claim text and its type (inclusion or exclusion);
- the cited passage, with the trial ID linked to its public registry page, and `support_count`;
- the verdict, and for uncertain claims the reason ("number not found in passage", "declared adaptation");
- three actions: **accept**, **edit** (with a required reason), **reject** (with a required reason).

Uncertain claims are listed first. Unsupported claims are in a collapsed list, visible on request. There is no "accept all". Every page carries the "not for clinical use" notice.

An edit sends the new text back through the verification gate, because an edited claim is a new claim.

### The audit event

| Field | Content |
|---|---|
| `seq` | Monotonic integer, assigned by the database |
| `event_id` | UUID |
| `occurred_at` | Server time, UTC |
| `actor` | Authenticated user ID, or `system` for automatic events |
| `action` | `DRAFT_CREATED`, `CLAIM_VERIFIED`, `CLAIM_ACCEPTED`, `CLAIM_EDITED`, `CLAIM_REJECTED`, `DRAFT_EXPORTED` |
| `draft_id`, `claim_id` | What the event is about |
| `run_config_hash` | Links to the run registry (model ID, prompt hash, retriever settings, dataset version) |
| `model_id`, `prompt_hash` | Copied in, so the row stands alone |
| `retrieved_passage_ids` | What the model was shown |
| `text_before`, `text_after` | Full text, not a diff |
| `reason` | Reviewer's reason for edit or reject |
| `prev_hash`, `row_hash` | The chain |

### Enforcement, in layers

1. **Permissions.** Migrations run as an owner role. The application connects as a separate role granted `INSERT` and `SELECT` on `audit_event`, with `UPDATE`, `DELETE` and `TRUNCATE` revoked.
2. **Trigger.** A database trigger raises an error on any update or delete, whoever attempts it.
3. **Single writer.** Events are inserted by one function that takes a lock, reads the last `row_hash`, computes the new one, and inserts, all in the same transaction as the state change it records. Either both happen or neither.
4. **Verification command.** `clinscribe audit verify` recomputes the chain and reports the first broken link. It runs in CI against a test database and can be run at any time.
5. **Anchor.** On export, the current chain head is written into the exported document and logged.

## Trade-offs and rejected alternatives

| Choice | Why | What was rejected |
|---|---|---|
| Hash chain in Postgres | Simple, explainable, testable in an afternoon | A blockchain or ledger database (heavy machinery for a single-writer log) |
| Full before/after text | Each row is readable alone | Storing diffs (smaller, but needs replay to read) |
| Streamlit | Python only; a week saved | React page (better interaction, but front-end work shows nothing this project is about) |
| Per-claim decisions | Counters automation bias | Section-level approve |
| Simple login | Enough to make events attributable in a demo | Full identity provider integration (a stretch goal) |

## What can go wrong

- **Concurrent writers fork the chain.** Two inserts read the same `prev_hash`. Prevented by the lock; tested with a concurrency test.
- **Canonicalisation drift.** A library upgrade changes how a float or timestamp is serialised and old rows stop verifying. The canonical form is written by the project's own function and pinned by tests with fixed expected hashes.
- **Tamper-evident is over-claimed as tamper-proof.** The documentation uses the accurate word.
- **Personal data in the log.** Reviewer identity is personal data. In this project users are demo accounts; a real deployment would need a retention policy.
- **Rubber-stamping.** Measured: time per decision and accept rate by verdict are recorded. A reviewer who accepts every uncertain claim in two seconds is visible in the data.
- **This is not a validated system.** The project follows the principles. It does not claim regulatory compliance, which requires formal validation by the organisation using it.

## Questions an interviewer is likely to ask

1. *What is ALCOA+? Map each letter to something in your system.*
2. *How does a hash chain detect tampering? What can it not detect?*
3. *Who can modify the audit table? How would you know if a database administrator did?*
4. *What happens when a reviewer edits a claim?*
5. *How do you stop reviewers approving everything without reading?*
6. *How would you reproduce the exact draft a reviewer saw six months ago?* (Run registry plus stored retrieved IDs plus versioned raw records.)
7. *What would it take to make this fit for regulated use?* (Validation against written requirements, access management, retention, change control. The traceability matrix is the starting point.)

## As built (week 6)

The audit trail, the API and the review screen are in place. The decisions and their reasons are in [ADR 0013](../adr/0013-audit-trail-and-api.md). Where the code differs from the description above:

- IDs are integers, as in the rest of the schema, not UUIDs. Each event still has its own `event_id`.
- A decision also records **whose error it was** when a claim disagrees with its source (source, model, neither, undetermined). This came out of week 5, where the gate was found enforcing a typing error in a registry record ([ADR 0011](../adr/0011-direction-mismatches-go-to-a-person.md)).
- An edit does not change the claim. It adds a new claim that points at the one it replaces, and the new wording goes through the gate.
- The service connects as the table owner and takes on the restricted role for every connection. That proves the grants are sufficient and nothing more; a deployment gives the role its own login.
- There is no `CLAIM_VERIFIED` event per claim. The gate's result is stored with each claim and counted in `DRAFT_CREATED`.
- The screen also shows, for each numeric criterion, the thresholds earlier trials used and how many unrelated trial groups used each ([ADR 0012](../adr/0012-threshold-table.md)).

Where to read the code:

| File | What is in it |
|---|---|
| `review/audit.py` | The chain: `append` and `verify` |
| `review/decisions.py` | A decision as one transaction: review row plus audit event |
| `review/views.py` | State computed from the rows; the export |
| `api/app.py`, `api/auth.py` | Routes, roles, passwords and tokens |
| `ui/app.py`, `ui/client.py` | The screen, which reaches the system only over HTTP |
| `migrations/versions/0005_audit_trail.py` | The table, the trigger and the grants |

The tests in `tests/integration/test_audit.py` are the shortest description of what the trail guarantees; `tests/integration/test_ui.py` drives the screen through sign-in, drafting, a decision, an export and a chain check.
