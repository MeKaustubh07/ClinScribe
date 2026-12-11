"""Retrieval against a real PostgreSQL database with a small hand-built corpus."""

from datetime import date

import pytest
from sqlalchemy import select

from clinscribe.core.models import EvalItem, EvalRun, RunConfig
from clinscribe.evaluation.silver import run_silver_eval, sample_targets
from clinscribe.ingestion.sync import sync
from clinscribe.retrieval.dense import DenseSearch
from clinscribe.retrieval.embedder import HashEmbedder, embed_corpus
from clinscribe.retrieval.filters import TrialMeta, matches
from clinscribe.retrieval.hybrid import HybridRetriever
from clinscribe.retrieval.keyword import BM25Keyword, PostgresKeyword
from clinscribe.retrieval.rerank import OverlapReranker
from clinscribe.retrieval.types import RetrievalFilters
from tests.conftest import FakeRegistry, make_study

pytestmark = pytest.mark.integration


def criteria(*inclusion: str, exclusion: tuple[str, ...] = ("Pregnancy",)) -> str:
    lines = ["Inclusion Criteria:", ""] + [f"* {c}" for c in inclusion]
    lines += ["", "Exclusion Criteria:", ""] + [f"* {c}" for c in exclusion]
    return "\n".join(lines) + "\n"


@pytest.fixture
def corpus(session_factory):
    """Seven trials. 1 and 2 are sister trials (same sponsor and drug)."""
    studies = [
        make_study("NCT00000001", criteria=criteria("LVEF <= 40%", "NYHA class II-IV")),
        make_study("NCT00000002", criteria=criteria("LVEF <= 40%", "NT-proBNP >= 600 pg/mL")),
        make_study("NCT00000003", sponsor="Beta Bio", interventions=[("DRUG", "Drug Y")],
                   criteria=criteria("LVEF <= 35%", "Age >= 18 years")),
        make_study("NCT00000004", sponsor="Gamma", interventions=[("DEVICE", "Pump Z")],
                   phases=["PHASE2"], criteria=criteria("Reduced ejection fraction below 40%")),
        make_study("NCT00000005", sponsor="Delta", interventions=[("DRUG", "Drug W")],
                   conditions=["Atrial Fibrillation"], criteria=criteria("LVEF <= 40%")),
        make_study("NCT00000006", sponsor="Epsilon", interventions=[("DRUG", "Drug V")],
                   criteria=criteria("LVEF <= 40%", "eGFR >= 30 mL/min")),
        make_study("NCT00000007", sponsor="Zeta", interventions=[("DRUG", "Drug U")],
                   criteria=criteria("Serum potassium <= 5.0 mmol/L")),
    ]  # fmt: skip
    sync(session_factory, FakeRegistry(studies).client())
    embedder = HashEmbedder()
    embed_corpus(session_factory, embedder)
    return embedder


def trials_of(ids):
    return {passage_id.split(":")[0] for passage_id in ids}


@pytest.fixture(params=["pg", "bm25", "dense"])
def leg(request, session_factory, corpus):
    if request.param == "pg":
        return PostgresKeyword(session_factory)
    if request.param == "bm25":
        return BM25Keyword(session_factory)
    return DenseSearch(session_factory, corpus)


@pytest.mark.req("R-010")
def test_every_leg_finds_the_obvious_match(leg):
    ids = leg.search("LVEF 40%", RetrievalFilters(), k=20)
    assert "NCT00000001:inc:1" in ids


@pytest.mark.req("R-011")
def test_target_trial_never_appears(leg):
    filters = RetrievalFilters(exclude_nct_ids=frozenset({"NCT00000001"}))
    assert "NCT00000001" not in trials_of(leg.search("LVEF 40% NYHA", filters, k=50))


