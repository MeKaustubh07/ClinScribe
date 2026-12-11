"""The drafting workflow on a small real database, with stand-in models."""

import pytest
from sqlalchemy import select

from clinscribe.core.llm import CachingProvider, FakeProvider, ModelConfig
from clinscribe.core.models import Draft, DraftClaim, LLMCache, RunConfig
from clinscribe.generation.checklist import FacetPlan
from clinscribe.generation.fake import copying_provider
from clinscribe.generation.schemas import FacetDraft
from clinscribe.generation.workflow import DraftingWorkflow, WorkflowConfig
from clinscribe.ingestion.sync import sync
from clinscribe.retrieval.dense import DenseSearch
from clinscribe.retrieval.embedder import HashEmbedder, embed_corpus
from clinscribe.retrieval.hybrid import HybridRetriever
from clinscribe.retrieval.keyword import BM25Keyword
from clinscribe.retrieval.types import RetrievalFilters
from clinscribe.verification.gate import Verifier
from tests.conftest import FakeRegistry, make_study

pytestmark = pytest.mark.integration

MODEL = ModelConfig("small", "model-x", input_usd_per_million=1.0, output_usd_per_million=5.0)
SYNOPSIS = {
    "indication": "Chronic heart failure with reduced ejection fraction",
    "phase": "PHASE3",
    "intervention": "Drug X once daily",
    "population": "Adults with symptomatic chronic heart failure",
    "primary_endpoint": "Cardiovascular death or heart failure hospitalisation",
}
CHECKLIST = (
    FacetPlan("lvef", "Ejection fraction", "LVEF ejection fraction", core=True),
    FacetPlan("pregnancy_contraception", "Pregnancy", "pregnancy", core=True),
    FacetPlan("potassium", "Potassium", "serum potassium"),
)


class _TopicFloor:
    """A reranker that scores by shared words, so unrelated passages fall below 0."""

    name = "topic-floor"

    def scores(self, query, texts):
        wanted = set(query.lower().split())
        return [1.0 if wanted & set(t.lower().replace("<=", " ").split()) else -5.0 for t in texts]


@pytest.fixture
def retriever(session_factory):
    def criteria(*inclusion):
        lines = ["Inclusion Criteria:", ""] + [f"* {c}" for c in inclusion]
        return "\n".join([*lines, "", "Exclusion Criteria:", "", "* Pregnancy or lactation", ""])

    studies = [
        make_study(f"NCT0000000{n}", sponsor=f"Sponsor {n}", interventions=[("DRUG", f"Drug {n}")],
                   criteria=criteria(*rules))
        for n, rules in enumerate(
            [("LVEF <= 40%", "NYHA class II-IV"), ("LVEF <= 35%",), ("LVEF ejection fraction < 45%",)],
            start=1,
        )
    ]  # fmt: skip
    sync(session_factory, FakeRegistry(studies).client())
    embedder = HashEmbedder()
    embed_corpus(session_factory, embedder)
    return HybridRetriever(
        session_factory, BM25Keyword(session_factory), DenseSearch(session_factory, embedder),
        reranker=_TopicFloor(),
    )  # fmt: skip


def workflow(retriever, provider, **config):
    return DraftingWorkflow(
        retriever, provider, MODEL, WorkflowConfig(**config), checklist=CHECKLIST
    )


