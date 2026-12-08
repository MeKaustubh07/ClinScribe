"""The week 2 baseline: retrieval quality measured with automatic ("silver") labels.

No human labels exist yet, so this uses the facts extracted in week 1 as a stand-in.

For a target trial X (removed from the search index, with its family):
  * X's own numeric facts are the reference, e.g. (lvef, inclusion, <=, 40).
  * For each variable X uses, search with a query that names the variable and
    describes X, but does NOT contain X's threshold.
  * concept hit: a top-K passage has a fact about the same variable.
  * exact hit:   a top-K passage has the same variable, the same inclusion/exclusion
                 kind, the same operator and the same value.

"Exact recall" answers: did retrieval surface a precedent that uses the very
threshold the real trial chose? It is crude (numeric criteria only, and only as
good as the fact extractor) but it is automatic, repeatable and free.

`ceiling` is the share of reference facts for which ANY allowed passage in the
corpus is an exact match. No retriever can score above it.
"""

import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.core.hashing import content_hash
from clinscribe.evaluation.registry import corpus_version, record_run
from clinscribe.evaluation.stats import bootstrap_ci, mean, percentile
from clinscribe.retrieval.filters import sql_condition
from clinscribe.retrieval.hybrid import HybridRetriever, Mode
from clinscribe.retrieval.types import RetrievalFilters

# What a drafter would search for when it needs a criterion about each variable.
FACET_QUERIES = {
    "lvef": "left ventricular ejection fraction LVEF",
    "age": "age years adults",
    "nyha": "NYHA New York Heart Association functional class",
    "egfr": "renal function eGFR estimated glomerular filtration rate creatinine clearance",
    "creatinine": "serum creatinine renal impairment",
    "nt_probnp": "NT-proBNP natriuretic peptide",
    "bnp": "BNP B-type natriuretic peptide",
    "potassium": "serum potassium hyperkalemia",
    "sodium": "serum sodium hyponatremia",
    "sbp": "systolic blood pressure hypotension hypertension",
    "dbp": "diastolic blood pressure",
    "heart_rate": "heart rate bradycardia tachycardia",
    "hemoglobin": "hemoglobin anemia",
    "bmi": "body mass index BMI obesity",
    "hba1c": "HbA1c glycated hemoglobin diabetes",
}
KS = (10, 50)


@dataclass(frozen=True)
class Target:
    nct_id: str
    family_id: str
    phases: tuple[str, ...]
    context: str  # title, conditions and interventions: what a synopsis would say


def sample_targets(
    session_factory: sessionmaker[Session],
    n: int,
    seed: str,
    min_passages: int = 8,
    min_facts: int = 2,
) -> list[Target]:
    """A fixed, repeatable sample of trials suitable as evaluation targets."""
    with session_factory() as session:
        rows = session.execute(
            text(
                """
                SELECT t.nct_id, t.family_id, t.phases, t.title, t.conditions, t.intervention_names
                FROM trial t
                WHERE t.is_target_indication AND t.has_inclusion_heading AND t.has_exclusion_heading
                  AND (SELECT count(*) FROM passage p
                       WHERE p.nct_id = t.nct_id AND p.is_current) >= :min_passages
                  AND (SELECT count(*) FROM passage_fact f JOIN passage p
                         ON p.id = f.passage_id AND p.raw_hash = f.raw_hash
                       WHERE p.nct_id = t.nct_id AND p.is_current) >= :min_facts
                ORDER BY md5(t.nct_id || :seed)   -- a shuffle that is the same every time
                LIMIT :n
                """
            ),
            {"seed": seed, "n": n, "min_passages": min_passages, "min_facts": min_facts},
        ).all()
    return [
        Target(
            nct_id=row.nct_id, family_id=row.family_id, phases=tuple(row.phases),
            context=" ".join([row.title or "", *row.conditions, *row.intervention_names]),
        )
        for row in rows
    ]  # fmt: skip


def _reference_facts(session: Session, nct_id: str) -> list[Any]:
    return list(
        session.execute(
            text(
                """
                SELECT DISTINCT f.variable, p.kind, f.operator, f.value, f.value_high
                FROM passage_fact f JOIN passage p
                  ON p.id = f.passage_id AND p.raw_hash = f.raw_hash
                WHERE p.nct_id = :nct AND p.is_current
                ORDER BY 1, 2, 3, 4
                """
            ),
            {"nct": nct_id},
        ).all()
    )


def _rounded(value: float, digits: int = 4) -> float | None:
    """None instead of NaN (which JSON cannot store) when there was nothing to average."""
    return None if value != value else round(value, digits)


