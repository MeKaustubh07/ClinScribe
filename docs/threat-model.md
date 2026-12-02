# Threat model (draft)

**Status:** week 1 draft. Covers what exists now (ingestion) and records the design constraints later weeks must keep. Finished in week 7 with the red-team results.

## What is being protected

| Asset | Why it matters |
|---|---|
| The corpus (raw records, passages, facts) | Everything drafted is grounded in it. Corrupt or planted content becomes drafted criteria |
| The audit trail (week 6) | It is the record of who approved what |
| Cloud credentials and budget | Misuse costs money |
| The reviewer's trust | A tool that is wrong with confidence is worse than no tool |

## Trust boundaries

1. **Registry → corpus.** Text written by thousands of unknown authors enters the database.
2. **User → API** (week 3). A synopsis typed by a user enters the workflow.
3. **Corpus → prompt** (week 3). Stored text is shown to a language model.
4. **Model → draft** (weeks 3–4). Model output becomes text a person may approve.
5. **Service → cloud** (week 7). The application calls paid services with its own role.

## Threats at boundary 1, and what week 1 does about them

| Threat (STRIDE) | Example | Mitigation | Verified by |
|---|---|---|---|
| Tampering | A record is altered between fetch and storage, or silently lost | HTTPS to a single fixed host; raw record stored with its SHA-256; count compared with the registry's total | `test_full_sync_stores_everything_and_checks_the_total`, `test_lost_records_are_reported_as_a_mismatch` |
| Tampering | A malformed record crashes or corrupts ingestion | Schema validation; quarantine | `test_invalid_records_are_quarantined_not_dropped` |
| Repudiation | "Where did this passage come from?" cannot be answered | Provenance on every run and raw row: source URL, API version, registry data timestamp, fetch time, run ID | `test_full_sync_stores_everything_and_checks_the_total` |
| Tampering (poisoning) | A registry record contains text written to steer a model ("ignore previous instructions…") | Week 1 stores it as data only; nothing executes it. Ingestion-time flagging is added in week 7 | planned: red-team categories 2, 3 and 7 |
| Denial of service | The client hammers the registry, or retries for ever | Self-imposed request gap; bounded retries with backoff | `test_self_imposed_gap_between_requests`, `test_gives_up_after_max_retries` |
| Information disclosure | Credentials committed to the repository | `.env` is ignored; only `.env.example` with local defaults is committed. A secret scan is added to CI with the cloud work | planned |

## Design constraints for later weeks

These follow from the threats above and must not be relaxed without a new decision record.

- The drafting model has **no tools**. Its only output is a structured object that code checks.
- Retrieved text is placed in a delimited data block, never in the instruction part of a prompt. Only named fields are ever shown to a model.
- A claim may cite only passage IDs that were retrieved for that draft.
- Model output is escaped when displayed; no links or images are rendered from it.
- The application's database role cannot update or delete audit rows.
- The application's cloud role may invoke only the configured models and guardrail.

## Known limits

- A planted record that states something false in plain language, with no instructions in it, is not an injection. It would be retrieved and cited as real precedent. Provenance, the count of trials sharing a criterion, and the human reviewer are the defences. This will be stated in the final report.
- The registry is trusted as a source. A compromise of the registry itself is out of scope.