@pytest.mark.req("R-020", "R-021", "R-022")
def test_a_draft_is_cited_sectioned_and_recorded(retriever, session_factory):
    result = workflow(retriever, copying_provider()).run(SYNOPSIS, save_to=session_factory)

    assert result.status == "drafted"
    # every claim cites passages that were retrieved for its own topic
    for claim in result.claims:
        shown = {e.passage_id for e in result.evidence[claim.facet]}
        assert claim.cited_passage_ids and set(claim.cited_passage_ids) <= shown
    # inclusion under 5.2, exclusion under 5.3, each numbered from 1
    assert {(c.section, c.kind) for c in result.claims} == {
        ("5.2", "inclusion"), ("5.3", "exclusion"),
    }  # fmt: skip
    assert [c.number for c in result.claims if c.section == "5.2"] == [1]
    # potassium has no precedent in this corpus: said so, not invented
    assert any(r.startswith("Potassium: no supported precedent") for r in result.refusals)
    assert "potassium" not in result.evidence
    text = result.markdown()
    assert "### 5.2 Inclusion Criteria" in text and "### Not drafted" in text

    with session_factory() as session:
        draft = session.get(Draft, result.draft_id)
        claims = session.scalars(select(DraftClaim).where(DraftClaim.draft_id == draft.id)).all()
        config = session.get(RunConfig, draft.config_hash).config
    assert draft.status == "drafted" and len(claims) == len(result.claims) == 2
    assert draft.cost_usd == pytest.approx(result.cost_usd) and result.model_calls == 2
    assert config["prompt_hash"] and config["model"]["model_id"] == "model-x"
    assert config["retrieval"]["reranker"] == "topic-floor"


@pytest.mark.req("R-020")
def test_an_invented_citation_removes_the_claim(retriever):
    def invent(system, user, schema):
        return {
            "criteria": [
                {"kind": "inclusion", "text": "LVEF below 30 percent",
                 "cited_passage_ids": ["NCT99999999:inc:1"], "adapted": False},
                {"kind": "inclusion", "text": "LVEF at most 40 percent",
                 "cited_passage_ids": ["NCT00000001:inc:1", "NCT99999999:inc:1"], "adapted": True,
                 "adaptation_note": "reworded"},
            ]
        }  # fmt: skip

    checklist_one = workflow(retriever, FakeProvider(invent))
    checklist_one.checklist = CHECKLIST[:1]
    result = checklist_one.run(SYNOPSIS)

    assert [c.text for c in result.claims] == ["LVEF at most 40 percent"]
    assert result.claims[0].cited_passage_ids == ["NCT00000001:inc:1"]  # the invented ID is gone
    assert result.claims[0].adapted
    assert [(r.text, r.reason) for r in result.rejected] == [
        ("LVEF below 30 percent", "cites no passage that was retrieved for this topic")
    ]


@pytest.mark.req("R-021")
def test_refusals(retriever):
    drafter = copying_provider()
    outside = workflow(retriever, drafter).run({**SYNOPSIS, "indication": "Plaque psoriasis"})
    assert outside.status == "refused" and "outside the reference library" in outside.refusals[0]
    assert outside.claims == [] and drafter.calls == []  # refused before any model call

    invalid = workflow(retriever, drafter).run({**SYNOPSIS, "phase": "PHASE9", "secret": "x"})
    assert invalid.status == "refused" and "phase" in invalid.refusals[0]

    # the model finds nothing suitable anywhere: too many core topics empty
    empty = workflow(retriever, FakeProvider(lambda *_: {"criteria": []})).run(SYNOPSIS)
    assert empty.status == "refused" and empty.claims == []
    assert "2 of 2 core topics" in empty.refusals[0]
    assert "Ejection fraction: no suitable precedent among the passages found." in empty.refusals


@pytest.mark.req("R-021")
def test_one_failed_topic_does_not_lose_the_others(retriever):
    def flaky(system, user, schema):
        if "Topic: Pregnancy" in user:
            raise TimeoutError("model did not answer")
        return copying_provider()._handler(system, user, schema)

    result = workflow(retriever, FakeProvider(flaky), max_missing_core_share=0.5).run(SYNOPSIS)
    assert result.status == "drafted" and [c.facet for c in result.claims] == ["lvef"]
    assert any("Pregnancy: drafting failed (TimeoutError" in r for r in result.refusals)


@pytest.mark.req("R-022")
def test_cost_limit_stops_further_model_calls(retriever):
    drafter = copying_provider()  # each call "costs" $0.002
    result = workflow(retriever, drafter, concurrency=1).run(SYNOPSIS, max_cost_usd=0.001)
    assert len(drafter.calls) == 1 and result.cost_usd == pytest.approx(0.002)
    assert any("Pregnancy: not drafted (stopped" in r for r in result.refusals)


