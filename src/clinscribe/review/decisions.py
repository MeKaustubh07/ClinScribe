"""The review service: a person's decision on a claim, recorded twice over.

The gate can say that a draft and its source disagree. It cannot say which is wrong:
a model flips a comparison, and a registry record has typing errors. That is a
person's call. Each decision writes, in one transaction:

    one row in `claim_review`   what was decided and whose error it was, with both texts
    one row in `audit_event`    the same act as a link in the tamper-evident chain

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

Nothing here changes an existing row. A flagged claim stays "uncertain" in the draft's
record for good; whether it has been reviewed is answered by looking for a decision.
An edit does not alter the claim: it adds a new claim that points back at the one it
replaces, and the new wording goes through the same checks as a drafted one, because
an edited claim is a new claim. The source passage is copied into the decision, so it
still makes sense if the registry record is later corrected.
"""

from dataclasses import dataclass
from typing import Any, Literal, get_args

from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.core.models import ClaimReview, Draft, DraftClaim, RunConfig
from clinscribe.review import audit
from clinscribe.verification.checks import Cited
from clinscribe.verification.gate import Verifier

Decision = Literal["accept_generated", "accept_source", "edit", "reject"]
Cause = Literal["source_error", "model_error", "neither", "undetermined"]
DECISIONS: tuple[str, ...] = get_args(Decision)
CAUSES: tuple[str, ...] = get_args(Cause)
_ACTION = {
    "accept_generated": "CLAIM_ACCEPTED", "accept_source": "CLAIM_ACCEPTED",
    "edit": "CLAIM_EDITED", "reject": "CLAIM_REJECTED",
}  # fmt: skip


class ReviewError(ValueError):
    """The decision cannot be recorded as asked; the message says why, for the reviewer."""


class NotFound(ReviewError):
    pass


@dataclass(frozen=True)
class Recorded:
    review_id: int
    event_seq: int
    new_claim_id: int | None = None  # the claim an edit created
    new_verdict: str | None = None  # what the checks said about the edited wording