@pytest.mark.req("R-011")
def test_family_never_appears(leg, session_factory):
    with session_factory() as session:
        family = session.execute(select_family("NCT00000001")).scalar_one()
        sister = session.execute(select_family("NCT00000002")).scalar_one()
    assert family == sister  # the fixture really does contain sister trials
    filters = RetrievalFilters(exclude_family_ids=frozenset({family}))
    found = trials_of(leg.search("LVEF 40% NT-proBNP NYHA", filters, k=50))
    assert not found & {"NCT00000001", "NCT00000002"}
    assert found  # other trials are still returned


def select_family(nct_id):
    from sqlalchemy import text

    return text("SELECT family_id FROM trial WHERE nct_id = :n").bindparams(n=nct_id)


@pytest.mark.req("R-010")
def test_metadata_filters(leg):
    everything = "LVEF ejection fraction 40% potassium age"
    assert "NCT00000005" not in trials_of(leg.search(everything, RetrievalFilters(), k=50))
    not_only_hf = RetrievalFilters(target_indication_only=False)
    assert "NCT00000005" in trials_of(leg.search(everything, not_only_hf, k=50))

    phase2 = RetrievalFilters(phases=("PHASE2",))
    assert trials_of(leg.search(everything, phase2, k=50)) == {"NCT00000004"}

    devices = RetrievalFilters(intervention_type="DEVICE")
    assert trials_of(leg.search(everything, devices, k=50)) == {"NCT00000004"}


@pytest.mark.req("R-011")
def test_time_cut_off(leg):
    # every fixture trial was first posted on 2015-03-01
    before = RetrievalFilters(posted_before=date(2015, 3, 1))
    after = RetrievalFilters(posted_before=date(2015, 3, 2))
    assert leg.search("LVEF 40%", before, k=50) == []
    assert leg.search("LVEF 40%", after, k=50)


@pytest.mark.req("R-011")
def test_sql_and_python_filters_agree(session_factory, corpus):
    """The two forms of the filter must select the same trials."""
    from sqlalchemy import text

    from clinscribe.retrieval.filters import sql_condition

    cases = [
        RetrievalFilters(),
        RetrievalFilters(target_indication_only=False),
        RetrievalFilters(phases=("PHASE2",)),
        RetrievalFilters(intervention_type="DEVICE"),
        RetrievalFilters(exclude_nct_ids=frozenset({"NCT00000003", "NCT00000006"})),
        RetrievalFilters(posted_before=date(2015, 3, 1)),
        RetrievalFilters(phases=("PHASE3",), exclude_nct_ids=frozenset({"NCT00000007"})),
    ]
    with session_factory() as session:
        trials = session.execute(text("SELECT * FROM trial")).all()
        for filters in cases:
            where, params = sql_condition(filters)
            by_sql = set(
                session.execute(
                    text(
                        "SELECT DISTINCT t.nct_id FROM passage p "
                        f"JOIN trial t ON t.nct_id = p.nct_id WHERE {where}"
                    ),
                    params,
                ).scalars()
            )
            by_python = {
                t.nct_id for t in trials
                if matches(
                    TrialMeta(t.nct_id, t.family_id, frozenset(t.phases),
                              frozenset(t.intervention_types), t.first_posted,
                              t.is_target_indication),
                    filters,
                )
            }  # fmt: skip
            assert by_sql == by_python, filters


@pytest.mark.req("R-010")
def test_bm25_ranks_the_rare_term_above_the_common_one(session_factory, corpus):
    """IDF at work: 'potassium' is in one passage, 'LVEF' in several."""
    ids = BM25Keyword(session_factory).search("LVEF potassium", RetrievalFilters(), k=5)
    assert ids[0] == "NCT00000007:inc:1"