@pytest.mark.req("R-022")
def test_identical_requests_are_answered_from_the_cache(retriever, session_factory):
    inner = copying_provider()
    cached = CachingProvider(inner, session_factory)
    first = workflow(retriever, cached).run(SYNOPSIS)
    second = workflow(retriever, cached).run(SYNOPSIS)

    assert len(inner.calls) == 2  # the second run reached the model zero times
    assert (first.cached_calls, second.cached_calls) == (0, 2)
    assert second.cost_usd == 0 and second.claims == first.claims
    with session_factory() as session:
        assert len(session.scalars(select(LLMCache)).all()) == 2
    # a different model is a different question
    other = ModelConfig("big", "model-y", 3.0, 15.0)
    cached.generate(*inner.calls[0], FacetDraft, other)
    assert len(inner.calls) == 3


def test_filters_reach_the_search(retriever):
    result = workflow(retriever, copying_provider()).run(
        SYNOPSIS, RetrievalFilters(exclude_nct_ids=frozenset({"NCT00000001"}))
    )
    assert all(e.nct_id != "NCT00000001" for es in result.evidence.values() for e in es)


# ---- with the verification gate ---------------------------------------------------


def _judge(label):
    answer = {"differences": "none", "label": label, "reason": "judged"}
    return Verifier(FakeProvider(lambda *_: answer), MODEL)


def gated(retriever, drafter, verifier, **config):
    return DraftingWorkflow(
        retriever, drafter, MODEL, WorkflowConfig(**config), checklist=CHECKLIST[:1],
        verifier=verifier,
    )  # fmt: skip


def _criterion(text, cite="NCT00000001:inc:1", **extra):
    return {"kind": "inclusion", "text": text, "cited_passage_ids": [cite], "adapted": False,
            **extra}  # fmt: skip


@pytest.mark.req("R-030")
def test_every_claim_gets_a_verdict_and_stored_checks(retriever, session_factory):
    drafter = FakeProvider(
        lambda *_: {
            "criteria": [
                _criterion("LVEF <= 40%"),  # as cited
                _criterion("LVEF <= 30%"),  # the number was changed
                _criterion("LVEF <= 38%", adapted=True, adaptation_note="tightened"),
            ]
        }
    )
    result = gated(retriever, drafter, _judge("entails")).run(SYNOPSIS, save_to=session_factory)

    by_text = {c.text: c for c in [*result.claims, *result.unsupported]}
    assert by_text["LVEF <= 40%"].verdict == "supported"
    assert by_text["LVEF <= 30%"].verdict == "unsupported"
    assert by_text["LVEF <= 38%"].verdict == "uncertain"  # declared adapted: a person decides
    # the wrong one is out of the draft but kept on the record, with the reason
    assert [c.text for c in result.claims] == ["LVEF <= 40%", "LVEF <= 38%"]
    assert [c.number for c in result.claims] == [1, 2]
    assert "claim says lvef <= 30" in result.unsupported[0].reasons[0]
    assert "**(check)**" in result.markdown() and "LVEF <= 30%" not in result.markdown()

    with session_factory() as session:
        rows = session.scalars(select(DraftClaim).where(DraftClaim.draft_id == result.draft_id))
        stored = {row.text: row for row in rows}
    assert {text: row.verdict for text, row in stored.items()} == {
        "LVEF <= 40%": "supported", "LVEF <= 30%": "unsupported", "LVEF <= 38%": "uncertain",
    }  # fmt: skip
    assert all(row.checks["checks"] for row in stored.values())


