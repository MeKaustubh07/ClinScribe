"""Database tables for the corpus (implementation plan, section 3.1).

Raw registry records are stored untouched and never overwritten. Everything else
(`trial`, `passage`, `passage_fact`) is derived from them and can be rebuilt.
"""

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class IngestRun(Base):
    """One execution of the sync. Holds the resume cursor and the completeness check."""

    __tablename__ = "ingest_run"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # running | completed | completed_with_mismatch | failed
    status: Mapped[str] = mapped_column(String(32), default="running")
    query: Mapped[str] = mapped_column(Text)  # the exact filter expression sent
    since_date: Mapped[date | None] = mapped_column(Date)
    page_token: Mapped[str | None] = mapped_column(Text)  # token of the next page to fetch
    pages_done: Mapped[int] = mapped_column(Integer, default=0)
    api_version: Mapped[str | None] = mapped_column(String(32))
    data_timestamp: Mapped[str | None] = mapped_column(String(32))  # registry's own data date
    expected_count: Mapped[int | None] = mapped_column(Integer)  # totalCount from the API
    seen_count: Mapped[int] = mapped_column(Integer, default=0)
    new_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_count: Mapped[int] = mapped_column(Integer, default=0)
    unchanged_count: Mapped[int] = mapped_column(Integer, default=0)
    quarantined_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)


class RawStudy(Base):
    """One version of one registry record, exactly as received."""

    __tablename__ = "raw_study"

    nct_id: Mapped[str] = mapped_column(String(11), primary_key=True)
    content_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSONB)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_update_posted: Mapped[date | None] = mapped_column(Date)
    ingest_run_id: Mapped[int] = mapped_column(ForeignKey("ingest_run.id"))
    source_url: Mapped[str] = mapped_column(Text)


class Quarantine(Base):
    """Records that failed validation. Kept with the reason, never silently dropped."""

    __tablename__ = "quarantine"

    content_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    nct_id: Mapped[str | None] = mapped_column(String(32))
    ingest_run_id: Mapped[int] = mapped_column(ForeignKey("ingest_run.id"))
    error: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Trial(Base):
    """The latest version of each trial, flattened into the columns retrieval filters on."""

    __tablename__ = "trial"

    nct_id: Mapped[str] = mapped_column(String(11), primary_key=True)
    current_hash: Mapped[str] = mapped_column(String(64))
    title: Mapped[str | None] = mapped_column(Text)
    conditions: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    phases: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    intervention_types: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    intervention_names: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    sponsor: Mapped[str | None] = mapped_column(Text)
    sponsor_class: Mapped[str | None] = mapped_column(String(32))
    first_posted: Mapped[date | None] = mapped_column(Date)
    start_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str | None] = mapped_column(String(64))
    is_target_indication: Mapped[bool] = mapped_column(Boolean, default=False)
    family_id: Mapped[str] = mapped_column(String(64), index=True)
    has_protocol_doc: Mapped[bool] = mapped_column(Boolean, default=False)
    parse_used_fallback: Mapped[bool] = mapped_column(Boolean, default=False)
    has_inclusion_heading: Mapped[bool] = mapped_column(Boolean, default=False)
    has_exclusion_heading: Mapped[bool] = mapped_column(Boolean, default=False)


class Passage(Base):
    """One atomic eligibility criterion. The unit that is retrieved and cited.

    The readable `id` (e.g. "NCT01234567:inc:3") plus `raw_hash` identify the text
    for ever: when a record changes, old passages stay (with is_current = false) so
    that an old citation still resolves to the text that was actually cited.
    """

    __tablename__ = "passage"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    raw_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    nct_id: Mapped[str] = mapped_column(ForeignKey("trial.nct_id"), index=True)
    kind: Mapped[str] = mapped_column(String(9))  # inclusion | exclusion
    ordinal: Mapped[int] = mapped_column(Integer)
    parent_id: Mapped[str | None] = mapped_column(String(32))
    text: Mapped[str] = mapped_column(Text)
    char_start: Mapped[int] = mapped_column(Integer)  # offsets into the raw eligibility text
    char_end: Mapped[int] = mapped_column(Integer)
    low_confidence: Mapped[bool] = mapped_column(Boolean, default=False)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)

    __table_args__ = (Index("ix_passage_current", "nct_id", "is_current"),)


class PassageFact(Base):
    """A structured fact found in a passage, e.g. (lvef, <=, 40, %)."""

    __tablename__ = "passage_fact"

    fact_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    passage_id: Mapped[str] = mapped_column(String(32))
    raw_hash: Mapped[str] = mapped_column(String(64))
    variable: Mapped[str] = mapped_column(String(32), index=True)
    operator: Mapped[str] = mapped_column(String(5))  # < <= = >= > range
    value: Mapped[float] = mapped_column(Float)
    value_high: Mapped[float | None] = mapped_column(Float)  # upper bound when operator = range
    unit: Mapped[str] = mapped_column(String(24))  # canonical unit
    raw_span: Mapped[str] = mapped_column(Text)  # the text the fact was read from

    __table_args__ = (
        ForeignKeyConstraint(
            ["passage_id", "raw_hash"], ["passage.id", "passage.raw_hash"], ondelete="CASCADE"
        ),
    )