def _same(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return a is b
    return abs(a - b) <= 0.01 * max(abs(a), abs(b), 1e-9)


def _is_exact(reference: Any, fact: Any) -> bool:
    return (
        fact.variable == reference.variable and fact.kind == reference.kind
        and fact.operator == reference.operator
        and _same(fact.value, reference.value) and _same(fact.value_high, reference.value_high)
    )  # fmt: skip


def _facts_of(session: Session, passage_ids: list[str]) -> dict[str, list[Any]]:
    rows = session.execute(
        text(
            """
            SELECT p.id, f.variable, p.kind, f.operator, f.value, f.value_high
            FROM passage_fact f JOIN passage p
              ON p.id = f.passage_id AND p.raw_hash = f.raw_hash
            WHERE p.is_current AND p.id = ANY(CAST(:ids AS text[]))
            """
        ),
        {"ids": passage_ids},
    ).all()
    by_passage: dict[str, list[Any]] = {}
    for row in rows:
        by_passage.setdefault(row.id, []).append(row)
    return by_passage


def _answerable(session: Session, reference: Any, filters: RetrievalFilters) -> bool:
    """Does any allowed passage in the corpus exactly match this reference fact?"""
    where, params = sql_condition(filters)
    candidates = session.execute(
        text(
            f"""
            SELECT f.variable, p.kind, f.operator, f.value, f.value_high
            FROM passage_fact f
            JOIN passage p ON p.id = f.passage_id AND p.raw_hash = f.raw_hash
            JOIN trial t ON t.nct_id = p.nct_id
            WHERE {where} AND f.variable = :variable AND p.kind = :kind AND f.operator = :operator
            """
        ),
        {**params, "variable": reference.variable, "kind": reference.kind,
         "operator": reference.operator},
    ).all()  # fmt: skip
    return any(_is_exact(reference, fact) for fact in candidates)


def run_silver_eval(
    session_factory: sessionmaker[Session],
    retriever: HybridRetriever,
    *,
    mode: Mode,
    keyword_name: str | None,
    embedding_model: str | None,
    n: int = 200,
    seed: str = "week2-dev",
    exclude_family: bool = True,
    min_passages: int = 8,
    min_facts: int = 2,
) -> dict[str, Any]:
    started_at = datetime.now(UTC)
    targets = sample_targets(session_factory, n, seed, min_passages, min_facts)
    per_trial: dict[str, dict[str, float]] = {}
    latencies: list[float] = []

    for target in targets:
        filters = RetrievalFilters(
            phases=target.phases,
            exclude_nct_ids=frozenset({target.nct_id}),
            exclude_family_ids=frozenset({target.family_id}) if exclude_family else frozenset(),
        )
        with session_factory() as session:
            references = _reference_facts(session, target.nct_id)
        hits = {f"{level}@{k}": 0 for level in ("concept", "exact") for k in KS}
        answerable = 0
        results_by_variable: dict[str, list[str]] = {}
        for variable in sorted({ref.variable for ref in references} & FACET_QUERIES.keys()):
            query = f"{FACET_QUERIES[variable]} {target.context}"
            begin = time.perf_counter()
            results = retriever.search(query, filters, k=max(KS), mode=mode)
            latencies.append((time.perf_counter() - begin) * 1000)
            results_by_variable[variable] = [r.passage_id for r in results]

        usable = [ref for ref in references if ref.variable in results_by_variable]
        with session_factory() as session:
            for reference in usable:
                ranked = results_by_variable[reference.variable]
                facts = _facts_of(session, ranked)
                for k in KS:
                    top = [fact for pid in ranked[:k] for fact in facts.get(pid, [])]
                    hits[f"concept@{k}"] += any(f.variable == reference.variable for f in top)
                    hits[f"exact@{k}"] += any(_is_exact(reference, f) for f in top)
                answerable += _answerable(session, reference, filters)
        if usable:
            per_trial[target.nct_id] = {
                **{name: count / len(usable) for name, count in hits.items()},
                "ceiling": answerable / len(usable),
                "reference_facts": len(usable),
            }

    metrics: dict[str, Any] = {"trials": len(per_trial)}
    for name in [*(f"{level}@{k}" for level in ("concept", "exact") for k in KS), "ceiling"]:
        values = [trial[name] for trial in per_trial.values()]
        low, high = bootstrap_ci(values)
        metrics[name] = {"mean": _rounded(mean(values)), "ci95": [_rounded(low), _rounded(high)]}
    metrics["reference_facts"] = int(sum(t["reference_facts"] for t in per_trial.values()))

    config = {
        "task": "retrieval_silver",
        "mode": mode,
        "keyword": keyword_name if mode != "dense" else None,
        "embedding_model": embedding_model if mode != "keyword" else None,
        "candidates_per_leg": retriever.candidates,
        "rrf_k": retriever.rrf_k if mode == "hybrid" else None,
        "reranker": retriever.reranker.name if retriever.reranker else None,
        "rerank_pool": retriever.rerank_pool if retriever.reranker else None,
        "leakage": {
            "exclude_target": True,
            "exclude_family": exclude_family,
            "posted_before": False,
        },
        "filters": {"phase_overlap": True, "target_indication_only": True},
        "facet_queries": content_hash(FACET_QUERIES),
        "sample": {"n": n, "seed": seed, "min_passages": min_passages, "min_facts": min_facts},
    }
    p50, p95 = _rounded(percentile(latencies, 0.5), 1), _rounded(percentile(latencies, 0.95), 1)
    run_id = record_run(
        session_factory, kind="retrieval_silver", config=config,
        dataset_version=corpus_version(session_factory), split="dev",
        metrics=metrics, items=per_trial, started_at=started_at,
        latency_p50_ms=p50, latency_p95_ms=p95,
    )  # fmt: skip
    return {"run_id": run_id, "config": config, "metrics": metrics,
            "latency_ms": {"p50": p50, "p95": p95}}  # fmt: skip
