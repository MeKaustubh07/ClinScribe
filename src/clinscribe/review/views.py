"""What a reviewer is shown, and what leaves the system: a draft as it now stands, and
the export of its approved criteria.

Nothing in the tables says "claim 12 is accepted". The state is worked out here, each
time, from the claims and the decisions made on them:

    pending    in the draft, no decision yet
    accepted   the latest decision accepted the drafter's or the source's wording
    edited     the claim is a reviewer's own wording (it replaced an earlier claim)
    rejected   the latest decision rejected it
    removed    the gate took it out of the draft; kept on record, shown on request

Only accepted and edited criteria are exported. There is no way to approve a draft as
a whole.
"""

from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.core.hashing import content_hash
from clinscribe.core.models import ClaimReview, Draft, DraftClaim, RunConfig
from clinscribe.generation.schemas import SECTION_TITLES
from clinscribe.review import audit
from clinscribe.review.decisions import NotFound

NOTICE = "Draft for human review. Not for clinical use."
APPROVED = ("accepted", "edited")


def draft_view(session: Session, draft_id: int) -> dict[str, Any]:
    draft = session.get(Draft, draft_id)
    if draft is None:
        raise NotFound(f"no draft {draft_id}")
    stored = session.get(RunConfig, draft.config_hash)
    config = stored.config if stored else {}
    rows = list(
        session.scalars(
            select(DraftClaim)
            .where(DraftClaim.draft_id == draft_id)
            .order_by(DraftClaim.position, DraftClaim.id)
        )
    )
    by_id = {row.id: row for row in rows}
    replaced = {row.supersedes_claim_id for row in rows if row.supersedes_claim_id}
    latest: dict[int, ClaimReview] = {}
    for made in session.scalars(
        select(ClaimReview)
        .where(ClaimReview.draft_claim_id.in_(by_id) if by_id else text("false"))
        .order_by(ClaimReview.id)
    ):
        latest[made.draft_claim_id] = made
    cited_ids = sorted({pid for row in rows for pid in row.cited_passage_ids})
    passages = {
        p.id: {"passage_id": p.id, "nct_id": p.nct_id, "kind": p.kind, "text": p.text}
        for p in session.execute(
            text("SELECT id, nct_id, kind, text FROM passage WHERE id = ANY(:ids) AND is_current"),
            {"ids": cited_ids},
        )
    }

    claims = []
    for row in rows:
        if row.id in replaced:
            continue  # an earlier wording; reachable through its replacement
        review = latest.get(row.id)
        if review is not None:
            status = "rejected" if review.decision == "reject" else "accepted"
            final_text = review.final_text
        elif row.supersedes_claim_id is not None:
            status, final_text = "edited", row.text
        elif row.verdict == "unsupported":
            status, final_text = "removed", None
        else:
            status, final_text = "pending", None
        checks = row.checks or {}
        previous = by_id.get(row.supersedes_claim_id) if row.supersedes_claim_id else None
        edit = latest.get(previous.id) if previous is not None else None
        decided = review or edit
        claims.append(
            {
                "claim_id": row.id, "section": row.section, "kind": row.kind, "facet": row.facet,
                "text": row.text, "verdict": row.verdict, "reasons": checks.get("reasons", []),
                "mismatches": checks.get("mismatches", []),
                "adapted": row.adapted, "adaptation_note": row.adaptation_note,
                "citations": [passages[pid] for pid in row.cited_passage_ids if pid in passages],
                "status": status, "final_text": final_text,
                "decided_by": decided.reviewer if decided else None,
                "decision": decided.decision if decided else None,
                "cause": decided.cause if decided else None,
                "decision_reason": decided.note if decided else None,
                "replaces": {"claim_id": previous.id, "text": previous.text}
                if previous is not None else None,
            }
        )  # fmt: skip
    counts = {
        s: sum(c["status"] == s for c in claims)
        for s in ("pending", "accepted", "edited", "rejected", "removed")
    }
    return {
        "draft_id": draft.id, "status": draft.status, "created_at": draft.created_at.isoformat(),
        "created_by": draft.created_by, "synopsis": draft.synopsis,
        "config_hash": draft.config_hash, "model_id": (config.get("model") or {}).get("model_id"),
        "not_drafted": draft.refusals, "claims": claims, "counts": counts, "notice": NOTICE,
    }  # fmt: skip


