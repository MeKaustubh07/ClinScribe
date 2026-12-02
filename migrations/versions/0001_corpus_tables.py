"""Corpus tables: ingest_run, raw_study, quarantine, trial, passage, passage_fact.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

_now = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "ingest_run",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=_now, nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("query", sa.Text, nullable=False),
        sa.Column("since_date", sa.Date),
        sa.Column("page_token", sa.Text),
        sa.Column("pages_done", sa.Integer, nullable=False, server_default="0"),
        sa.Column("api_version", sa.String(32)),
        sa.Column("data_timestamp", sa.String(32)),
        sa.Column("expected_count", sa.Integer),
        sa.Column("seen_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("new_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("updated_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("unchanged_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("quarantined_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("error", sa.Text),
    )
    op.create_table(
        "raw_study",
        sa.Column("nct_id", sa.String(11), primary_key=True),
        sa.Column("content_hash", sa.String(64), primary_key=True),
        sa.Column("payload", pg.JSONB, nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), server_default=_now, nullable=False),
        sa.Column("last_update_posted", sa.Date),
        sa.Column("ingest_run_id", sa.Integer, sa.ForeignKey("ingest_run.id"), nullable=False),
        sa.Column("source_url", sa.Text, nullable=False),
    )
    op.create_table(
        "quarantine",
        sa.Column("content_hash", sa.String(64), primary_key=True),
        sa.Column("nct_id", sa.String(32)),
        sa.Column("ingest_run_id", sa.Integer, sa.ForeignKey("ingest_run.id"), nullable=False),
        sa.Column("error", sa.Text, nullable=False),
        sa.Column("payload", pg.JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_now, nullable=False),
    )
    op.create_table(
        "trial",
        sa.Column("nct_id", sa.String(11), primary_key=True),
        sa.Column("current_hash", sa.String(64), nullable=False),
        sa.Column("title", sa.Text),
        sa.Column("conditions", pg.ARRAY(sa.Text), nullable=False),
        sa.Column("phases", pg.ARRAY(sa.Text), nullable=False),
        sa.Column("intervention_types", pg.ARRAY(sa.Text), nullable=False),
        sa.Column("intervention_names", pg.ARRAY(sa.Text), nullable=False),
        sa.Column("sponsor", sa.Text),
        sa.Column("sponsor_class", sa.String(32)),
        sa.Column("first_posted", sa.Date),
        sa.Column("start_date", sa.Date),
        sa.Column("status", sa.String(64)),
        sa.Column("is_target_indication", sa.Boolean, nullable=False),
        sa.Column("family_id", sa.String(64), nullable=False),
        sa.Column("has_protocol_doc", sa.Boolean, nullable=False),
        sa.Column("parse_used_fallback", sa.Boolean, nullable=False),
        sa.Column("has_inclusion_heading", sa.Boolean, nullable=False),
        sa.Column("has_exclusion_heading", sa.Boolean, nullable=False),
    )
    op.create_index("ix_trial_family_id", "trial", ["family_id"])
    op.create_table(
        "passage",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("raw_hash", sa.String(64), primary_key=True),
        sa.Column("nct_id", sa.String(11), sa.ForeignKey("trial.nct_id"), nullable=False),
        sa.Column("kind", sa.String(9), nullable=False),
        sa.Column("ordinal", sa.Integer, nullable=False),
        sa.Column("parent_id", sa.String(32)),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("char_start", sa.Integer, nullable=False),
        sa.Column("char_end", sa.Integer, nullable=False),
        sa.Column("low_confidence", sa.Boolean, nullable=False),
        sa.Column("is_current", sa.Boolean, nullable=False),
        sa.CheckConstraint("kind in ('inclusion', 'exclusion')", name="ck_passage_kind"),
    )
    op.create_index("ix_passage_nct_id", "passage", ["nct_id"])
    op.create_index("ix_passage_current", "passage", ["nct_id", "is_current"])
    op.create_table(
        "passage_fact",
        sa.Column("fact_id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("passage_id", sa.String(32), nullable=False),
        sa.Column("raw_hash", sa.String(64), nullable=False),
        sa.Column("variable", sa.String(32), nullable=False),
        sa.Column("operator", sa.String(5), nullable=False),
        sa.Column("value", sa.Float, nullable=False),
        sa.Column("value_high", sa.Float),
        sa.Column("unit", sa.String(24), nullable=False),
        sa.Column("raw_span", sa.Text, nullable=False),
        sa.ForeignKeyConstraint(
            ["passage_id", "raw_hash"], ["passage.id", "passage.raw_hash"], ondelete="CASCADE"
        ),
    )
    op.create_index("ix_passage_fact_variable", "passage_fact", ["variable"])


def downgrade() -> None:
    for table in ("passage_fact", "passage", "trial", "quarantine", "raw_study", "ingest_run"):
        op.drop_table(table)