@pytest.mark.req("R-010")
def test_hybrid_fuses_deduplicates_and_counts_support(session_factory, corpus):
    retriever = HybridRetriever(
        session_factory, BM25Keyword(session_factory), DenseSearch(session_factory, corpus)
    )
    results = retriever.search("LVEF 40%", RetrievalFilters(), k=10)

    texts = [r.text for r in results]
    assert texts.count("LVEF <= 40%") == 1  # the same criterion from three trials, shown once
    lvef40 = next(r for r in results if r.text == "LVEF <= 40%")
    assert lvef40.support_count == 3  # trials 1, 2 and 6 (trial 5 is not a heart-failure trial)
    assert set(lvef40.ranks) <= {"keyword", "dense"} and lvef40.ranks
    assert [r.score for r in results] == sorted((r.score for r in results), reverse=True)

    # with the family excluded, the support count drops to the one remaining trial
    with session_factory() as session:
        family = session.execute(select_family("NCT00000001")).scalar_one()
    filtered = retriever.search(
        "LVEF 40%", RetrievalFilters(exclude_family_ids=frozenset({family})), k=10
    )
    assert next(r for r in filtered if r.text == "LVEF <= 40%").support_count == 1


class _PreferPotassium:
    """A reranker with an obvious opinion, so its effect on the order is unmistakable."""

    name = "prefer-potassium"

    def scores(self, query, texts):
        return [1.0 if "potassium" in text.lower() else 0.0 for text in texts]


@pytest.mark.req("R-013")
def test_reranker_reorders_the_fused_list(session_factory, corpus):
    legs = (BM25Keyword(session_factory), DenseSearch(session_factory, corpus))
    plain = HybridRetriever(session_factory, *legs).search("LVEF potassium", RetrievalFilters())
    reranked = HybridRetriever(session_factory, *legs, reranker=_PreferPotassium()).search(
        "LVEF potassium", RetrievalFilters()
    )

    assert all(r.rerank_score is None for r in plain)
    assert "potassium" in reranked[0].text.lower() and reranked[0].rerank_score == 1.0
    # the reranker only re-orders: same passages, still one per criterion, same evidence
    assert {r.passage_id for r in reranked} == {r.passage_id for r in plain}
    assert {r.passage_id: r.support_count for r in reranked} == {
        r.passage_id: r.support_count for r in plain
    }
    # ties keep the fused order
    rest = [r.passage_id for r in reranked if r.rerank_score == 0.0]
    assert rest == [r.passage_id for r in plain if r.passage_id in rest]


@pytest.mark.req("R-013")
def test_reranker_can_promote_from_beyond_the_requested_k(session_factory, corpus):
    legs = (BM25Keyword(session_factory), DenseSearch(session_factory, corpus))
    filters = RetrievalFilters()
    plain = HybridRetriever(session_factory, *legs).search("LVEF 40%", filters, k=1)
    assert "potassium" not in plain[0].text.lower()
    # "potassium" is not in the query, so only the dense leg's long tail can supply it
    promoted = HybridRetriever(session_factory, *legs, reranker=_PreferPotassium()).search(
        "LVEF 40%", filters, k=1
    )
    assert "potassium" in promoted[0].text.lower()
    # and a leakage guard still holds after reranking
    guarded = HybridRetriever(session_factory, *legs, reranker=_PreferPotassium()).search(
        "LVEF 40%", RetrievalFilters(exclude_nct_ids=frozenset({"NCT00000007"})), k=10
    )
    assert "NCT00000007" not in {r.nct_id for r in guarded}


def test_a_shorter_list_is_the_start_of_a_longer_one(session_factory, corpus):
    # the coverage experiment searches once at the largest k and cuts the list
    legs = (BM25Keyword(session_factory), DenseSearch(session_factory, corpus))
    for reranker in (None, OverlapReranker()):
        retriever = HybridRetriever(session_factory, *legs, reranker=reranker)
        long = retriever.search("LVEF 40%", RetrievalFilters(), k=6)
        short = retriever.search("LVEF 40%", RetrievalFilters(), k=3)
        assert [p.passage_id for p in short] == [p.passage_id for p in long[:3]]


