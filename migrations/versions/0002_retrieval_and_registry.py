"""Search columns on passage, the embedding table, and the run registry.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # Generated columns: Postgres fills them in itself whenever `text` changes.
    # tsv     = the passage as normalised word stems, for Postgres full-text search.
    #           Used only by PostgresKeyword, the comparison search; the default
    #           keyword search (BM25Keyword) builds its own index and ignores it.
    # dup_key = a fingerprint of the text ignoring case and punctuation, so that
    #           "Pregnant or breastfeeding." in fifty trials counts as one criterion
    op.execute(
        "ALTER TABLE passage ADD COLUMN tsv tsvector "
        "GENERATED ALWAYS AS (to_tsvector('english', text)) STORED"
    )
    op.execute(
        "ALTER TABLE passage ADD COLUMN dup_key char(32) GENERATED ALWAYS AS "
        "(md5(lower(regexp_replace(text, '[^a-zA-Z0-9]+', ' ', 'g')))) STORED"
    )
    op.execute("CREATE INDEX ix_passage_tsv ON passage USING gin (tsv)")
    op.create_index("ix_passage_dup_key", "passage", ["dup_key"])

    # One row per passage per embedding model. No dimension is fixed on the column,
    # so a 384-number local model and a 1024-number Bedrock model can coexist.
    # No vector index: 24,000 rows are searched exactly in milliseconds.
    op.execute(
        """
        CREATE TABLE passage_embedding (
            passage_id varchar(32) NOT NULL,
            raw_hash   varchar(64) NOT NULL,
            model      varchar(64) NOT NULL,
            embedding  vector NOT NULL,
            PRIMARY KEY (passage_id, raw_hash, model),
            FOREIGN KEY (passage_id, raw_hash)
                REFERENCES passage (id, raw_hash) ON DELETE CASCADE
        )
        """
    )

    op.create_table(
        "run_config",
        sa.Column("config_hash", sa.String(64), primary_key=True),
        sa.Column("config", pg.JSONB, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_table(
        "eval_run",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column(
            "config_hash", sa.String(64), sa.ForeignKey("run_config.config_hash"), nullable=False
        ),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("dataset_version", sa.String(64), nullable=False),
        sa.Column("split", sa.String(32), nullable=False),
        sa.Column("git_sha", sa.String(40)),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("metrics", pg.JSONB),
        sa.Column("cost_usd", sa.Float),
        sa.Column("latency_p50_ms", sa.Float),
        sa.Column("latency_p95_ms", sa.Float),
    )
    op.create_table(
        "eval_item",
        sa.Column("eval_run_id", sa.Integer, sa.ForeignKey("eval_run.id"), primary_key=True),
        sa.Column("item_id", sa.String(64), primary_key=True),
        sa.Column("metrics", pg.JSONB, nullable=False),
        sa.Column("error", sa.Text),
    )


def downgrade() -> None:
    for table in ("eval_item", "eval_run", "run_config", "passage_embedding"):
        op.drop_table(table)
    op.drop_index("ix_passage_dup_key", "passage")
    op.execute("DROP INDEX ix_passage_tsv")
    op.execute("ALTER TABLE passage DROP COLUMN dup_key, DROP COLUMN tsv")
