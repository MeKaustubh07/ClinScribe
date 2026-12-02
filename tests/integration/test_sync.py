"""Ingestion against a real PostgreSQL database and a fake registry that misbehaves."""

import httpx
import pytest
from sqlalchemy import func, select

from clinscribe.core.models import IngestRun, Passage, PassageFact, Quarantine, RawStudy, Trial
from clinscribe.ingestion.client import RegistryError
from clinscribe.ingestion.sync import build_filter, rebuild_derived, sync
from tests.conftest import FakeRegistry, make_study

pytestmark = pytest.mark.integration


def count(session_factory, model, *where):
    with session_factory() as session:
        return session.scalar(select(func.count()).select_from(model).where(*where))


@pytest.mark.req("R-001", "R-004")
def test_full_sync_stores_everything_and_checks_the_total(session_factory, fake_registry):
    report = sync(session_factory, fake_registry.client(), page_size=3)
    assert report.status == "completed"
    assert (report.expected, report.seen, report.new) == (7, 7, 7)
    assert count(session_factory, RawStudy) == 7
    assert count(session_factory, Trial) == 7
    assert count(session_factory, Passage) == 7 * 4
    with session_factory() as session:
        run = session.get_one(IngestRun, report.run_id)
        assert run.api_version == "2.0.5" and run.data_timestamp == "2026-12-01"
        assert run.pages_done == 3 and run.finished_at is not None


@pytest.mark.req("R-003")
def test_second_run_stores_nothing_new(session_factory, fake_registry):
    sync(session_factory, fake_registry.client(), page_size=3)
    report = sync(session_factory, fake_registry.client(), page_size=3)
    assert (report.new, report.updated, report.unchanged) == (0, 0, 7)
    assert count(session_factory, RawStudy) == 7
    assert count(session_factory, Passage) == 7 * 4


@pytest.mark.req("R-001")
def test_survives_rate_limiting_server_errors_and_a_dropped_connection(
    session_factory, fake_registry
):
    fake_registry.failures = [429, None, 500, "drop", None]
    report = sync(session_factory, fake_registry.client(), page_size=3)
    assert report.status == "completed" and report.seen == 7


@pytest.mark.req("R-004")
def test_failed_run_resumes_from_the_saved_page(session_factory, fake_registry):
    # page 1 succeeds, then the registry stays down past the retry limit
    fake_registry.failures = [None] + [503] * 3
    with pytest.raises(RegistryError):
        sync(session_factory, fake_registry.client(max_retries=2), page_size=3)
    assert count(session_factory, RawStudy) == 3  # page 1 was committed
    with session_factory() as session:
        failed = session.scalars(select(IngestRun)).one()
        assert failed.status == "failed" and failed.page_token == "3" and "503" in failed.error

    fake_registry.requests.clear()
    report = sync(session_factory, fake_registry.client(), page_size=3)

    assert report.resumed and report.status == "completed"
    assert report.run_id == failed.id  # the same run, continued
    assert (report.seen, report.new, report.expected) == (7, 7, 7)
    assert [r.url.params.get("pageToken") for r in fake_registry.requests] == ["3", "6"]
    assert count(session_factory, RawStudy) == 7


@pytest.mark.req("R-003")
def test_changed_record_becomes_a_new_version_and_old_passages_are_kept(session_factory):
    registry = FakeRegistry([make_study("NCT00000001")])
    sync(session_factory, registry.client())

    registry.studies[0] = make_study(
        "NCT00000001",
        criteria="Inclusion Criteria:\n\n* LVEF \\<= 35%\n\nExclusion Criteria:\n\n* Pregnancy\n",
    )
    report = sync(session_factory, registry.client())

    assert (report.new, report.updated) == (0, 1)
    assert count(session_factory, RawStudy) == 2  # both versions kept
    assert count(session_factory, Trial) == 1
    assert count(session_factory, Passage, Passage.is_current.is_(True)) == 2
    assert count(session_factory, Passage, Passage.is_current.is_(False)) == 4
    with session_factory() as session:
        versions = session.scalars(
            select(Passage).where(Passage.id == "NCT00000001:inc:1").order_by(Passage.is_current)
        ).all()
        # the same readable ID resolves to the exact text of each version
        assert [p.text for p in versions] == ["Age >= 18 years", "LVEF <= 35%"]
        assert versions[0].raw_hash != versions[1].raw_hash
        trial = session.get_one(Trial, "NCT00000001")
        assert trial.current_hash == versions[1].raw_hash


@pytest.mark.req("R-002")
def test_invalid_records_are_quarantined_not_dropped(session_factory):
    registry = FakeRegistry([make_study("NCT00000001"), make_study("NCT00000002", criteria=None)])
    report = sync(session_factory, registry.client())
    assert (report.new, report.quarantined, report.seen) == (1, 1, 2)
    assert report.status == "completed"  # seen equals expected; nothing was lost
    with session_factory() as session:
        row = session.scalars(select(Quarantine)).one()
        assert row.nct_id == "NCT00000002" and "eligibility_criteria" in row.error
    sync(session_factory, registry.client())  # running again does not duplicate the quarantine row
    assert count(session_factory, Quarantine) == 1


@pytest.mark.req("R-004")
def test_lost_records_are_reported_as_a_mismatch(session_factory, fake_registry, monkeypatch):
    original = fake_registry.handler

    def lossy(request):
        response = original(request)
        if request.url.path.endswith("/studies"):
            body = response.json()
            body["totalCount"] = 9  # the registry claims more than it serves
            return httpx.Response(200, json=body)
        return response

    monkeypatch.setattr(fake_registry, "handler", lossy)
    report = sync(session_factory, fake_registry.client(), page_size=3)
    assert report.status == "completed_with_mismatch"
    assert (report.expected, report.seen) == (9, 7)


@pytest.mark.req("R-005", "R-006", "R-008")
def test_derived_rows(session_factory):
    registry = FakeRegistry(
        [make_study("NCT00000001", conditions=["Atrial Fibrillation"], protocol_doc=True)]
    )
    sync(session_factory, registry.client())
    with session_factory() as session:
        trial = session.get_one(Trial, "NCT00000001")
        assert not trial.is_target_indication and trial.has_protocol_doc
        assert trial.has_inclusion_heading and trial.has_exclusion_heading
        assert trial.family_id.startswith("fam_")
        facts = {
            (f.passage_id, f.variable, f.operator, f.value)
            for f in session.scalars(select(PassageFact)).all()
        }
        assert facts == {
            ("NCT00000001:inc:1", "age", ">=", 18.0),
            ("NCT00000001:inc:2", "lvef", "<=", 40.0),
            ("NCT00000001:exc:1", "egfr", "<", 30.0),
        }


@pytest.mark.req("R-001")
def test_incremental_filter():
    from datetime import date

    assert "LastUpdatePostDate" not in build_filter(None)
    assert build_filter(date(2026, 1, 1)).endswith("AREA[LastUpdatePostDate]RANGE[2026-01-01,MAX]")


@pytest.mark.req("R-003", "R-005")
def test_derived_tables_can_be_rebuilt_from_raw_without_the_network(session_factory, fake_registry):
    sync(session_factory, fake_registry.client(), page_size=3)
    with session_factory.begin() as session:
        session.execute(Passage.__table__.update().values(text="corrupted by an old parser"))

    assert rebuild_derived(session_factory) == 7

    assert count(session_factory, Passage) == 7 * 4
    assert count(session_factory, Passage, Passage.text == "corrupted by an old parser") == 0
    assert count(session_factory, PassageFact) == 7 * 3
    assert count(session_factory, RawStudy) == 7
