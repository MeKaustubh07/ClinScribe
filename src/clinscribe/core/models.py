"""Database tables for the corpus (implementation plan, section 3.1).

Raw registry records are stored untouched and never overwritten. Everything else
(`trial`, `passage`, `passage_fact`) is derived from them and can be rebuilt.
"""

from datetime import date, datetime

from sqlalchemy import (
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
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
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