def test_overlap_reranker_scores_shared_words():
    assert OverlapReranker().scores("LVEF below 40%", ["LVEF 40%", "potassium"]) == [
        pytest.approx(2 / 3),
        0.0,
    ]


@pytest.mark.req("R-010")
def test_single_leg_modes_and_missing_leg(session_factory, corpus):
    keyword_only = HybridRetriever(session_factory, PostgresKeyword(session_factory), None)
    assert keyword_only.search("LVEF", RetrievalFilters(), mode="keyword")
    with pytest.raises(ValueError, match="no dense retriever"):
        keyword_only.search("LVEF", RetrievalFilters(), mode="hybrid")


@pytest.mark.req("R-010")
def test_embedding_is_resumable_and_per_model(session_factory, corpus):
    assert embed_corpus(session_factory, HashEmbedder()) == 0  # nothing left to do
    assert embed_corpus(session_factory, HashEmbedder(dimensions=32)) > 0  # a second model


@pytest.mark.req("R-003", "R-010")
def test_rebuild_keeps_embeddings_when_the_passages_are_unchanged(session_factory, corpus):
    """Re-running fact extraction must not throw away minutes of embedding work."""
    from sqlalchemy import text as sql

    from clinscribe.ingestion.sync import rebuild_derived

    def counts():
        with session_factory() as session:
            return (
                session.scalar(sql("SELECT count(*) FROM passage_embedding")),
                session.scalar(sql("SELECT count(*) FROM passage_fact")),
            )

    embeddings_before, facts_before = counts()
    assert embeddings_before > 0 and facts_before > 0
    with session_factory.begin() as session:
        session.execute(sql("DELETE FROM passage_fact"))  # as if the extractor had changed

    rebuild_derived(session_factory)

    assert counts() == (embeddings_before, facts_before)


@pytest.mark.req("R-012")
def test_silver_eval_is_recorded_and_reproducible(session_factory, corpus):
    retriever = HybridRetriever(
        session_factory, BM25Keyword(session_factory), DenseSearch(session_factory, corpus)
    )
    kwargs = dict(mode="hybrid", keyword_name="keyword_bm25", embedding_model=corpus.model,
                  n=10, seed="test", min_passages=2, min_facts=1)  # fmt: skip
    first = run_silver_eval(session_factory, retriever, **kwargs)
    second = run_silver_eval(session_factory, retriever, **kwargs)
    run_silver_eval(session_factory, retriever, **{**kwargs, "exclude_family": False})

    assert first["metrics"] == second["metrics"]
    assert first["metrics"]["trials"] >= 4
    exact = first["metrics"]["exact@50"]["mean"]
    assert 0.0 <= exact <= first["metrics"]["ceiling"]["mean"] <= 1.0  # never above the ceiling
    with session_factory() as session:
        runs = session.scalars(select(EvalRun).order_by(EvalRun.id)).all()
        assert len(runs) == 3
        assert runs[0].config_hash == runs[1].config_hash  # same settings, same name
        assert runs[2].config_hash != runs[0].config_hash  # a changed setting changes the hash
        assert runs[0].dataset_version == runs[2].dataset_version
        assert len(session.scalars(select(RunConfig)).all()) == 2
        config = session.get_one(RunConfig, runs[0].config_hash).config
        assert config["leakage"]["exclude_family"] is True and config["rrf_k"] == 60
        items = session.scalars(select(EvalItem).where(EvalItem.eval_run_id == runs[0].id)).all()
        assert len(items) == first["metrics"]["trials"]
    # with no eligible trials the run is still recorded, with empty metrics
    empty = run_silver_eval(session_factory, retriever, **{**kwargs, "min_passages": 99})
    assert empty["metrics"]["trials"] == 0 and empty["metrics"]["exact@10"]["mean"] is None
    assert sample_targets(session_factory, 10, "test") == sample_targets(
        session_factory, 10, "test"
    )
