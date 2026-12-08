"""Fetch trials from the registry and store them (guide, chapter 2).

Properties this module must have, each covered by an integration test:

  * Idempotent: running it twice stores nothing new the second time.
  * Resumable: after a crash, the next run continues from the last saved page.
  * Versioned: a changed record is stored as a new version; the old one is kept.
  * Complete: the number of records seen is compared with the API's own total.
  * Nothing dropped silently: a record that fails validation goes to quarantine.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.core.hashing import content_hash
from clinscribe.core.models import IngestRun, Passage, PassageFact, Quarantine, RawStudy, Trial
from clinscribe.ingestion.client import RegistryClient
from clinscribe.ingestion.criteria_parser import parse_criteria
from clinscribe.ingestion.derive import family_id, is_target_indication
from clinscribe.ingestion.facts import extract_facts
from clinscribe.ingestion.schema import StudyRecord

QUERY_COND = "heart failure"
BASE_FILTER = "AREA[StudyType]INTERVENTIONAL AND (AREA[Phase]PHASE2 OR AREA[Phase]PHASE3)"
RESUME_WINDOW = timedelta(hours=24)  # an older cursor may no longer be valid


@dataclass(frozen=True)
class IngestReport:
    run_id: int
    status: str
    resumed: bool
    expected: int | None
    seen: int
    new: int
    updated: int
    unchanged: int
    quarantined: int


def build_filter(since: date | None) -> str:
    """The advanced-filter expression. `since` limits the sync to recently updated records."""
    if since is None:
        return BASE_FILTER
    return f"{BASE_FILTER} AND AREA[LastUpdatePostDate]RANGE[{since.isoformat()},MAX]"


def sync(
    session_factory: sessionmaker[Session],
    client: RegistryClient,
    *,
    since: date | None = None,
    page_size: int = 1000,
) -> IngestReport:
    advanced_filter = build_filter(since)
    run_id, token, resumed = _open_run(session_factory, client, advanced_filter, since)

    try:
        while True:
            page = client.fetch_page(
                query_cond=QUERY_COND,
                advanced_filter=advanced_filter,
                page_size=page_size,
                page_token=token,
            )
            # One transaction per page: the records and the new cursor are saved
            # together, so a crash can never leave a half-processed page behind.
            with session_factory.begin() as session:
                run = session.get_one(IngestRun, run_id)
                if page.total_count is not None:
                    run.expected_count = page.total_count
                for study in page.studies:
                    outcome = store_study(session, study, run_id, client.base_url)
                    run.seen_count += 1
                    setattr(run, f"{outcome}_count", getattr(run, f"{outcome}_count") + 1)
                run.page_token = page.next_page_token
                run.pages_done += 1
                if page.next_page_token is None:
                    complete = run.expected_count is None or run.seen_count == run.expected_count
                    run.status = "completed" if complete else "completed_with_mismatch"
                    run.finished_at = datetime.now(UTC)
            token = page.next_page_token
            if token is None:
                break
    except Exception as exc:
        with session_factory.begin() as session:
            run = session.get_one(IngestRun, run_id)
            run.status = "failed"
            run.error = f"{type(exc).__name__}: {exc}"[:2000]
        raise

    with session_factory() as session:
        run = session.get_one(IngestRun, run_id)
        return IngestReport(
            run_id=run.id, status=run.status, resumed=resumed, expected=run.expected_count,
            seen=run.seen_count, new=run.new_count, updated=run.updated_count,
            unchanged=run.unchanged_count, quarantined=run.quarantined_count,
        )  # fmt: skip


def _open_run(
    session_factory: sessionmaker[Session],
    client: RegistryClient,
    advanced_filter: str,
    since: date | None,
) -> tuple[int, str | None, bool]:
    """Continue the latest unfinished run for this query, or start a new one."""
    with session_factory.begin() as session:
        latest = session.scalars(
            select(IngestRun)
            .where(IngestRun.query == advanced_filter)
            .order_by(IngestRun.id.desc())
            .limit(1)
        ).first()
        fresh_enough = latest is not None and (
            datetime.now(UTC) - latest.started_at < RESUME_WINDOW
        )
        if latest and latest.status in {"running", "failed"} and latest.page_token and fresh_enough:
            latest.status = "running"
            latest.error = None
            return latest.id, latest.page_token, True

        version = client.version()
        run = IngestRun(
            query=advanced_filter,
            since_date=since,
            status="running",
            api_version=version.get("apiVersion"),
            data_timestamp=version.get("dataTimestamp"),
            seen_count=0, new_count=0, updated_count=0, unchanged_count=0,
            quarantined_count=0, pages_done=0,
        )  # fmt: skip
        session.add(run)
        session.flush()
        return run.id, None, False


def store_study(session: Session, study: dict[str, Any], run_id: int, base_url: str) -> str:
    """Store one record. Returns 'new', 'updated', 'unchanged' or 'quarantined'."""
    digest = content_hash(study)
    try:
        record = StudyRecord.from_api(study)
    except ValidationError as exc:
        if session.get(Quarantine, digest) is None:
            nct = ((study.get("protocolSection") or {}).get("identificationModule") or {}).get(
                "nctId"
            )
            session.add(
                Quarantine(
                    content_hash=digest, nct_id=nct, ingest_run_id=run_id,
                    error=str(exc)[:4000], payload=study,
                )
            )  # fmt: skip
        return "quarantined"

    if session.get(RawStudy, (record.nct_id, digest)) is not None:
        return "unchanged"

    session.add(
        RawStudy(
            nct_id=record.nct_id, content_hash=digest, payload=study,
            last_update_posted=record.last_update_posted, ingest_run_id=run_id,
            source_url=f"{base_url}/studies/{record.nct_id}",
        )
    )  # fmt: skip
    existed = session.get(Trial, record.nct_id) is not None
    _derive(session, record, digest)
    return "updated" if existed else "new"


def _derive(session: Session, record: StudyRecord, digest: str) -> None:
    """Rebuild the trial row and its passages from the latest raw version."""
    parsed = parse_criteria(record.eligibility_criteria)
    session.merge(
        Trial(
            nct_id=record.nct_id,
            current_hash=digest,
            title=record.title,
            conditions=record.conditions,
            phases=record.phases,
            intervention_types=sorted({i.type for i in record.interventions if i.type}),
            intervention_names=[i.name for i in record.interventions],
            sponsor=record.sponsor,
            sponsor_class=record.sponsor_class,
            first_posted=record.first_posted,
            start_date=record.start_date,
            status=record.status,
            is_target_indication=is_target_indication(record.conditions),
            family_id=family_id(record),
            has_protocol_doc=record.has_protocol_doc,
            parse_used_fallback=parsed.used_fallback,
            has_inclusion_heading=parsed.has_inclusion_heading,
            has_exclusion_heading=parsed.has_exclusion_heading,
        )
    )
    session.flush()
    # Older versions' passages are kept, but no longer current.
    session.execute(
        update(Passage)
        .where(Passage.nct_id == record.nct_id, Passage.is_current.is_(True))
        .values(is_current=False)
    )
    for item in parsed.passages:
        passage_id = item.passage_id(record.nct_id)
        session.add(
            Passage(
                id=passage_id, raw_hash=digest, nct_id=record.nct_id, kind=item.kind,
                ordinal=item.ordinal, parent_id=item.parent_id(record.nct_id), text=item.text,
                char_start=item.char_start, char_end=item.char_end,
                low_confidence=item.low_confidence, is_current=True,
            )
        )  # fmt: skip
        session.flush()
        _add_facts(session, passage_id, digest, item.text)


def _add_facts(session: Session, passage_id: str, digest: str, passage_text: str) -> None:
    for fact in extract_facts(passage_text):
        session.add(
            PassageFact(
                passage_id=passage_id, raw_hash=digest, variable=fact.variable,
                operator=fact.operator, value=fact.value, value_high=fact.value_high,
                unit=fact.unit, raw_span=fact.raw_span,
            )
        )  # fmt: skip


def rebuild_derived(session_factory: sessionmaker[Session]) -> int:
    """Re-derive passages and facts from the stored raw records. No network.

    Run this after the parser or the fact extractor changes: raw records are
    unchanged, so a normal sync would skip them. Returns the number of trials rebuilt.

    Where a trial's passages come out the same as before (the usual case after a
    change to the fact extractor), the passage rows are kept and only their facts
    are replaced. That matters because embeddings hang off passage rows: deleting a
    passage deletes its embedding, and re-embedding the corpus takes minutes.
    """
    with session_factory() as session:
        current = session.execute(select(Trial.nct_id, Trial.current_hash)).all()
    for nct_id, digest in current:
        with session_factory.begin() as session:
            raw = session.get_one(RawStudy, (nct_id, digest))
            record = StudyRecord.from_api(raw.payload)
            parsed = parse_criteria(record.eligibility_criteria)
            fresh = sorted(
                (item.passage_id(nct_id), item.kind, item.text) for item in parsed.passages
            )
            stored = session.execute(
                select(Passage.id, Passage.kind, Passage.text)
                .where(Passage.nct_id == nct_id, Passage.raw_hash == digest)
                .order_by(Passage.id)
            ).all()
            if [tuple(row) for row in stored] == fresh:
                session.execute(
                    delete(PassageFact).where(
                        PassageFact.raw_hash == digest,
                        PassageFact.passage_id.in_([passage_id for passage_id, _, _ in fresh]),
                    )
                )
                for passage_id, _, passage_text in fresh:
                    _add_facts(session, passage_id, digest, passage_text)
            else:
                session.execute(
                    delete(Passage).where(Passage.nct_id == nct_id, Passage.raw_hash == digest)
                )
                _derive(session, record, digest)
    return len(current)