class RunConfig(Base):
    """One exact configuration, named by the hash of its contents (plan, section 3.4)."""

    __tablename__ = "run_config"

    config_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    config: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EvalRun(Base):
    """One evaluation run: which configuration, which data, which code, what it scored."""

    __tablename__ = "eval_run"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    config_hash: Mapped[str] = mapped_column(ForeignKey("run_config.config_hash"))
    kind: Mapped[str] = mapped_column(String(32))
    dataset_version: Mapped[str] = mapped_column(String(64))
    split: Mapped[str] = mapped_column(String(32))
    git_sha: Mapped[str | None] = mapped_column(String(40))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    metrics: Mapped[dict | None] = mapped_column(JSONB)
    cost_usd: Mapped[float | None] = mapped_column(Float)
    latency_p50_ms: Mapped[float | None] = mapped_column(Float)
    latency_p95_ms: Mapped[float | None] = mapped_column(Float)


class EvalItem(Base):
    """The result for one item (one trial) of a run, so runs can be compared trial by trial."""

    __tablename__ = "eval_item"

    eval_run_id: Mapped[int] = mapped_column(ForeignKey("eval_run.id"), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    metrics: Mapped[dict] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)


class LLMCache(Base):
    """A remembered model answer (plan, section 3.2). Safe to empty at any time."""

    __tablename__ = "llm_cache"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    model_id: Mapped[str] = mapped_column(String(128))
    response: Mapped[dict] = mapped_column(JSONB)
    input_tokens: Mapped[int] = mapped_column(Integer)
    output_tokens: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Draft(Base):
    """One drafted section, with what produced it and what it cost."""

    __tablename__ = "draft"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    synopsis: Mapped[dict] = mapped_column(JSONB)
    config_hash: Mapped[str] = mapped_column(ForeignKey("run_config.config_hash"))
    status: Mapped[str] = mapped_column(String(16))  # drafted | refused
    refusals: Mapped[list] = mapped_column(JSONB)
    rejected: Mapped[list] = mapped_column(JSONB)  # claims removed, and why
    cost_usd: Mapped[float] = mapped_column(Float)
    input_tokens: Mapped[int] = mapped_column(Integer)
    output_tokens: Mapped[int] = mapped_column(Integer)
    latency_ms: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str | None] = mapped_column(String(120))  # who asked for it, via the API


class DraftClaim(Base):
    """One criterion of a draft. The verdict columns are filled by the verification gate."""

    __tablename__ = "draft_claim"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    draft_id: Mapped[int] = mapped_column(ForeignKey("draft.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    section: Mapped[str] = mapped_column(String(8))  # "5.2" inclusion, "5.3" exclusion
    facet: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    cited_passage_ids: Mapped[list[str]] = mapped_column(ARRAY(String))
    adapted: Mapped[bool] = mapped_column(Boolean)
    adaptation_note: Mapped[str | None] = mapped_column(Text)
    verdict: Mapped[str | None] = mapped_column(String(16))
    checks: Mapped[dict | None] = mapped_column(JSONB)
    # set on the claim a reviewer's edit produced: the claim it replaces, which stays
    supersedes_claim_id: Mapped[int | None] = mapped_column(ForeignKey("draft_claim.id"))


class ClaimReview(Base):
    """What a person decided about one claim, and why. Append-only: a change of mind is
    a new row. The claim's own row and its gate verdict are never altered by a review,
    and the source passage is copied here as it read when the decision was made, so a
    later look can tell a source error from a drafting error."""

    __tablename__ = "claim_review"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    draft_claim_id: Mapped[int] = mapped_column(
        ForeignKey("draft_claim.id", ondelete="RESTRICT"), index=True
    )
    decision: Mapped[str] = mapped_column(String(24))  # see review.decisions.DECISIONS
    cause: Mapped[str] = mapped_column(String(24))  # see review.decisions.CAUSES
    generated_text: Mapped[str] = mapped_column(Text)  # the claim as the drafter wrote it
    source_passage_id: Mapped[str | None] = mapped_column(String(32))
    source_text: Mapped[str | None] = mapped_column(Text)  # the passage, word for word
    final_text: Mapped[str | None] = mapped_column(Text)  # what goes in the document, if anything
    reviewer: Mapped[str] = mapped_column(String(120))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditEvent(Base):
    """One thing that happened, written once. Each row carries the hash of the row
    before it, so a change anywhere breaks every later link (see review/audit.py)."""

    __tablename__ = "audit_event"

    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    event_id: Mapped[str] = mapped_column(UUID(as_uuid=False), unique=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    actor: Mapped[str] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(32))
    draft_id: Mapped[int | None] = mapped_column(Integer)
    claim_id: Mapped[int | None] = mapped_column(Integer)
    config_hash: Mapped[str | None] = mapped_column(String(64))
    model_id: Mapped[str | None] = mapped_column(String(128))
    prompt_hash: Mapped[str | None] = mapped_column(String(64))
    cited_passage_ids: Mapped[list[str] | None] = mapped_column(ARRAY(String))
    text_before: Mapped[str | None] = mapped_column(Text)
    text_after: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict] = mapped_column(JSONB)
    prev_hash: Mapped[str] = mapped_column(String(64))
    row_hash: Mapped[str] = mapped_column(String(64), unique=True)
