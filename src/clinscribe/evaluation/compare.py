"""The three-way comparison: the same model, with and without the workflow.

For each test trial (hidden from the search, with its family) the same trial
description is drafted three ways:

    bare        the model alone: no search, no citations, no checks
    retrieval   search + cited drafting, nothing checked
    gated       search + cited drafting + the verification gate (the full workflow)

Holding the model fixed means a difference between columns can only come from what
was built around it. The description comes from the registry record's public fields;
the real eligibility text is the reference and is never shown to the drafter.

What is measured needs no human label, so it is the same ruler for all three:
how many of the real trial's numeric limits the draft states, how many of the draft's
limits the real trial states, how many criteria can be traced to a source, what the
gate did, and what it cost. It does not measure criteria that carry no number, and
"the real trial states it" is a strict proxy for "right".
"""

import time
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.core.llm import LLMProvider, ModelConfig
from clinscribe.evaluation.registry import corpus_version, record_run
from clinscribe.evaluation.silver import sample_targets
from clinscribe.evaluation.stats import bootstrap_ci, mean
from clinscribe.evaluation.synopsis import synopsis_from_record
from clinscribe.evaluation.thresholds import score_thresholds
from clinscribe.generation import baseline
from clinscribe.generation.schemas import DraftResult
from clinscribe.generation.thresholds import ThresholdTable
from clinscribe.generation.workflow import DraftingWorkflow, _save
from clinscribe.retrieval.embedder import Embedder
from clinscribe.retrieval.hybrid import HybridRetriever
from clinscribe.retrieval.types import RetrievalFilters, ScoredPassage
from clinscribe.verification.gate import Verifier

SETUPS = ("bare", "retrieval", "gated")


class MemoRetriever:
    """Remembers search results within a run. The retrieval and gated setups, and both
    models, ask the same questions about the same trial; the answer does not depend on
    who asks, and reranking is the slow part."""

    def __init__(self, inner: HybridRetriever) -> None:
        self._inner = inner
        self._memo: dict[tuple[str, RetrievalFilters, int], list[ScoredPassage]] = {}
        self.candidates, self.rrf_k = inner.candidates, inner.rrf_k
        self.reranker, self.rerank_pool = inner.reranker, inner.rerank_pool

    def search(self, query: str, filters: RetrievalFilters, k: int = 10) -> list[ScoredPassage]:
        key = (query, filters, k)
        if key not in self._memo:
            self._memo[key] = self._inner.search(query, filters, k)
        return self._memo[key]

    def forget(self) -> None:
        self._memo.clear()


def _measure(result: DraftResult, reference: list[tuple[str, str]], setup: str) -> dict[str, Any]:
    claims = result.claims
    score = score_thresholds([(c.kind, c.text) for c in claims], reference)
    verdicts = [c.verdict for c in claims]
    row: dict[str, Any] = {
        "status": result.status,
        "criteria": len(claims),
        "traceable": sum(bool(c.cited_passage_ids) for c in claims),
        "threshold_recall": score.recall,
        "threshold_precision": score.precision,
        "variable_recall": score.variable_recall,
        "draft_bounds": score.draft_bounds,
        "reference_bounds": score.reference_bounds,
        "matched_bounds": score.matched,
        "cost_usd": result.cost_usd,
        "seconds": round(result.latency_ms / 1000, 1),
        "model_calls": result.model_calls,
        "draft_id": result.draft_id,
    }
    if setup == "gated":
        row |= {
            "supported": verdicts.count("supported"),
            "flagged": verdicts.count("uncertain"),
            "removed": len(result.unsupported),
        }
    return row


