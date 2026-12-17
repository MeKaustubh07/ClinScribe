"""The audit trail: who did what, when, on the basis of which output.

Every event is one row in `audit_event`, written once. Three things make the record
trustworthy, and each covers what the others do not:

    append-only     a database trigger refuses UPDATE, DELETE and TRUNCATE, whoever asks
    least privilege the application's role may only INSERT and SELECT
    hash chain      each row stores the hash of its own content together with the hash
                    of the row before it

The first two stop the application from changing history. The chain is for whoever is
not stopped by them: the owner of the table can switch a trigger off. If they then
alter row 5, its stored hash no longer matches its content; if they recompute it, row
6's `prev_hash` no longer matches; and so on to the end. `verify` recomputes every
link and says where the first break is.

A chain makes tampering evident, not impossible: someone who rewrites every row from
the altered one to the end leaves a chain that verifies. The defence is to keep the
latest hash (the "head") somewhere they cannot write. Each export carries it.

There is one writer, `append`, and it runs inside the caller's transaction: the event
and the change it records are committed together or not at all.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.core.hashing import canonical_json, sha256_hex
from clinscribe.core.models import AuditEvent

GENESIS = "0" * 64  # what the first row uses as the hash before it
ACTIONS = (
    "DRAFT_CREATED", "CLAIM_ACCEPTED", "CLAIM_EDITED", "CLAIM_REJECTED", "DRAFT_EXPORTED",
)  # fmt: skip
# An arbitrary fixed number naming the lock every writer takes. One writer at a time
# reads the last row and adds the next; without it two writers would both chain to the
# same row.
_LOCK_KEY = 4_815_162_342

# The columns that are hashed, in no particular order (the serialisation sorts them).
_HASHED = (
    "seq", "event_id", "occurred_at", "actor", "action", "draft_id", "claim_id", "config_hash",
    "model_id", "prompt_hash", "cited_passage_ids", "text_before", "text_after", "reason",
    "details",
)  # fmt: skip


@dataclass(frozen=True)
class AuditEventIn:
    """What a caller supplies. The sequence number, time and hashes are the writer's."""

    actor: str
    action: str
    draft_id: int | None = None
    claim_id: int | None = None
    config_hash: str | None = None
    model_id: str | None = None
    prompt_hash: str | None = None
    cited_passage_ids: list[str] | None = None
    text_before: str | None = None
    text_after: str | None = None
    reason: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


def _timestamp(moment: datetime) -> str:
    """One fixed spelling of a moment: UTC, microseconds, always the same length.
    The same instant must give the same bytes when written and when read back."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def row_hash(prev_hash: str, fields: dict[str, Any]) -> str:
    """SHA-256 over the previous row's hash followed by this row's content."""
    content = {name: fields[name] for name in _HASHED}
    content["occurred_at"] = _timestamp(content["occurred_at"])
    content["event_id"] = str(content["event_id"])
    return sha256_hex(prev_hash.encode("ascii") + canonical_json(content))


def _no_floats(value: Any) -> None:
    """The database may hand a fraction back spelt differently from how it went in
    (1.50 as 1.5), and then an honest row would fail verification. Details hold text,
    whole numbers, true/false, lists and nested details; a fraction goes in as text."""
    if isinstance(value, float):
        raise ValueError("audit details must not contain fractions; write them as text")
    if isinstance(value, dict):
        for item in value.values():
            _no_floats(item)
    elif isinstance(value, list | tuple):
        for item in value:
            _no_floats(item)


def append(session: Session, event: AuditEventIn) -> AuditEvent:
    """Add one event to the chain, in the caller's transaction."""
    if event.action not in ACTIONS:
        raise ValueError(f"unknown action {event.action!r}")
    if not event.actor.strip():
        raise ValueError("an event needs an actor")
    _no_floats(event.details)
    # Held until the caller's transaction ends, so the next writer sees this row.
    session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _LOCK_KEY})
    last = session.execute(
        text("SELECT seq, row_hash FROM audit_event ORDER BY seq DESC LIMIT 1")
    ).one_or_none()
    # the database's clock, not this machine's, and not the transaction's start time
    moment = session.execute(text("SELECT clock_timestamp()")).scalar_one()
    fields: dict[str, Any] = {
        "seq": (last.seq if last else 0) + 1,
        "event_id": str(uuid.uuid4()),
        "occurred_at": moment,
        "actor": event.actor.strip(),
        "action": event.action,
        "draft_id": event.draft_id,
        "claim_id": event.claim_id,
        "config_hash": event.config_hash,
        "model_id": event.model_id,
        "prompt_hash": event.prompt_hash,
        "cited_passage_ids": event.cited_passage_ids,
        "text_before": event.text_before,
        "text_after": event.text_after,
        "reason": event.reason,
        "details": event.details,
    }
    prev_hash = last.row_hash if last else GENESIS
    row = AuditEvent(**fields, prev_hash=prev_hash, row_hash=row_hash(prev_hash, fields))
    session.add(row)
    session.flush()
    return row


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    events: int
    head: str  # the last row's hash; GENESIS for an empty trail
    broken_at: int | None = None  # the first sequence number that does not check out
    problem: str | None = None


def verify(session_factory: sessionmaker[Session]) -> VerifyResult:
    """Recompute every link. Stops at the first row that does not check out."""
    expected_seq, prev_hash, count = 1, GENESIS, 0
    with session_factory() as session:
        for row in session.scalars(select(AuditEvent).order_by(AuditEvent.seq)):
            problem = None
            if row.seq != expected_seq:
                problem = f"expected event {expected_seq}, found {row.seq}: an event is missing"
            elif row.prev_hash != prev_hash:
                problem = "does not link to the event before it"
            elif row.row_hash != row_hash(
                row.prev_hash, {name: getattr(row, name) for name in _HASHED}
            ):
                problem = "content does not match its hash: the row was changed"
            if problem:
                return VerifyResult(False, count, prev_hash, min(row.seq, expected_seq), problem)
            expected_seq, prev_hash, count = row.seq + 1, row.row_hash, count + 1
    return VerifyResult(True, count, prev_hash)


def head(session: Session) -> tuple[int, str]:
    """The newest event's number and hash: what an export quotes."""
    last = session.execute(
        text("SELECT seq, row_hash FROM audit_event ORDER BY seq DESC LIMIT 1")
    ).one_or_none()
    return (last.seq, last.row_hash) if last else (0, GENESIS)
