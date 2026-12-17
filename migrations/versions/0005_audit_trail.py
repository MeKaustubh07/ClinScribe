"""The audit trail: an append-only, hash-chained table, and a restricted role for the
application.

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

APP_ROLE = "clinscribe_app"
# What the application may do. No UPDATE and no DELETE on anything: it adds rows.
READ_ONLY = ("trial", "passage", "passage_fact", "passage_embedding", "raw_study")
ADD_ONLY = ("draft", "draft_claim", "run_config", "llm_cache", "claim_review", "audit_event")


def upgrade() -> None:
    op.add_column("draft", sa.Column("created_by", sa.String(120)))
    op.add_column(
        "draft_claim",
        sa.Column("supersedes_claim_id", sa.Integer, sa.ForeignKey("draft_claim.id")),
    )
    op.create_table(
        "audit_event",
        # no identity: the writer assigns the next number under a lock, so there are no gaps
        sa.Column("seq", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("event_id", pg.UUID(as_uuid=False), nullable=False, unique=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.String(120), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        # plain numbers, not foreign keys: an event must stand alone, and must not be
        # removed or blocked by anything that happens to the rows it describes
        sa.Column("draft_id", sa.Integer),
        sa.Column("claim_id", sa.Integer),
        sa.Column("config_hash", sa.String(64)),
        sa.Column("model_id", sa.String(128)),
        sa.Column("prompt_hash", sa.String(64)),
        sa.Column("cited_passage_ids", pg.ARRAY(sa.String)),
        sa.Column("text_before", sa.Text),
        sa.Column("text_after", sa.Text),
        sa.Column("reason", sa.Text),
        sa.Column("details", pg.JSONB, nullable=False),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("row_hash", sa.String(64), nullable=False, unique=True),
    )
    op.create_index("ix_audit_event_draft_id", "audit_event", ["draft_id"])
    op.execute(
        """
        CREATE OR REPLACE FUNCTION audit_event_is_append_only() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'audit_event is append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_event_no_change BEFORE UPDATE OR DELETE ON audit_event
        FOR EACH ROW EXECUTE FUNCTION audit_event_is_append_only()
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_event_no_truncate BEFORE TRUNCATE ON audit_event
        FOR EACH STATEMENT EXECUTE FUNCTION audit_event_is_append_only()
        """
    )
    # The role the application works as. Creating a role needs a privilege the owner of
    # these tables may not have; where it does not, an administrator creates the role
    # once (scripts/create_roles.sql), before this migration runs.
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                BEGIN
                    CREATE ROLE {APP_ROLE} NOLOGIN;
                EXCEPTION WHEN insufficient_privilege THEN
                    RAISE NOTICE 'role {APP_ROLE} not created: run scripts/create_roles.sql';
                END;
            END IF;
        END $$
        """
    )
    for statement in grants():
        op.execute(
            f"""
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                    {statement};
                END IF;
            END $$
            """
        )


def grants() -> list[str]:
    return [
        f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}",
        f"GRANT SELECT ON {', '.join(READ_ONLY + ADD_ONLY)} TO {APP_ROLE}",
        f"GRANT INSERT ON {', '.join(ADD_ONLY)} TO {APP_ROLE}",
        f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}",
    ]


def downgrade() -> None:
    op.drop_table("audit_event")
    op.execute("DROP FUNCTION audit_event_is_append_only()")
    op.drop_column("draft_claim", "supersedes_claim_id")
    op.drop_column("draft", "created_by")