def run_comparison(
    session_factory: sessionmaker[Session],
    retriever: HybridRetriever,
    provider: LLMProvider,
    models: list[ModelConfig],
    checker: ModelConfig,
    embedder: Embedder,
    *,
    n: int = 30,
    seed: str = "threeway-v1",
    max_cost_usd: float = 15.0,
    retrieval_config: dict[str, Any] | None = None,
    threshold_table: ThresholdTable | None = None,
    log: Any = print,
) -> dict[str, Any]:
    started = datetime.now(UTC)
    memo = MemoRetriever(retriever)
    targets = sample_targets(session_factory, n, seed)
    spent = 0.0
    items: dict[str, dict[str, Any]] = {}
    configs: dict[str, Any] = {}
    stopped = None

    for index, target in enumerate(targets, 1):
        with session_factory() as session:
            payload = session.execute(
                text("SELECT r.payload FROM raw_study r JOIN trial t ON t.nct_id = r.nct_id "
                     "AND t.current_hash = r.content_hash WHERE t.nct_id = :n"),
                {"n": target.nct_id},
            ).scalar_one()  # fmt: skip
            reference = [
                (row.kind, row.text)
                for row in session.execute(
                    text("SELECT kind, text FROM passage WHERE nct_id = :n AND is_current"),
                    {"n": target.nct_id},
                )
            ]
        try:
            synopsis = synopsis_from_record(payload).model_dump()
        except Exception as error:  # a record too thin to describe is skipped, and said so
            log(f"[{index}/{len(targets)}] {target.nct_id} skipped: {type(error).__name__}")
            continue
        filters = RetrievalFilters(
            phases=(synopsis["phase"],),
            exclude_nct_ids=frozenset({target.nct_id}),
            exclude_family_ids=frozenset({target.family_id}),
        )
        memo.forget()
        per_trial: dict[str, Any] = {}
        for model in models:
            flows = {
                "retrieval": DraftingWorkflow(
                    memo, provider, model, embedder=embedder,  # type: ignore[arg-type]
                    retrieval_config=retrieval_config or {}, threshold_table=threshold_table,
                ),
                "gated": DraftingWorkflow(
                    memo, provider, model, embedder=embedder,  # type: ignore[arg-type]
                    verifier=Verifier(provider, checker), retrieval_config=retrieval_config or {},
                    threshold_table=threshold_table,
                ),
            }  # fmt: skip
            for setup in SETUPS:
                begin = time.perf_counter()
                if setup == "bare":
                    bare_model = replace(model, max_tokens=4000)
                    result = baseline.draft_bare(provider, bare_model, synopsis)
                    if result.model_calls:
                        result.draft_id = _save(
                            session_factory, synopsis, baseline.run_config(bare_model), result
                        )
                    configs[f"{model.name}/bare"] = result.config_hash
                else:
                    result = flows[setup].run(synopsis, filters, save_to=session_factory)
                    configs[f"{model.name}/{setup}"] = result.config_hash
                spent += result.cost_usd
                row = _measure(result, reference, setup)
                row["wall_seconds"] = round(time.perf_counter() - begin, 1)
                per_trial[f"{model.name}/{setup}"] = row
            done = per_trial[f"{model.name}/gated"]
            # The gated run reuses the retrieval run's searches and (from the cache) its
            # drafting calls, so on its own it shows only what the gate added. Its real
            # cost and time are the retrieval run's plus that.
            before = per_trial[f"{model.name}/retrieval"]
            done["gate_added_usd"], done["gate_added_seconds"] = done["cost_usd"], done["seconds"]
            done["cost_usd"] = round(before["cost_usd"] + done["cost_usd"], 6)
            done["seconds"] = round(before["seconds"] + done["seconds"], 1)
            log(
                f"[{index}/{len(targets)}] {target.nct_id} {model.name}: "
                f"bare {per_trial[f'{model.name}/bare']['criteria']} / "
                f"retrieval {per_trial[f'{model.name}/retrieval']['criteria']} / "
                f"gated {done['criteria']} criteria "
                f"({done.get('flagged')} flagged, {done.get('removed')} removed); "
                f"spent ${spent:.2f}"
            )
        items[target.nct_id] = per_trial
        if spent >= max_cost_usd:
            stopped = (
                f"stopped after {index} trials: ${spent:.2f} reached the ${max_cost_usd} limit"
            )
            log(stopped)
            break

    metrics = summarise(items)
    metrics["trials"] = len(items)
    metrics["spent_usd"] = round(spent, 4)
    metrics["stopped"] = stopped
    config = {
        "task": "draft_compare", "seed": seed, "n": n, "setups": list(SETUPS),
        "models": [m.name for m in models], "checker": checker.model_id, "configs": configs,
        "threshold_table": threshold_table.describe() if threshold_table else None,
    }  # fmt: skip
    run_id = record_run(
        session_factory, kind="draft_compare", config=config,
        dataset_version=corpus_version(session_factory), split="dev", metrics=metrics,
        items=items, started_at=started, cost_usd=spent,
    )  # fmt: skip
    return {"run_id": run_id, "metrics": metrics}


MEASURES = ("criteria", "threshold_recall", "threshold_precision", "variable_recall",
            "cost_usd", "seconds")  # fmt: skip


def summarise(items: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Mean and 95% interval per setup, resampled by trial. A trial where a measure is
    undefined (a draft with no thresholds has no precision) is left out of that mean."""
    out: dict[str, Any] = {}
    keys = sorted({key for per_trial in items.values() for key in per_trial})
    for key in keys:
        rows = [per_trial[key] for per_trial in items.values() if key in per_trial]
        cell: dict[str, Any] = {"trials": len(rows)}
        for measure in MEASURES:
            values = [float(r[measure]) for r in rows if r.get(measure) is not None]
            if values:
                low, high = bootstrap_ci(values)
                cell[measure] = {"mean": round(mean(values), 4), "n": len(values),
                                 "ci95": [round(low, 4), round(high, 4)]}  # fmt: skip
        total = sum(r["criteria"] for r in rows)
        cell["traceable_share"] = (
            round(sum(r["traceable"] for r in rows) / total, 4) if total else None
        )
        cell["refused"] = sum(r["status"] == "refused" for r in rows)
        if key.endswith("/gated"):
            judged = sum(r["supported"] + r["flagged"] + r["removed"] for r in rows)
            if judged:
                cell["supported_share"] = round(sum(r["supported"] for r in rows) / judged, 4)
                cell["flagged_share"] = round(sum(r["flagged"] for r in rows) / judged, 4)
                cell["removed_share"] = round(sum(r["removed"] for r in rows) / judged, 4)
        out[key] = cell
    return out