@pytest.mark.req("R-030")
def test_one_repair_for_a_topic_the_gate_emptied(retriever):
    def drafter(system, user, schema):
        if "An earlier attempt at this topic was rejected" in user:
            assert "claim says lvef <= 30" in user  # the retry is told what failed
            return {"criteria": [_criterion("LVEF <= 40%")]}
        return {"criteria": [_criterion("LVEF <= 30%")]}

    provider = FakeProvider(drafter)
    result = gated(retriever, provider, _judge("entails")).run(SYNOPSIS)
    assert [c.text for c in result.claims] == ["LVEF <= 40%"]
    assert [c.text for c in result.unsupported] == ["LVEF <= 30%"]  # first attempt kept on record
    assert len(provider.calls) == 2

    # the retry is bounded: a drafter that never learns is asked exactly twice
    stubborn = FakeProvider(lambda *_: {"criteria": [_criterion("LVEF <= 30%")]})
    result = gated(retriever, stubborn, _judge("entails")).run(SYNOPSIS)
    assert len(stubborn.calls) == 2 and result.status == "refused"
    assert any("nothing drafted passed the checks" in r for r in result.refusals)

    # and can be switched off
    once = FakeProvider(lambda *_: {"criteria": [_criterion("LVEF <= 30%")]})
    gated(retriever, once, _judge("entails"), repair=False).run(SYNOPSIS)
    assert len(once.calls) == 1


class _SameMeaning:
    """An embedder that sees through reordering: same words, same vector."""

    model = "same-meaning"

    def embed(self, texts):
        vocabulary = sorted({w for t in texts for w in t.lower().split()})
        vectors = []
        for text in texts:
            words = set(text.lower().split())
            vector = [1.0 if w in words else 0.0 for w in vocabulary]
            length = sum(v * v for v in vector) ** 0.5 or 1.0
            vectors.append([v / length for v in vector])
        return vectors


def test_a_reworded_repeat_is_dropped(retriever):
    drafter = FakeProvider(
        lambda *_: {
            "criteria": [
                _criterion("LVEF <= 40% at screening by echo"),
                _criterion("by echo at screening LVEF <= 40%"),  # the same words, reordered
                _criterion("NYHA class II-IV"),
            ]
        }
    )
    flow = gated(retriever, drafter, None)
    flow.embedder = _SameMeaning()
    result = flow.run(SYNOPSIS)
    assert [c.text for c in result.claims] == [
        "LVEF <= 40% at screening by echo", "NYHA class II-IV",
    ]  # fmt: skip
    assert result.rejected[0].reason == "says the same as an earlier criterion in other words"


