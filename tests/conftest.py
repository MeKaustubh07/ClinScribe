"""Shared test helpers: a study builder and a scriptable fake registry."""

import os
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.core.settings import get_settings
from clinscribe.ingestion.client import RegistryClient

DEFAULT_CRITERIA = (
    "Inclusion Criteria:\n\n* Age \\>= 18 years\n* LVEF \\<= 40%\n\n"
    "Exclusion Criteria:\n\n* eGFR \\< 30 mL/min/1.73 m2\n* Pregnancy\n"
)


def make_study(
    nct_id: str = "NCT00000001",
    *,
    criteria: str | None = DEFAULT_CRITERIA,
    conditions: list[str] | None = None,
    phases: list[str] | None = None,
    sponsor: str = "Acme Pharma Inc.",
    interventions: list[tuple[str, str]] | None = None,
    protocol_doc: bool = False,
) -> dict[str, Any]:
    """A registry record in the API's nested shape, with only the fields we read."""
    study: dict[str, Any] = {
        "protocolSection": {
            "identificationModule": {"nctId": nct_id, "briefTitle": f"Trial {nct_id}"},
            "statusModule": {
                "overallStatus": "COMPLETED",
                "studyFirstPostDateStruct": {"date": "2015-03-01"},
                "startDateStruct": {"date": "2015-04"},
                "lastUpdatePostDateStruct": {"date": "2020-01-15"},
            },
            "sponsorCollaboratorsModule": {"leadSponsor": {"name": sponsor, "class": "INDUSTRY"}},
            "conditionsModule": {"conditions": conditions or ["Heart Failure"]},
            "designModule": {"studyType": "INTERVENTIONAL", "phases": phases or ["PHASE3"]},
            "armsInterventionsModule": {
                "interventions": [
                    {"type": kind, "name": name}
                    for kind, name in (
                        interventions or [("DRUG", "Drug X 10 mg"), ("DRUG", "Placebo")]
                    )
                ]
            },
            "eligibilityModule": {},
        }
    }
    if criteria is not None:
        study["protocolSection"]["eligibilityModule"]["eligibilityCriteria"] = criteria
    if protocol_doc:
        study["documentSection"] = {
            "largeDocumentModule": {
                "largeDocs": [{"hasProtocol": True, "filename": "Prot_000.pdf"}]
            }
        }
    return study


class FakeRegistry:
    """Serves studies page by page, like the real API, and fails on request.

    `failures` is a list consumed one item per request to /studies:
      an int  -> respond with that HTTP status;
      "drop"  -> raise a connection error;
      None    -> respond normally.
    """

    def __init__(self, studies: list[dict[str, Any]]) -> None:
        self.studies = studies
        self.failures: list[int | str | None] = []
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/version"):
            return httpx.Response(200, json={"apiVersion": "2.0.5", "dataTimestamp": "2026-12-01"})
        self.requests.append(request)
        if self.failures:
            failure = self.failures.pop(0)
            if failure == "drop":
                raise httpx.ReadError("connection dropped", request=request)
            if isinstance(failure, int):
                headers = {"Retry-After": "0"} if failure == 429 else {}
                return httpx.Response(failure, text="simulated failure", headers=headers)
        size = int(request.url.params["pageSize"])
        start = int(request.url.params.get("pageToken", "0"))
        body: dict[str, Any] = {
            "studies": self.studies[start : start + size],
            "totalCount": len(self.studies),
        }
        if start + size < len(self.studies):
            body["nextPageToken"] = str(start + size)
        return httpx.Response(200, json=body)

    def client(self, **kwargs: Any) -> RegistryClient:
        defaults: dict[str, Any] = {"min_interval": 0, "sleep": lambda _seconds: None}
        return RegistryClient(
            "https://registry.test/api/v2",
            http=httpx.Client(transport=httpx.MockTransport(self.handler)),
            **(defaults | kwargs),
        )


@pytest.fixture
def fake_registry() -> FakeRegistry:
    return FakeRegistry([make_study(f"NCT{n:08d}") for n in range(1, 8)])


@pytest.fixture(scope="session")
def _engine():
    """A migrated test database. Integration tests are skipped when none is reachable,
    unless CLINSCRIBE_REQUIRE_DB=1 (set in CI), in which case that is an error."""
    from alembic import command
    from alembic.config import Config

    url = get_settings().test_database_url
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            connection.execute(text("select 1"))
    except OperationalError as exc:
        if os.environ.get("CLINSCRIBE_REQUIRE_DB") == "1":
            raise
        pytest.skip(f"no test database reachable: {exc.__class__.__name__}")
    with engine.begin() as connection:
        # start from empty: drop our tables (not the schema, which would also drop
        # the pgvector extension and need a superuser to recreate)
        tables = connection.execute(
            text("select tablename from pg_tables where schemaname = 'public'")
        ).scalars()
        for table in list(tables):
            connection.execute(text(f'drop table if exists "{table}" cascade'))
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "head")
    return engine


@pytest.fixture
def session_factory(_engine) -> Iterator[sessionmaker[Session]]:
    with _engine.begin() as connection:
        # the audit trail refuses to be emptied; only the owner can switch that off,
        # which is what a test database's clean start needs
        connection.execute(text("alter table audit_event disable trigger user"))
        connection.execute(text("truncate audit_event"))
        connection.execute(text("alter table audit_event enable trigger user"))
        connection.execute(
            text(
                "truncate draft_claim, draft, llm_cache, eval_item, eval_run, run_config, passage_embedding, passage_fact, "
                "passage, trial, quarantine, raw_study, ingest_run restart identity cascade"
            )
        )
    yield sessionmaker(_engine, expire_on_commit=False)


@pytest.fixture
def app_session_factory(session_factory) -> sessionmaker[Session]:
    """Sessions that work as the application's restricted database role."""
    from clinscribe.core.db import make_session_factory

    with session_factory() as session:
        exists = session.execute(
            text("select 1 from pg_roles where rolname = 'clinscribe_app'")
        ).scalar()
    if not exists:
        if os.environ.get("CLINSCRIBE_REQUIRE_DB") == "1":
            raise RuntimeError("role clinscribe_app is missing: run scripts/create_roles.sql")
        pytest.skip("role clinscribe_app is missing: run scripts/create_roles.sql")
    return make_session_factory(get_settings().test_database_url, role="clinscribe_app")
