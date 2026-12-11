"""Human review decisions on claims: append-only.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "claim_review",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        # RESTRICT: a claim a person has ruled on cannot be deleted along with its draft
        sa.Column(
            "draft_claim_id",
            sa.Integer,
            sa.ForeignKey("draft_claim.id", ondelete="RESTRICT"),
            nullable=False,
        ),  # fmt: skip
        sa.Column("decision", sa.String(24), nullable=False),
        sa.Column("cause", sa.String(24), nullable=False),
        sa.Column("generated_text", sa.Text, nullable=False),
        sa.Column("source_passage_id", sa.String(32)),
        sa.Column("source_text", sa.Text),
        sa.Column("final_text", sa.Text),
        sa.Column("reviewer", sa.String(120), nullable=False),
        sa.Column("note", sa.Text),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),  # fmt: skip
        sa.CheckConstraint(
            "decision IN ('accept_generated', 'accept_source', 'edit', 'reject')",
            name="ck_claim_review_decision",
        ),
        sa.CheckConstraint(
            "cause IN ('source_error', 'model_error', 'neither', 'undetermined')",
            name="ck_claim_review_cause",
        ),
    )
    op.create_index("ix_claim_review_draft_claim_id", "claim_review", ["draft_claim_id"])
    # A decision is a record of what a person said at the time. A change of mind is a
    # new row; the old one stays. The database refuses anything else, whoever asks.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION claim_review_is_append_only() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'claim_review is append-only: add a new row instead';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER claim_review_no_change BEFORE UPDATE OR DELETE ON claim_review
        FOR EACH ROW EXECUTE FUNCTION claim_review_is_append_only()
        """
    )


def downgrade() -> None:
    op.drop_table("claim_review")
    op.execute("DROP FUNCTION claim_review_is_append_only()")