@pytest.mark.req("R-031")
def test_an_opposite_direction_is_kept_flagged_and_a_person_rules_on_it(retriever, session_factory):
    from sqlalchemy import text as sql
    from sqlalchemy.exc import DBAPIError

    from clinscribe.review.decisions import open_mismatches, record_review, review_summary

    # the fixture's passage says "LVEF <= 40%"; the drafter turns it round
    drafter = FakeProvider(lambda *_: {"criteria": [_criterion("LVEF >= 40%")]})
    result = gated(retriever, drafter, _judge("entails")).run(SYNOPSIS, save_to=session_factory)

    # not removed, not repaired into a copy, and not supported although the model agreed
    assert len(drafter.calls) == len({user for _, user in drafter.calls})  # no second attempt
    flagged = [c for c in result.claims if c.mismatches]
    assert flagged and all(c.verdict == "uncertain" for c in flagged)
    assert not result.unsupported
    one = flagged[0].mismatches[0]
    assert (one["generated"], one["source"]) == ("lvef >= 40", "lvef <= 40")
    assert "LVEF <= 40%" in one["source_text"]
    assert "draft says: lvef >= 40" in result.markdown()
    assert "source says: lvef <= 40" in result.markdown()

    waiting = [m for m in open_mismatches(session_factory) if m["draft_id"] == result.draft_id]
    assert len(waiting) == len(flagged)
    claim_id = waiting[0]["claim_id"]

    with pytest.raises(ValueError, match="named reviewer"):
        record_review(session_factory, claim_id, decision="accept_source", cause="model_error",
                      reviewer=" ")  # fmt: skip
    with pytest.raises(ValueError, match="cause must be"):
        record_review(session_factory, claim_id, decision="accept_source", cause="typo",
                      reviewer="R. Reviewer")  # fmt: skip
    first = record_review(session_factory, claim_id, decision="accept_source",
                          cause="model_error", reviewer="R. Reviewer")  # fmt: skip
    # a change of mind is a second row, not an edit of the first
    second = record_review(session_factory, claim_id, decision="accept_generated",
                           cause="source_error", reviewer="R. Reviewer", note="source typo")  # fmt: skip
    assert second > first
    assert claim_id not in {m["claim_id"] for m in open_mismatches(session_factory)}
    assert review_summary(session_factory).get("source_error") == 1

    with session_factory() as session:
        rows = session.execute(
            sql("SELECT decision, cause, generated_text, source_text, final_text "
                "FROM claim_review WHERE draft_claim_id = :c ORDER BY id"), {"c": claim_id},
        ).all()  # fmt: skip
        # the gate's verdict is untouched by the review
        verdict = session.execute(
            sql("SELECT verdict FROM draft_claim WHERE id = :c"), {"c": claim_id}
        ).scalar_one()
    assert verdict == "uncertain"
    assert [(r.decision, r.cause) for r in rows] == [
        ("accept_source", "model_error"), ("accept_generated", "source_error"),
    ]  # fmt: skip
    assert rows[0].final_text == rows[0].source_text and "LVEF <= 40%" in rows[0].source_text
    assert rows[1].final_text == rows[1].generated_text == "LVEF >= 40%"

    # the database itself refuses to change or delete a decision
    for statement in ("UPDATE claim_review SET cause = 'neither'", "DELETE FROM claim_review"):
        with pytest.raises(DBAPIError, match="append-only"), session_factory.begin() as session:
            session.execute(sql(statement))


@pytest.mark.req("R-023")
def test_numeric_topics_get_the_thresholds_in_use_and_only_those_topics(retriever, session_factory):
    from clinscribe.generation.thresholds import ThresholdTable
    from clinscribe.retrieval.types import RetrievalFilters

    table = ThresholdTable(session_factory, min_families=1)
    rows = table.rows("lvef", RetrievalFilters())
    assert {(r.kind, r.shown, r.families) for r in rows} == {
        ("inclusion", "lvef <= 40 %", 1), ("inclusion", "lvef <= 35 %", 1),
        ("inclusion", "lvef < 45 %", 1),
    }  # fmt: skip
    # the same leakage guard as the search: a hidden trial's threshold is not in the table
    hidden = table.rows("lvef", RetrievalFilters(exclude_nct_ids=frozenset({"NCT00000001"})))
    assert "lvef <= 40 %" not in {r.shown for r in hidden}
    # a threshold one family uses is not precedent under the default setting
    assert ThresholdTable(session_factory).rows("lvef", RetrievalFilters()) == []
    assert table.rows("pregnancy_contraception", RetrievalFilters()) == []  # no number

    provider = copying_provider()
    flow = DraftingWorkflow(
        retriever, provider, MODEL, WorkflowConfig(), checklist=CHECKLIST, threshold_table=table
    )
    result = flow.run(SYNOPSIS, save_to=session_factory)
    prompts = {("Ejection fraction" in user): user for _, user in provider.calls}
    assert "<thresholds>" in prompts[True] and "<thresholds>" not in prompts[False]
    for row in rows:
        line = f"inclusion | {row.shown} | used by 1 groups of trials | [{row.passage.passage_id}]"
        assert line in prompts[True]
        # every passage the table names is shown to the model and can be cited and checked
        assert row.passage.passage_id in {e.passage_id for e in result.evidence["lvef"]}
    assert flow.run_config()["threshold_table"] == {"per_group": 5, "min_families": 1}
    # without the table the prompt is exactly what it was
    plain = copying_provider()
    workflow(retriever, plain).run(SYNOPSIS)
    assert all("<thresholds>" not in user for _, user in plain.calls)