def export(session_factory: sessionmaker[Session], draft_id: int, actor: str) -> dict[str, Any]:
    """The approved criteria as a document, and one DRAFT_EXPORTED event. The export
    quotes that event's number and hash: anyone holding the export can later check that
    the audit trail still contains exactly that event."""
    with session_factory.begin() as session:
        view = draft_view(session, draft_id)
        approved = [c for c in view["claims"] if c["status"] in APPROVED]
        lines = ["## 5 Trial Population", ""]
        criteria = []
        for section, title in SECTION_TITLES.items():
            lines += [f"### {section} {title}", ""]
            for number, claim in enumerate((c for c in approved if c["section"] == section), 1):
                cites = ", ".join(c["passage_id"] for c in claim["citations"])
                lines.append(f"{number}. {claim['final_text']} [{cites}]")
                criteria.append(
                    {
                        "section": section, "number": number, "text": claim["final_text"],
                        "claim_id": claim["claim_id"], "status": claim["status"],
                        "approved_by": claim["decided_by"],
                        "cited_passage_ids": [c["passage_id"] for c in claim["citations"]],
                    }
                )  # fmt: skip
            lines.append("")
        pending = view["counts"]["pending"]
        if pending:
            lines += [f"*{pending} drafted criteria have not been reviewed and are left out.*", ""]
        lines.append(f"*{NOTICE}*")
        markdown = "\n".join(lines)
        event = audit.append(
            session,
            audit.AuditEventIn(
                actor=actor, action="DRAFT_EXPORTED", draft_id=draft_id,
                config_hash=view["config_hash"], model_id=view["model_id"],
                details={
                    "criteria": len(criteria), "left_out_unreviewed": pending,
                    "claim_ids": [c["claim_id"] for c in criteria],
                    "document_hash": content_hash(markdown),
                },
            ),
        )  # fmt: skip
        return {
            "draft_id": draft_id, "markdown": markdown, "criteria": criteria,
            "left_out_unreviewed": pending, "exported_by": actor,
            "audit": {"seq": event.seq, "row_hash": event.row_hash},
            "document_hash": content_hash(markdown), "notice": NOTICE,
        }  # fmt: skip


def list_drafts(
    session: Session, limit: int = 50, authors: tuple[str, ...] | None = None
) -> list[dict[str, Any]]:
    """Drafts made through the service, newest first. `authors` limits the list to
    drafts those people asked for (a guest sees their own and the examples)."""
    rows = session.execute(
        text(
            """
            SELECT d.id, d.status, d.created_at, d.created_by, d.synopsis ->> 'indication' AS
                   indication, count(c.id) AS claims
            FROM draft d LEFT JOIN draft_claim c ON c.draft_id = d.id
            WHERE d.created_by IS NOT NULL
              AND (CAST(:authors AS text[]) IS NULL OR d.created_by = ANY(CAST(:authors AS text[])))
            GROUP BY d.id ORDER BY d.id DESC LIMIT :limit
            """
        ),
        {"limit": limit, "authors": list(authors) if authors is not None else None},
    )
    return [
        {
            "draft_id": r.id, "status": r.status, "created_at": r.created_at.isoformat(),
            "created_by": r.created_by, "indication": r.indication, "claims": r.claims,
        }
        for r in rows
    ]  # fmt: skip


def draft_author(session: Session, draft_id: int) -> str | None:
    draft = session.get(Draft, draft_id)
    if draft is None:
        raise NotFound(f"no draft {draft_id}")
    return draft.created_by


def claim_draft_id(session: Session, claim_id: int) -> int:
    claim = session.get(DraftClaim, claim_id)
    if claim is None:
        raise NotFound(f"no claim {claim_id}")
    return claim.draft_id


def guest_usage_today(session: Session, visitor: str) -> tuple[float, int]:
    """(dollars spent on all guests' drafts today, drafts this visitor made today). The
    day is the database's, in UTC."""
    row = session.execute(
        text(
            """
            SELECT coalesce(sum(cost_usd), 0) AS spent,
                   count(*) FILTER (WHERE created_by = :visitor) AS mine
            FROM draft
            WHERE created_by LIKE 'guest-%'
              AND created_at >= date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            """
        ),
        {"visitor": visitor},
    ).one()
    return float(row.spent), int(row.mine)


def events(session: Session, draft_id: int | None = None, limit: int = 200) -> list[dict[str, Any]]:
    from clinscribe.core.models import AuditEvent

    query = select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(limit)
    if draft_id is not None:
        query = query.where(AuditEvent.draft_id == draft_id)
    return [
        {
            "seq": e.seq, "event_id": e.event_id, "occurred_at": e.occurred_at.isoformat(),
            "actor": e.actor, "action": e.action, "draft_id": e.draft_id, "claim_id": e.claim_id,
            "config_hash": e.config_hash, "model_id": e.model_id, "prompt_hash": e.prompt_hash,
            "cited_passage_ids": e.cited_passage_ids, "text_before": e.text_before,
            "text_after": e.text_after, "reason": e.reason, "details": e.details,
            "prev_hash": e.prev_hash, "row_hash": e.row_hash,
        }
        for e in reversed(list(session.scalars(query)))
    ]  # fmt: skip
