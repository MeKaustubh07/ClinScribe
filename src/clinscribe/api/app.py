"""The HTTP service: the only way a screen reaches drafting, review and the audit trail.

    POST /login                     name and password in, a signed token out
    POST /guest                     demo mode only: a token for a visitor with no account
    POST /drafts                    author: draft a section from a trial description
    GET  /drafts                    any signed-in user: drafts made through the API
    GET  /drafts/{id}               the draft as it stands: claims, sources, decisions
    GET  /drafts/{id}/options       the thresholds earlier trials used, per numeric topic
    POST /claims/{id}/decision      reviewer: accept, edit or reject one claim
    POST /drafts/{id}/export        reviewer: the approved criteria as a document
    GET  /audit                     auditor: the events, oldest first
    GET  /audit/verify              auditor: recompute the chain
    GET  /health                    no login: is the service and its database up

The service is built by `create_app` from the parts it needs, so tests hand it a test
database and a stand-in drafter, and the real wiring lives in one place (`serve` in
the command line). It holds no state of its own between requests.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.api.auth import (
    GUEST_PREFIX,
    User,
    make_token,
    new_guest,
    read_token,
    verify_password,
)
from clinscribe.generation.schemas import DraftResult, Synopsis
from clinscribe.generation.thresholds import FACET_VARIABLES, ThresholdTable
from clinscribe.retrieval.types import RetrievalFilters
from clinscribe.review import audit, views
from clinscribe.review.decisions import NotFound, ReviewError, ReviewService

Drafter = Callable[[Synopsis, str], DraftResult]  # (trial description, who asked) -> draft


@dataclass(frozen=True)
class Demo:
    """Opening the service to visitors without accounts. A guest may draft, review and
    read the audit trail, but only for drafts they made; the example drafts they may
    only read. Two limits keep a public site from running up a bill: a number of
    drafts per visitor per day, and a total for all guests per day. A visitor can come
    back under a new name, so it is the total that bounds the cost."""

    daily_usd: float = 2.0
    drafts_per_visitor: int = 3
    example_author: str = "example"
    token_minutes: int = 120


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=1, max_length=500)


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["accept_generated", "accept_source", "edit", "reject"]
    cause: Literal["source_error", "model_error", "neither", "undetermined"] | None = None
    final_text: str | None = Field(default=None, max_length=600)
    reason: str | None = Field(default=None, max_length=2000)


def create_app(
    session_factory: sessionmaker[Session],
    *,
    secret: str,
    users: dict[str, dict[str, Any]],
    review: ReviewService | None = None,
    drafter: Drafter | None = None,
    token_minutes: int = 480,
    demo: Demo | None = None,
) -> FastAPI:
    if len(secret) < 32:
        raise ValueError("the API secret must be at least 32 characters")
    if any(name.startswith(GUEST_PREFIX) for name in users):
        raise ValueError(f"a user's name must not start with {GUEST_PREFIX!r}")
    review = review or ReviewService(session_factory)
    app = FastAPI(title="ClinScribe", description=views.NOTICE, version="0.1.0")

    @app.middleware("http")
    async def notice(request: Request, call_next: Any) -> Any:
        response = await call_next(request)
        response.headers["X-ClinScribe-Notice"] = views.NOTICE
        return response

    @app.exception_handler(NotFound)
    async def not_found(_: Request, error: NotFound) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=404)

    @app.exception_handler(ReviewError)
    async def refused(_: Request, error: ReviewError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=422)

    def signed_in(authorization: Annotated[str | None, Header()] = None) -> User:
        scheme, _, token = (authorization or "").partition(" ")
        user = read_token(secret, token) if scheme.lower() == "bearer" else None
        if user is None:
            raise HTTPException(401, "sign in first", {"WWW-Authenticate": "Bearer"})
        return user

    def needs(role: str) -> Callable[[User], User]:
        def check(user: Annotated[User, Depends(signed_in)]) -> User:
            if role not in user.roles:
                raise HTTPException(403, f"this needs the {role} role")
            return user

        return check

    def may_read(user: User, draft_id: int) -> None:
        """A guest reads their own drafts and the examples; anyone else, any draft."""
        if not user.is_guest:
            return
        with session_factory() as session:
            author = views.draft_author(session, draft_id)
        if author != user.name and not (demo and author == demo.example_author):
            raise HTTPException(403, "a guest can open only their own drafts and the examples")

    def may_change(user: User, draft_id: int) -> None:
        if not user.is_guest:
            return
        with session_factory() as session:
            if views.draft_author(session, draft_id) != user.name:
                raise HTTPException(403, "a guest can decide on and export only their own drafts")

    @app.get("/health")
    def health() -> dict[str, Any]:
        with session_factory() as session:
            session.execute(text("SELECT 1"))
        return {"status": "ok", "demo": demo is not None}

    @app.post("/guest")
    def guest() -> dict[str, Any]:
        if demo is None:
            raise HTTPException(404, "this server does not take guests")
        user = new_guest()
        return {
            "token": make_token(secret, user, demo.token_minutes * 60),
            "user": user.name, "roles": sorted(user.roles),
            "limits": {"drafts_per_day": demo.drafts_per_visitor},
        }  # fmt: skip

    @app.post("/login")
    def login(body: LoginIn) -> dict[str, Any]:
        entry = users.get(body.username)
        # the password is checked even for an unknown name, so that a wrong name and a
        # wrong password take the same time and give the same answer
        stored = entry["password_hash"] if entry else "scrypt$16384$8$1$AAAA$AAAA"
        if not verify_password(body.password, stored) or entry is None:
            raise HTTPException(401, "wrong name or password")
        user = User(body.username, frozenset(entry.get("roles", [])))
        return {
            "token": make_token(secret, user, token_minutes * 60),
            "user": user.name, "roles": sorted(user.roles),
        }  # fmt: skip

    @app.post("/drafts", status_code=201)
    def create_draft(
        synopsis: Synopsis, user: Annotated[User, Depends(needs("author"))]
    ) -> dict[str, Any]:
        if drafter is None:
            raise HTTPException(503, "drafting is not configured on this server")
        if user.is_guest and demo is not None:
            with session_factory() as session:
                spent, mine = views.guest_usage_today(session, user.name)
            if mine >= demo.drafts_per_visitor:
                raise HTTPException(
                    429, f"a guest can make {demo.drafts_per_visitor} drafts a day; "
                    "the example drafts are still open to read",
                )  # fmt: skip
            if spent >= demo.daily_usd:
                raise HTTPException(
                    429, "today's budget for guest drafts is used up; the example drafts "
                    "are still open to read, and new drafts are possible again tomorrow",
                )  # fmt: skip
        result = drafter(synopsis, user.name)
        if result.draft_id is None:
            # nothing was saved because no model call succeeded: a fault of the service
            # (a bad or expired key, most likely), not a finding about the trial
            raise HTTPException(
                502, "the model service did not answer, so nothing was drafted; "
                "the server's model key may be missing or expired",
            )  # fmt: skip
        with session_factory() as session:
            return views.draft_view(session, result.draft_id)

    @app.get("/drafts")
    def drafts(user: Annotated[User, Depends(signed_in)]) -> list[dict[str, Any]]:
        authors = (user.name, demo.example_author if demo else user.name) if user.is_guest else None
        with session_factory() as session:
            return views.list_drafts(session, authors=authors)

    @app.get("/drafts/{draft_id}")
    def draft(draft_id: int, user: Annotated[User, Depends(signed_in)]) -> dict[str, Any]:
        may_read(user, draft_id)
        with session_factory() as session:
            return views.draft_view(session, draft_id)

    @app.post("/claims/{claim_id}/decision", status_code=201)
    def decide(
        claim_id: int, body: DecisionIn, user: Annotated[User, Depends(needs("reviewer"))]
    ) -> dict[str, Any]:
        with session_factory() as session:
            may_change(user, views.claim_draft_id(session, claim_id))
        done = review.decide(
            claim_id, decision=body.decision, actor=user.name, cause=body.cause,
            final_text=body.final_text, reason=body.reason,
        )  # fmt: skip
        return {
            "review_id": done.review_id, "event_seq": done.event_seq,
            "new_claim_id": done.new_claim_id, "new_verdict": done.new_verdict,
        }  # fmt: skip

    @app.post("/drafts/{draft_id}/export", status_code=201)
    def export(draft_id: int, user: Annotated[User, Depends(needs("reviewer"))]) -> dict[str, Any]:
        may_change(user, draft_id)
        return views.export(session_factory, draft_id, user.name)

    @app.get("/drafts/{draft_id}/options")
    def options(draft_id: int, user: Annotated[User, Depends(signed_in)]) -> dict[str, Any]:
        """For each topic of this draft that carries a number: the thresholds earlier
        trials set, and how many unrelated groups of trials used each. The drafter picked
        one; the reviewer should see what it picked from."""
        may_read(user, draft_id)
        with session_factory() as session:
            view = views.draft_view(session, draft_id)
        phase = (view["synopsis"] or {}).get("phase")
        filters = RetrievalFilters(phases=(phase,) if isinstance(phase, str) else ())
        table = ThresholdTable(session_factory)
        found: dict[str, list[dict[str, Any]]] = {}
        for facet in sorted({c["facet"] for c in view["claims"]} & set(FACET_VARIABLES)):
            found[facet] = [
                {
                    "kind": row.kind, "threshold": row.shown, "families": row.families,
                    "passage_id": row.passage.passage_id, "nct_id": row.passage.nct_id,
                    "text": row.passage.text,
                }
                for row in table.rows(facet, filters)
            ]  # fmt: skip
        return {"draft_id": draft_id, "options": found, "notice": views.NOTICE}

    @app.get("/audit")
    def audit_events(
        user: Annotated[User, Depends(needs("auditor"))], draft_id: int | None = None
    ) -> list[dict[str, Any]]:
        if user.is_guest:
            if draft_id is None:
                raise HTTPException(403, "a guest reads the audit trail one draft at a time")
            may_read(user, draft_id)
        with session_factory() as session:
            return views.events(session, draft_id)

    @app.get("/audit/verify")
    def audit_verify(_: Annotated[User, Depends(needs("auditor"))]) -> dict[str, Any]:
        result = audit.verify(session_factory)
        return {
            "ok": result.ok, "events": result.events, "head": result.head,
            "broken_at": result.broken_at, "problem": result.problem,
        }  # fmt: skip

    return app