@dataclass
class ReviewService:
    session_factory: sessionmaker[Session]
    # Checks an edited claim. None = code checks only (no second model).
    verifier: Verifier | None = None

    def decide(
        self,
        claim_id: int,
        *,
        decision: str,
        actor: str,
        cause: str | None = None,
        final_text: str | None = None,
        reason: str | None = None,
    ) -> Recorded:
        if decision not in DECISIONS:
            raise ReviewError(f"decision must be one of {DECISIONS}")
        if not actor.strip():
            raise ReviewError("a review needs a named reviewer")
        reason = (reason or "").strip() or None
        if decision in ("edit", "reject") and reason is None:
            raise ReviewError(f"a reason is required to {decision} a claim")
        with self.session_factory.begin() as session:
            claim = session.get(DraftClaim, claim_id)
            if claim is None:
                raise NotFound(f"no claim {claim_id}")
            replaced_by = session.scalar(
                select(DraftClaim.id).where(DraftClaim.supersedes_claim_id == claim_id)
            )
            if replaced_by is not None:
                raise ReviewError(
                    f"claim {claim_id} was edited; decide on its replacement, claim {replaced_by}"
                )
            mismatches = (claim.checks or {}).get("mismatches") or []
            if cause is None:
                if mismatches:
                    raise ReviewError(
                        "this claim disagrees with its source: say whose error it was "
                        f"(cause: one of {CAUSES})"
                    )
                cause = "neither"
            if cause not in CAUSES:
                raise ReviewError(f"cause must be one of {CAUSES}")

            source_id = mismatches[0]["source_passage_id"] if mismatches else None
            source_text = mismatches[0]["source_text"] if mismatches else None
            if source_id is None and claim.cited_passage_ids:
                source_id = claim.cited_passage_ids[0]
                source_text = session.execute(
                    text("SELECT text FROM passage WHERE id = :id AND is_current"),
                    {"id": source_id},
                ).scalar_one_or_none()

            new_claim: DraftClaim | None = None
            if decision == "edit":
                final_text = " ".join((final_text or "").split())
                if len(final_text) < 5:
                    raise ReviewError("an edit needs the edited wording (final_text)")
                if final_text == claim.text:
                    raise ReviewError("the edited wording is the same as the claim")
                new_claim = self._edited(session, claim, final_text, reason or "")
            elif decision == "accept_generated":
                final_text = claim.text
            elif decision == "accept_source":
                if source_text is None:
                    raise ReviewError("this claim has no source passage to accept")
                final_text = source_text
            else:
                final_text = None

            review = ClaimReview(
                draft_claim_id=claim_id, decision=decision, cause=cause,
                generated_text=claim.text, source_passage_id=source_id, source_text=source_text,
                final_text=final_text, reviewer=actor.strip(), note=reason,
            )  # fmt: skip
            session.add(review)
            session.flush()

            draft = session.get(Draft, claim.draft_id)
            stored = session.get(RunConfig, draft.config_hash) if draft else None
            config = stored.config if stored else {}
            details: dict[str, Any] = {
                "decision": decision, "cause": cause, "review_id": review.id,
                "gate_verdict": claim.verdict, "source_passage_id": source_id,
                "mismatches": [
                    {"generated": m["generated"], "source": m["source"]} for m in mismatches
                ],
            }  # fmt: skip
            if new_claim is not None:
                details |= {"new_claim_id": new_claim.id, "new_gate_verdict": new_claim.verdict}
            event = audit.append(
                session,
                audit.AuditEventIn(
                    actor=actor, action=_ACTION[decision], draft_id=claim.draft_id,
                    claim_id=claim_id, config_hash=draft.config_hash if draft else None,
                    model_id=(config.get("model") or {}).get("model_id"),
                    prompt_hash=config.get("prompt_hash"),
                    cited_passage_ids=list(claim.cited_passage_ids),
                    text_before=claim.text, text_after=final_text, reason=reason, details=details,
                ),
            )  # fmt: skip
            return Recorded(
                review.id, event.seq,
                new_claim.id if new_claim else None, new_claim.verdict if new_claim else None,
            )  # fmt: skip

    def _edited(self, session: Session, claim: DraftClaim, wording: str, reason: str) -> DraftClaim:
        """The reviewer's wording as a new claim, checked against the same citations."""
        cited = {
            row.id: Cited(row.id, row.kind, row.text)
            for row in session.execute(
                text("SELECT id, kind, text FROM passage WHERE id = ANY(:ids) AND is_current"),
                {"ids": list(claim.cited_passage_ids)},
            )
        }
        result = (self.verifier or Verifier(None)).verify(
            kind=claim.kind, text=wording, cited_ids=list(claim.cited_passage_ids),
            adapted=False, available=cited,
        )  # fmt: skip
        new_claim = DraftClaim(
            draft_id=claim.draft_id, position=claim.position, section=claim.section,
            facet=claim.facet, kind=claim.kind, text=wording,
            cited_passage_ids=list(claim.cited_passage_ids), adapted=True,
            adaptation_note=f"edited by a reviewer: {reason}", verdict=result.verdict,
            checks={
                "checks": [
                    {"name": c.name, "status": c.status, "detail": c.detail}
                    for c in result.checks
                ],
                "entailment": result.entailment, "reasons": result.reasons,
                "mismatches": [dict(m) for c in result.checks for m in c.mismatches],
            },
            supersedes_claim_id=claim.id,
        )  # fmt: skip
        session.add(new_claim)
        session.flush()
        return new_claim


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
    """One decision, from the command line. Returns the review's id."""
    return ReviewService(session_factory).decide(
        claim_id, decision=decision, actor=reviewer, cause=cause, final_text=final_text,
        reason=note,
    ).review_id  # fmt: skip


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
