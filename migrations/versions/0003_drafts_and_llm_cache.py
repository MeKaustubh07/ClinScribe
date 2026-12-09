"""Drafts, their claims, and the cache of model answers.

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _now() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "llm_cache",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("model_id", sa.String(128), nullable=False),
        sa.Column("response", pg.JSONB, nullable=False),
        sa.Column("input_tokens", sa.Integer, nullable=False),
        sa.Column("output_tokens", sa.Integer, nullable=False),
        _now(),
    )
    op.create_table(
        "draft",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("synopsis", pg.JSONB, nullable=False),
        sa.Column(
            "config_hash", sa.String(64), sa.ForeignKey("run_config.config_hash"), nullable=False
        ),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("refusals", pg.JSONB, nullable=False),
        sa.Column("rejected", pg.JSONB, nullable=False),
        sa.Column("cost_usd", sa.Float, nullable=False),
        sa.Column("input_tokens", sa.Integer, nullable=False),
        sa.Column("output_tokens", sa.Integer, nullable=False),
        sa.Column("latency_ms", sa.Float, nullable=False),
        _now(),
    )
    op.create_table(
        "draft_claim",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column(
            "draft_id", sa.Integer, sa.ForeignKey("draft.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("section", sa.String(8), nullable=False),
        sa.Column("facet", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("cited_passage_ids", pg.ARRAY(sa.String), nullable=False),
        sa.Column("adapted", sa.Boolean, nullable=False),
        sa.Column("adaptation_note", sa.Text),
        sa.Column("verdict", sa.String(16)),
        sa.Column("checks", pg.JSONB),
    )
    op.create_index("ix_draft_claim_draft_id", "draft_claim", ["draft_id"])


def downgrade() -> None:
    for table in ("draft_claim", "draft", "llm_cache"):
        op.drop_table(table)
