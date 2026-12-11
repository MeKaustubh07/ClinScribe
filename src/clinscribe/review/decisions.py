"""Recording what a reviewer decided about a claim.

The gate can say that a draft and its source disagree. It cannot say which is wrong:
a model flips a comparison, and a registry record has typing errors. That is a
person's call, and this module keeps it in a form that can be counted later:

    decision   what happens to the claim
        accept_generated   the drafter's wording goes in the document
        accept_source      the source's wording goes in the document
        edit               the reviewer's own wording goes in (final_text)
        reject             nothing goes in

    cause      whose error it was, if anyone's
        source_error   the source passage is wrong (the draft may have corrected it)
        model_error    the drafter changed something it should not have
        neither        both are acceptable, or the difference does not matter
        undetermined   the reviewer could not tell

Nothing here changes the claim or its verdict. A flagged claim stays "uncertain" in
the draft's record for good; whether it has been reviewed is answered by looking for
a row here. The source passage is copied into the row, so the decision still makes
sense if the registry record is later corrected.
"""

from typing import Any, Literal, get_args

from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.core.models import ClaimReview, DraftClaim

Decision = Literal["accept_generated", "accept_source", "edit", "reject"]
Cause = Literal["source_error", "model_error", "neither", "undetermined"]
DECISIONS: tuple[str, ...] = get_args(Decision)
CAUSES: tuple[str, ...] = get_args(Cause)


def record_review(
    session_factory: sessionmaker[Session],
    claim_id: int,
    *,
    decision: str,
    cause: str,
    reviewer: str,
    final_text: str | None = None,
    note: str | None = None,
) -> int:
    """Add one decision. Returns its id. Raises ValueError on anything inconsistent."""
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS}")
    if cause not in CAUSES:
        raise ValueError(f"cause must be one of {CAUSES}")
    if not reviewer.strip():
        raise ValueError("a review needs a named reviewer")
    with session_factory.begin() as session:
        claim = session.get(DraftClaim, claim_id)
        if claim is None:
            raise ValueError(f"no claim {claim_id}")
        mismatches = (claim.checks or {}).get("mismatches") or []
        source_id = mismatches[0]["source_passage_id"] if mismatches else None
        source_text = mismatches[0]["source_text"] if mismatches else None
        if source_id is None and claim.cited_passage_ids:
            source_id = claim.cited_passage_ids[0]
            source_text = session.execute(
                text("SELECT text FROM passage WHERE id = :id AND is_current"), {"id": source_id}
            ).scalar_one_or_none()
        if decision == "edit":
            if not (final_text or "").strip():
                raise ValueError("an edit needs the edited wording (final_text)")
        elif decision == "accept_generated":
            final_text = claim.text
        elif decision == "accept_source":
            if source_text is None:
                raise ValueError("this claim has no source passage to accept")
            final_text = source_text
        else:
            final_text = None
        review = ClaimReview(
            draft_claim_id=claim_id, decision=decision, cause=cause, generated_text=claim.text,
            source_passage_id=source_id, source_text=source_text, final_text=final_text,
            reviewer=reviewer.strip(), note=note,
        )  # fmt: skip
        session.add(review)
        session.flush()
        return review.id


def open_mismatches(
    session_factory: sessionmaker[Session], draft_id: int | None = None
) -> list[dict[str, Any]]:
    """Claims whose direction disagrees with their source and that nobody has ruled on."""
    reviewed = select(ClaimReview.draft_claim_id)
    query = select(DraftClaim).where(
        DraftClaim.checks["mismatches"].as_string().not_in(("[]", "null")),
        DraftClaim.checks["mismatches"].is_not(None),
        DraftClaim.id.not_in(reviewed),
    )
    if draft_id is not None:
        query = query.where(DraftClaim.draft_id == draft_id)
    with session_factory() as session:
        return [
            {
                "claim_id": row.id, "draft_id": row.draft_id, "facet": row.facet,
                "kind": row.kind, "generated_text": row.text, "verdict": row.verdict,
                "mismatches": (row.checks or {})["mismatches"],
            }
            for row in session.scalars(query.order_by(DraftClaim.draft_id, DraftClaim.position))
        ]  # fmt: skip


def review_summary(session_factory: sessionmaker[Session]) -> dict[str, int]:
    """Latest decision per claim, counted by cause: how often the source was the one
    in error, and how often the drafter."""
    with session_factory() as session:
        rows = session.execute(
            text(
                """
                SELECT cause, count(*) FROM (
                    SELECT DISTINCT ON (draft_claim_id) cause FROM claim_review
                    ORDER BY draft_claim_id, id DESC
                ) latest GROUP BY cause ORDER BY cause
                """
            )
        ).all()
    return {cause: count for cause, count in rows}
