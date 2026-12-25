# ClinScribe

ClinScribe drafts the eligibility-criteria section of a clinical trial protocol from precedent public trials. Every criterion it proposes is tied to the exact passage that supports it, checked by a verification gate, and decided on by a person, with each decision written to a tamper-evident audit trail.

> **Not for clinical use.** This is an engineering portfolio project built on public data. Its output has not been reviewed by qualified clinical staff and must not be used to design or run a real trial.

## What it does

A user describes a planned heart-failure trial in five fields. The system returns inclusion and exclusion criteria, each with its source and a verdict, for a reviewer to accept, edit or reject.

1. **Library.** 1,324 Phase 2 and 3 heart-failure trials from ClinicalTrials.gov, split into 24,056 individual criteria, with 5,176 numeric thresholds extracted ("LVEF ≤ 40%") and converted to common units.
2. **Search.** Keyword and semantic search, fused and re-ordered by a local reranker, with guards that keep a trial under test and its sister trials out of the results.
3. **Drafting.** A fixed workflow over a 24-topic checklist. The model may only use the passages it is shown and must cite one for every criterion. For topics with numbers it is also shown the thresholds earlier trials used and how many unrelated trial groups used each.
4. **Verification gate.** Code compares every number, comparison and unit with the cited passage. A second model call judges meaning. Each criterion leaves as supported, uncertain (shown to the reviewer with the reason) or unsupported (removed, kept on record).
5. **Review and audit.** A review screen over an API. Each decision is one event in an append-only, hash-chained table that the service's database role cannot change or delete.

## What was measured

| | |
|---|---|
| Hybrid search with reranker, exact recall in the top 10 | 0.42 (0.37 without; ceiling 0.91) |
| Deliberate errors caught by the gate's code checks | changed number 100% (99% removed, 1% flagged), reversed comparison 99.9% flagged, no false alarms on 1,000 untouched criteria |
| Criteria traceable to a source: workflow / model alone | 100% / 0% |
| Real trial's thresholds reproduced: workflow / model alone | 0.33 / 0.36 (large model, 30 held-out trials) |
| Real trial's thresholds among the cited options shown to the reviewer | 77% (model alone: none are cited) |
| Second model against human-reviewed labels | agreement 73%, kappa 0.47 (moderate): it may flag a criterion, never remove one |
| Review decisions | each writes one event to the audit trail; tampering by the table's owner is found at the right event |
| Tests | 317 |

**The result that went against the plan.** On 30 held-out trials the workflow did not reproduce more of the real trial's thresholds than the same model used alone, and the model alone almost never used a threshold that no trial uses. The cause was traced through the pipeline: the search showed the drafter only 48% of the real thresholds. A table of the thresholds in use raised that to 77%, and the drafts still did not get closer, because which threshold a trial uses is a design decision that precedent does not settle.

**What the workflow does add.** Every line points to a source. The reviewer sees the precedent options with how many trial groups used each. A disagreement between draft and source is shown with both versions and decided by a person, on the record.

**A fault found in the system itself.** The gate was caught enforcing a typing error from a registry record: it removed the model's correct fix and approved the copied error in 11 of 30 drafts. It now sends such disagreements to the reviewer and records whether the source or the draft was wrong.

Methods, intervals, comparisons and limits are in the [evaluation report](docs/reports/evaluation.md). The recall figures use automatic labels on numeric criteria only.

## Status

Built: the library, search, drafting workflow, verification gate, evaluation, review API, audit trail, review screen, and a guest mode for a public demo.

Try it: **[clinscribe.streamlit.app](https://clinscribe.streamlit.app)** (choose "Try it as a guest"; it may take a minute to wake up). Every push is held to a quality gate: a drop in any measured figure, or an unmeasured prompt change, stops the build.

Not built yet: request tracing, a red-team suite, and the AWS deployment.

## Run it

Needs Docker, and [uv](https://docs.astral.sh/uv/) for Python.

```bash
make setup      # install dependencies
make db         # start PostgreSQL in Docker
make migrate    # create the tables
make ingest     # fetch and parse the trials (two requests, under a minute)
make embed      # compute embeddings with a small local model (several minutes, no account needed)
make baseline   # measure retrieval and record the runs
uv run clinscribe stats
make test
```

To review drafts on screen:

```bash
uv run clinscribe api-user YOUR_NAME --roles author,reviewer,auditor   # asks for a password, prints a line for .env
# also set CLINSCRIBE_API_SECRET in .env (see .env.example)
make serve      # the API, on http://127.0.0.1:8000 (interactive docs at /docs)
make ui         # the review screen, on http://localhost:8501
make audit      # recompute the audit trail's hash chain
```

With `CLINSCRIBE_DEMO_MODE=true` in `.env` the sign-in page also offers "Try it as a guest": a visitor without an account can draft and review, limited to their own drafts, a few drafts a day, and a daily spending total for all guests. `uv run clinscribe demo-examples` drafts the three trials in `examples/` for guests to read when that total is used up.

Drafting a new section calls a model on Amazon Bedrock and needs `CLINSCRIBE_BEDROCK_API_KEY` in `.env`. Without it, existing drafts can still be reviewed. Where the database user that owns the tables may not create roles, an administrator runs `make roles` once before `make migrate`.

## Documents

- [`docs/reports/evaluation.md`](docs/reports/evaluation.md): every measurement, with what it does and does not show.
- [`docs/guide/`](docs/guide/README.md): a chapter-by-chapter explanation of every part of the system.
- [`docs/adr/`](docs/adr/): one page per design decision.
- [`docs/requirements.md`](docs/requirements.md) and [`docs/rtm.md`](docs/rtm.md): numbered requirements, and the matrix linking each to its code and tests.
- [`docs/PROJECT_BRIEF.md`](docs/PROJECT_BRIEF.md) and [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md): what was to be built, and the plan.
- [`docs/deploy-demo.md`](docs/deploy-demo.md): putting the public demo on a host.
- [`docs/threat-model.md`](docs/threat-model.md): what can go wrong and what is done about it (draft).

## Built with

Python 3.12, PostgreSQL with pgvector, SQLAlchemy and Alembic, LangGraph, Amazon Bedrock, FastAPI, Streamlit, pytest, GitHub Actions.

## Data source

Trial records come from [ClinicalTrials.gov](https://clinicaltrials.gov), a service of the US National Library of Medicine. Records are stored unmodified; the splitting into criteria and the extracted facts are this project's own derivations. The registry's data timestamp for any reported result is given in the evaluation report. No trial data or protocol documents are committed to this repository.

## Licence

Apache-2.0. See [`LICENSE`](LICENSE).
