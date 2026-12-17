"""The audit trail: one writer, an unbroken chain, and nobody able to change it quietly."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from clinscribe.review import audit
from clinscribe.review.audit import AuditEventIn

pytestmark = pytest.mark.integration


def add(session_factory, **fields):
    with session_factory.begin() as session:
        defaults = {"actor": "r.reviewer", "action": "CLAIM_ACCEPTED"}
        return audit.append(session, AuditEventIn(**{**defaults, **fields})).seq


@pytest.mark.req("R-050")
def test_events_form_a_chain_that_verifies(session_factory):
    assert audit.verify(session_factory) == audit.VerifyResult(True, 0, audit.GENESIS)
    first = add(session_factory, draft_id=1, text_before="LVEF <= 40%", details={"n": 1})
    second = add(session_factory, action="CLAIM_REJECTED", reason="not for this trial",
                 cited_passage_ids=["NCT1:inc:1"], details={"nested": {"ok": True, "list": [1, "a"]}})  # fmt: skip
    assert (first, second) == (1, 2)
    with session_factory() as session:
        rows = session.execute(
            text("SELECT seq, prev_hash, row_hash, occurred_at FROM audit_event ORDER BY seq")
        ).all()
        assert audit.head(session) == (2, rows[1].row_hash)
    assert rows[0].prev_hash == audit.GENESIS and rows[1].prev_hash == rows[0].row_hash
    assert rows[0].occurred_at <= rows[1].occurred_at
    result = audit.verify(session_factory)
    assert result.ok and result.events == 2 and result.head == rows[1].row_hash


@pytest.mark.req("R-050")
def test_what_the_writer_refuses(session_factory):
    with pytest.raises(ValueError, match="unknown action"):
        add(session_factory, action="CLAIM_DELETED")
    with pytest.raises(ValueError, match="needs an actor"):
        add(session_factory, actor="  ")
    with pytest.raises(ValueError, match="fractions"):
        add(session_factory, details={"cost": 0.5})
    assert audit.verify(session_factory).events == 0


@pytest.mark.req("R-050")
def test_an_event_is_committed_with_the_change_it_records_or_not_at_all(session_factory):
    with pytest.raises(RuntimeError), session_factory.begin() as session:
        audit.append(session, AuditEventIn(actor="a", action="CLAIM_ACCEPTED"))
        raise RuntimeError("the change this event records failed")
    assert audit.verify(session_factory).events == 0


@pytest.mark.req("R-050")
def test_twenty_writers_at_once_leave_one_unbroken_chain(session_factory):
    with ThreadPoolExecutor(max_workers=20) as pool:
        numbers = list(pool.map(lambda n: add(session_factory, claim_id=n), range(20)))
    assert sorted(numbers) == list(range(1, 21))
    result = audit.verify(session_factory)
    assert result.ok and result.events == 20


@pytest.mark.req("R-050")
def test_the_database_refuses_to_change_delete_or_empty_the_trail(session_factory):
    add(session_factory)
    for statement in (
        "UPDATE audit_event SET actor = 'someone else'",
        "DELETE FROM audit_event",
        "TRUNCATE audit_event",
    ):
        with pytest.raises(DBAPIError, match="append-only"), session_factory.begin() as session:
            session.execute(text(statement))
    assert audit.verify(session_factory).events == 1


@pytest.mark.req("R-050")
def test_the_application_role_can_add_and_read_and_nothing_else(
    session_factory, app_session_factory
):
    assert add(app_session_factory, draft_id=7) == 1
    with app_session_factory() as session:
        assert session.execute(text("SELECT current_user")).scalar() == "clinscribe_app"
        assert session.execute(text("SELECT count(*) FROM audit_event")).scalar() == 1
    # even with the trigger switched off by the owner, the application role has no right to
    with session_factory.begin() as session:
        session.execute(text("ALTER TABLE audit_event DISABLE TRIGGER USER"))
    try:
        for statement in (
            "UPDATE audit_event SET actor = 'someone else'",
            "DELETE FROM audit_event",
            "TRUNCATE audit_event",
            "UPDATE draft_claim SET verdict = 'supported'",
            "DELETE FROM claim_review",
            "ALTER TABLE audit_event DISABLE TRIGGER USER",
        ):
            with (
                pytest.raises(DBAPIError, match="permission denied|must be owner"),
                app_session_factory.begin() as session,
            ):
                session.execute(text(statement))
    finally:
        with session_factory.begin() as session:
            session.execute(text("ALTER TABLE audit_event ENABLE TRIGGER USER"))
    assert audit.verify(session_factory).ok


def _as_owner_without_the_trigger(session_factory, statement, **params):
    """What someone with full control of the database could do."""
    with session_factory.begin() as session:
        session.execute(text("ALTER TABLE audit_event DISABLE TRIGGER USER"))
        session.execute(text(statement), params)
        session.execute(text("ALTER TABLE audit_event ENABLE TRIGGER USER"))


@pytest.mark.req("R-050")
def test_tampering_by_the_owner_is_found_at_the_right_event(session_factory):
    for n in range(1, 6):
        add(session_factory, claim_id=n, text_after=f"criterion {n}")
    honest = audit.verify(session_factory)

    # 1. a row's content is changed
    _as_owner_without_the_trigger(
        session_factory, "UPDATE audit_event SET text_after = 'criterion 3, improved' WHERE seq = 3"
    )
    result = audit.verify(session_factory)
    assert (result.ok, result.broken_at, result.events) == (False, 3, 2)
    assert "content does not match" in result.problem

    # 2. ...and its hash recomputed to cover the change: the next row gives it away
    with session_factory() as session:
        row = session.execute(text("SELECT * FROM audit_event WHERE seq = 3")).mappings().one()
    forged = audit.row_hash(row["prev_hash"], dict(row))
    _as_owner_without_the_trigger(
        session_factory, "UPDATE audit_event SET row_hash = :h WHERE seq = 3", h=forged
    )
    result = audit.verify(session_factory)
    assert (result.ok, result.broken_at) == (False, 4)
    assert "does not link" in result.problem

    # 3. a row removed from the middle
    _as_owner_without_the_trigger(session_factory, "DELETE FROM audit_event WHERE seq = 2")
    result = audit.verify(session_factory)
    assert (result.ok, result.broken_at) == (False, 2) and "missing" in result.problem

    # what a chain cannot show by itself: rows cut off the end. The head quoted in an
    # earlier export no longer matches, which is why exports carry it.
    _as_owner_without_the_trigger(session_factory, "DELETE FROM audit_event WHERE seq >= 2")
    cut = audit.verify(session_factory)
    assert cut.ok and cut.events == 1 and cut.head != honest.head
