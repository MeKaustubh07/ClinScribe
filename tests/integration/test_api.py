"""The service end to end: sign in, draft, review each claim, export, audit.

It runs as the application's restricted database role, so everything the API does is
shown to need no right to change or delete a row.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from clinscribe.api.app import Demo, create_app
from clinscribe.api.auth import hash_password
from clinscribe.core.llm import FakeProvider
from clinscribe.review.decisions import ReviewService
from tests.integration.test_drafting import (  # noqa: F401  (retriever is a fixture)
    SYNOPSIS,
    _criterion,
    _judge,
    gated,
    retriever,
)

pytestmark = pytest.mark.integration

SECRET = "an-api-secret-of-at-least-32-characters"
PASSWORD = "a long password"
USERS = {
    name: {"roles": roles, "password_hash": hash_password(PASSWORD)}
    for name, roles in {
        "a.author": ["author"], "r.reviewer": ["reviewer"], "q.auditor": ["auditor"],
        "k.everything": ["author", "reviewer", "auditor"],
    }.items()
}  # fmt: skip


def build(retriever, app_session_factory, **extra):  # noqa: F811
    drafted = FakeProvider(
        lambda *_: {
            "criteria": [
                _criterion("LVEF <= 40%"),  # as the source has it
                _criterion("LVEF >= 40%"),  # the comparison turned round
                _criterion("LVEF <= 38%", adapted=True, adaptation_note="tightened"),
            ]
        }
    )

    def drafter(synopsis, actor):
        flow = gated(retriever, drafted, _judge("entails"))
        return flow.run(synopsis, save_to=app_session_factory, actor=actor)

    app = create_app(
        app_session_factory, secret=SECRET, users=USERS, drafter=drafter,
        review=ReviewService(app_session_factory), **extra,
    )  # fmt: skip
    app.state.drafter = drafter
    return TestClient(app)


@pytest.fixture
def client(retriever, app_session_factory):  # noqa: F811
    return build(retriever, app_session_factory)


def sign_in(client, name):
    response = client.post("/login", json={"username": name, "password": PASSWORD})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['token']}"}


def events(session_factory):
    with session_factory() as session:
        return [
            (row.action, row.actor)
            for row in session.execute(text("SELECT action, actor FROM audit_event ORDER BY seq"))
        ]


@pytest.mark.req("R-053")
def test_nothing_without_signing_in_and_nothing_beyond_ones_role(client):
    assert client.get("/health").json() == {"status": "ok", "demo": False}
    assert client.post("/guest").status_code == 404  # not a demo server: no guests
    assert client.get("/health").headers["X-ClinScribe-Notice"].endswith("Not for clinical use.")
    for method, path in [("get", "/drafts"), ("get", "/drafts/1"), ("get", "/audit"),
                         ("post", "/drafts"), ("post", "/claims/1/decision")]:  # fmt: skip
        assert getattr(client, method)(path).status_code == 401
    assert client.get("/drafts", headers={"Authorization": "Bearer made.up"}).status_code == 401
    for name, password in [("r.reviewer", "wrong"), ("nobody", PASSWORD)]:
        refused = client.post("/login", json={"username": name, "password": password})
        assert refused.status_code == 401 and refused.json()["detail"] == "wrong name or password"

    reviewer, author = sign_in(client, "r.reviewer"), sign_in(client, "a.author")
    assert client.post("/drafts", json=SYNOPSIS, headers=reviewer).status_code == 403
    decision = {"decision": "accept_generated"}
    assert client.post("/claims/1/decision", json=decision, headers=author).status_code == 403
    assert client.get("/audit", headers=reviewer).status_code == 403
    assert client.get("/audit/verify", headers=author).status_code == 403


@pytest.mark.req("R-050", "R-053")
def test_draft_review_export_and_audit(client, session_factory):
    author, reviewer = sign_in(client, "a.author"), sign_in(client, "r.reviewer")
    auditor = sign_in(client, "q.auditor")

    bad = client.post("/drafts", json={**SYNOPSIS, "phase": "PHASE9"}, headers=author)
    assert bad.status_code == 422

    created = client.post("/drafts", json=SYNOPSIS, headers=author)
    assert created.status_code == 201
    draft = created.json()
    draft_id = draft["draft_id"]
    assert draft["created_by"] == "a.author" and draft["notice"].endswith("Not for clinical use.")
    by_text = {c["text"]: c for c in draft["claims"]}
    assert {t: c["verdict"] for t, c in by_text.items()} == {
        "LVEF <= 40%": "supported", "LVEF >= 40%": "uncertain", "LVEF <= 38%": "uncertain",
    }  # fmt: skip
    assert all(c["status"] == "pending" for c in draft["claims"])
    # each claim comes with the words of what it cites, and a disagreement with both sides
    assert by_text["LVEF <= 40%"]["citations"][0]["text"] == "LVEF <= 40%"
    flipped = by_text["LVEF >= 40%"]
    assert flipped["mismatches"][0]["generated"] == "lvef >= 40"
    assert flipped["mismatches"][0]["source"] == "lvef <= 40"
    assert events(session_factory) == [("DRAFT_CREATED", "a.author")]
    assert [d["draft_id"] for d in client.get("/drafts", headers=reviewer).json()] == [draft_id]

    def decide(claim, **body):
        return client.post(f"/claims/{claim['claim_id']}/decision", json=body, headers=reviewer)

    # accept: one event
    assert decide(by_text["LVEF <= 40%"], decision="accept_generated").status_code == 201
    assert events(session_factory)[1:] == [("CLAIM_ACCEPTED", "r.reviewer")]

    # a claim that disagrees with its source cannot be decided without saying whose error
    refused = decide(flipped, decision="accept_source")
    assert refused.status_code == 422 and "whose error" in refused.json()["detail"]
    # reject and edit need a reason; an edit needs its wording
    assert decide(flipped, decision="reject", cause="model_error").status_code == 422
    assert (
        decide(
            by_text["LVEF <= 38%"], decision="edit", final_text="LVEF <= 40% at screening"
        ).status_code
        == 422
    )
    assert (
        decide(by_text["LVEF <= 38%"], decision="edit", reason="as the precedent").status_code
        == 422
    )
    assert decide(flipped, decision="approve").status_code == 422  # not a decision
    assert len(events(session_factory)) == 2  # none of the refusals left an event

    # reject: one event
    rejected = decide(flipped, decision="reject", cause="model_error", reason="comparison reversed")
    assert rejected.status_code == 201
    assert events(session_factory)[2:] == [("CLAIM_REJECTED", "r.reviewer")]

    # edit: one event; the new wording is a new claim and went through the checks
    edited = decide(by_text["LVEF <= 38%"], decision="edit", reason="use the precedent's threshold",
                    final_text="LVEF <= 40% at screening")  # fmt: skip
    assert edited.status_code == 201
    assert events(session_factory)[3:] == [("CLAIM_EDITED", "r.reviewer")]
    new_claim_id = edited.json()["new_claim_id"]
    assert new_claim_id and edited.json()["new_verdict"] == "uncertain"  # no second model here
    # the replaced claim can no longer be decided on; its replacement can
    again = decide(by_text["LVEF <= 38%"], decision="accept_generated")
    assert again.status_code == 422 and f"claim {new_claim_id}" in again.json()["detail"]
    assert decide({"claim_id": 999999}, decision="accept_generated").status_code == 404

    now = client.get(f"/drafts/{draft_id}", headers=reviewer).json()
    status = {c["text"]: c for c in now["claims"]}
    assert {t: c["status"] for t, c in status.items()} == {
        "LVEF <= 40%": "accepted", "LVEF >= 40%": "rejected", "LVEF <= 40% at screening": "edited",
    }  # fmt: skip
    assert status["LVEF <= 40% at screening"]["replaces"]["text"] == "LVEF <= 38%"
    assert status["LVEF <= 40% at screening"]["decided_by"] == "r.reviewer"
    assert status["LVEF >= 40%"]["cause"] == "model_error"
    assert now["counts"] == {"pending": 0, "accepted": 1, "edited": 1, "rejected": 1, "removed": 0}
    # the gate's verdicts are as they were: a review adds rows, it changes none
    assert status["LVEF >= 40%"]["verdict"] == "uncertain"

    exported = client.post(f"/drafts/{draft_id}/export", headers=reviewer)
    assert exported.status_code == 201
    document = exported.json()
    assert [c["text"] for c in document["criteria"]] == ["LVEF <= 40%", "LVEF <= 40% at screening"]
    assert "1. LVEF <= 40% [NCT00000001:inc:1]" in document["markdown"]
    assert "LVEF >= 40%" not in document["markdown"]
    assert document["markdown"].endswith("*Draft for human review. Not for clinical use.*")
    assert events(session_factory)[4:] == [("DRAFT_EXPORTED", "r.reviewer")]

    trail = client.get("/audit", params={"draft_id": draft_id}, headers=auditor).json()
    assert [e["seq"] for e in trail] == [1, 2, 3, 4, 5]
    edit_event = trail[3]
    assert (edit_event["text_before"], edit_event["text_after"]) == (
        "LVEF <= 38%", "LVEF <= 40% at screening",
    )  # fmt: skip
    assert edit_event["reason"] == "use the precedent's threshold"
    assert edit_event["model_id"] == "model-x" and edit_event["prompt_hash"]
    assert edit_event["details"]["new_claim_id"] == new_claim_id
    verified = client.get("/audit/verify", headers=auditor).json()
    assert verified["ok"] and verified["events"] == 5
    # the export quotes the event that recorded it, which is still the head of the chain
    assert document["audit"] == {"seq": 5, "row_hash": verified["head"]}


@pytest.mark.req("R-053")
def test_an_export_leaves_out_what_nobody_approved(client):
    author, reviewer = sign_in(client, "a.author"), sign_in(client, "r.reviewer")
    draft_id = client.post("/drafts", json=SYNOPSIS, headers=author).json()["draft_id"]
    document = client.post(f"/drafts/{draft_id}/export", headers=reviewer).json()
    assert document["criteria"] == [] and document["left_out_unreviewed"] == 3
    assert "3 drafted criteria have not been reviewed and are left out" in document["markdown"]
    assert client.post("/drafts/999999/export", headers=reviewer).status_code == 404
    assert client.get("/drafts/999999", headers=reviewer).status_code == 404


@pytest.mark.req("R-023", "R-053")
def test_a_reviewer_can_see_the_thresholds_the_drafter_chose_from(client, session_factory):
    author, reviewer = sign_in(client, "a.author"), sign_in(client, "r.reviewer")
    draft_id = client.post("/drafts", json=SYNOPSIS, headers=author).json()["draft_id"]
    assert client.get(f"/drafts/{draft_id}/options").status_code == 401
    # the test library has three trials with three different limits: none is used by two
    # unrelated groups, so none counts as precedent, and the answer says so by being empty
    body = client.get(f"/drafts/{draft_id}/options", headers=reviewer).json()
    assert body["options"] == {"lvef": []}
    # a fourth, unrelated trial that also uses 40% makes it precedent
    from clinscribe.ingestion.sync import sync
    from tests.conftest import FakeRegistry, make_study

    study = make_study("NCT00000009", sponsor="Sponsor 9", interventions=[("DRUG", "Drug 9")],
                       criteria="Inclusion Criteria:\n\n* LVEF <= 40%\n\nExclusion Criteria:\n\n* Pregnancy\n")  # fmt: skip
    sync(session_factory, FakeRegistry([study]).client())
    rows = client.get(f"/drafts/{draft_id}/options", headers=reviewer).json()["options"]["lvef"]
    assert [(r["kind"], r["threshold"], r["families"]) for r in rows] == [
        ("inclusion", "lvef <= 40 %", 2)
    ]
    assert rows[0]["text"] == "LVEF <= 40%" and rows[0]["nct_id"].startswith("NCT")


def as_guest(client):
    response = client.post("/guest")
    assert response.status_code == 200 and response.json()["user"].startswith("guest-")
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.mark.req("R-054")
def test_a_guest_works_only_on_their_own_drafts_and_within_the_limits(
    retriever,  # noqa: F811
    app_session_factory,
):
    demo = build(retriever, app_session_factory, demo=Demo(daily_usd=5.0, drafts_per_visitor=2))
    assert demo.get("/health").json()["demo"] is True
    example_id = demo.app.state.drafter(SYNOPSIS, "example").draft_id
    staff_id = demo.post("/drafts", json=SYNOPSIS, headers=sign_in(demo, "a.author")).json()[
        "draft_id"
    ]
    one, two = as_guest(demo), as_guest(demo)

    mine = demo.post("/drafts", json=SYNOPSIS, headers=one)
    assert mine.status_code == 201 and mine.json()["created_by"].startswith("guest-")
    mine_id = mine.json()["draft_id"]
    claim_id = mine.json()["claims"][0]["claim_id"]
    # a guest sees their own drafts and the examples, and nothing else exists for them
    assert {d["draft_id"] for d in demo.get("/drafts", headers=one).json()} == {mine_id, example_id}
    assert {d["draft_id"] for d in demo.get("/drafts", headers=two).json()} == {example_id}
    for path in (f"/drafts/{mine_id}", f"/drafts/{mine_id}/options", f"/drafts/{staff_id}"):
        assert demo.get(path, headers=two).status_code == 403
    # an example can be read by any guest, and changed by none
    assert demo.get(f"/drafts/{example_id}", headers=two).status_code == 200
    example_claim = demo.get(f"/drafts/{example_id}", headers=two).json()["claims"][0]["claim_id"]
    accept = {"decision": "accept_generated"}
    assert (
        demo.post(f"/claims/{example_claim}/decision", json=accept, headers=two).status_code == 403
    )
    assert demo.post(f"/drafts/{example_id}/export", headers=two).status_code == 403
    assert demo.post(f"/claims/{claim_id}/decision", json=accept, headers=two).status_code == 403
    # their own draft they review, export and audit like anyone
    assert demo.post(f"/claims/{claim_id}/decision", json=accept, headers=one).status_code == 201
    assert demo.post(f"/drafts/{mine_id}/export", headers=one).status_code == 201
    assert demo.get("/audit", headers=one).status_code == 403  # not the whole trail
    assert demo.get("/audit", params={"draft_id": staff_id}, headers=one).status_code == 403
    trail = demo.get("/audit", params={"draft_id": mine_id}, headers=one).json()
    assert [e["action"] for e in trail] == ["DRAFT_CREATED", "CLAIM_ACCEPTED", "DRAFT_EXPORTED"]
    assert all(e["actor"] == mine.json()["created_by"] for e in trail)
    assert demo.get("/audit/verify", headers=one).json()["ok"]

    # two drafts a day for this visitor; the other visitor is not affected
    assert demo.post("/drafts", json=SYNOPSIS, headers=one).status_code == 201
    third = demo.post("/drafts", json=SYNOPSIS, headers=one)
    assert third.status_code == 429 and "2 drafts a day" in third.json()["detail"]
    assert demo.post("/drafts", json=SYNOPSIS, headers=two).status_code == 201
    # signed-in staff are not guests and are not limited
    for _ in range(3):
        assert (
            demo.post("/drafts", json=SYNOPSIS, headers=sign_in(demo, "a.author")).status_code
            == 201
        )


@pytest.mark.req("R-054")
def test_guest_drafting_stops_when_the_days_budget_is_spent(retriever, app_session_factory):  # noqa: F811
    spent = build(retriever, app_session_factory, demo=Demo(daily_usd=0.0, drafts_per_visitor=5))
    refused = spent.post("/drafts", json=SYNOPSIS, headers=as_guest(spent))
    assert (
        refused.status_code == 429
        and "budget for guest drafts is used up" in refused.json()["detail"]
    )
    # staff can still draft, and nobody may sign up as a name that looks like a guest
    assert (
        spent.post("/drafts", json=SYNOPSIS, headers=sign_in(spent, "a.author")).status_code == 201
    )
    with pytest.raises(ValueError, match="must not start with"):
        create_app(
            app_session_factory,
            secret=SECRET,
            users={"guest-me": {"roles": [], "password_hash": "x"}},
        )


def test_a_model_that_never_answers_is_reported_as_such(retriever, app_session_factory):  # noqa: F811
    def broken(*_):
        raise RuntimeError("AccessDenied: key not valid")

    flow = gated(retriever, FakeProvider(broken), _judge("entails"))
    app = create_app(
        app_session_factory, secret=SECRET, users=USERS,
        drafter=lambda synopsis, actor: flow.run(synopsis, save_to=app_session_factory, actor=actor),
    )  # fmt: skip
    client = TestClient(app)
    answer = client.post("/drafts", json=SYNOPSIS, headers=sign_in(client, "a.author"))
    assert answer.status_code == 502 and "model service did not answer" in answer.json()["detail"]
    assert events(app_session_factory) == []


def test_the_service_does_not_start_with_a_short_secret(app_session_factory):
    with pytest.raises(ValueError, match="at least 32"):
        create_app(app_session_factory, secret="short", users={})
