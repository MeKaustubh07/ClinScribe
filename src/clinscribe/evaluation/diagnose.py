"""Two questions a finished three-way comparison leaves open, answered without a model.

1. Where did the real trial's thresholds get lost? Each one is followed through the
   workflow: was it used by any trial the search was allowed to see, was it in the
   passages the search returned, was it in the draft.

2. Where did the draft's thresholds come from? Each is sorted into: the real trial
   uses it; another trial in the corpus uses it; no trial in the corpus uses it. The
   last group is the candidate inventions. "No trial in the corpus" is not "wrong":
   the corpus is 1,324 trials, and a model may know a threshold from elsewhere.

Both read the drafts the comparison stored and re-run the searches. The search is
deterministic, so the passages are the ones the drafter saw.
"""

from collections import Counter, defaultdict
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.evaluation.synopsis import synopsis_from_record
from clinscribe.evaluation.thresholds import Tagged, _same, tagged_bounds
from clinscribe.generation.checklist import CHECKLIST
from clinscribe.generation.thresholds import FACET_VARIABLES, ThresholdTable
from clinscribe.generation.workflow import WorkflowConfig
from clinscribe.retrieval.hybrid import HybridRetriever
from clinscribe.retrieval.types import RetrievalFilters


def _loose(a: Tagged, b: Tagged) -> bool:
    """Same variable, same side, same value; inclusion or exclusion and strict or
    non-strict are ignored. "LVEF <= 40% (inclusion)" and "LVEF < 40% (exclusion)"
    are the same number on the same measurement."""
    from clinscribe.verification.checks import _close

    return a[1:3] == b[1:3] and _close(a[3], b[3])


def corpus_bounds(session: Session) -> dict[str, list[Tagged]]:
    """Every trial's thresholds, read from its current passages."""
    by_trial: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for row in session.execute(text("SELECT nct_id, kind, text FROM passage WHERE is_current")):
        by_trial[row.nct_id].append((row.kind, row.text))
    return {nct_id: tagged_bounds(criteria) for nct_id, criteria in by_trial.items()}


def _shown(
    retriever: HybridRetriever,
    filters: RetrievalFilters,
    config: WorkflowConfig,
    k: int,
    extra: str = "",
) -> list[tuple[str, str]]:
    """The passages the drafter would be handed, as (kind, text): one search per
    checklist topic, the same score floor and the same minimum of supporting trials
    as the workflow. `extra` is appended to every topic's query."""
    shown: list[tuple[str, str]] = []
    for plan in CHECKLIST:
        found = retriever.search(f"{plan.query} {extra}".strip(), filters, k=k)
        if config.score_floor is not None:
            found = [
                p for p in found if p.rerank_score is None or p.rerank_score >= config.score_floor
            ]
        if sum(p.support_count for p in found) < config.min_supporting_trials:
            continue
        shown += [(p.kind, p.text) for p in found]
    return shown


class _Widest:
    """Searches once at the largest k and cuts the list for smaller ones. The reranker
    orders its whole pool before the cut, so the first 8 of 16 are the 8 a search for
    8 returns; a test checks this."""

    def __init__(self, inner: HybridRetriever, k: int) -> None:
        self._inner, self._k = inner, k
        self._memo: dict[tuple[str, RetrievalFilters], list[Any]] = {}

    def search(self, query: str, filters: RetrievalFilters, k: int = 10) -> list[Any]:
        key = (query, filters)
        if key not in self._memo:
            self._memo = {key: self._inner.search(query, filters, self._k)}
        return self._memo[key][:k]


def evidence_coverage(
    session_factory: sessionmaker[Session],
    retriever: HybridRetriever,
    *,
    n: int,
    seed: str,
    ks: tuple[int, ...] = (8, 16),
    contexts: tuple[str, ...] = ("none", "indication"),
    table_sizes: tuple[int, ...] = (),
    skip_run: int | None = None,
    log: Any = print,
) -> dict[str, Any]:
    """Of the real trial's thresholds, the share that is in the evidence, for several
    ways of searching. No model and no draft: this is the most a draft could score.
    Trials used in the comparison run `skip_run` are left out, so a search setting
    chosen here can still be tested on them."""
    from clinscribe.evaluation.silver import sample_targets
    from clinscribe.evaluation.stats import bootstrap_ci, mean

    config = WorkflowConfig()
    widest = _Widest(retriever, max(ks))
    with session_factory() as session:
        used = set()
        if skip_run is not None:
            used = set(
                session.execute(
                    text("SELECT item_id FROM eval_item WHERE eval_run_id = :r"), {"r": skip_run}
                ).scalars()
            )
    targets = [t for t in sample_targets(session_factory, n + len(used), seed)
               if t.nct_id not in used][:n]  # fmt: skip
    rows: dict[str, list[tuple[int, int, int]]] = defaultdict(list)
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
            synopsis = synopsis_from_record(payload)
        except Exception:
            continue
        wanted = tagged_bounds(reference)
        if not wanted:
            continue
        filters = RetrievalFilters(
            phases=(synopsis.phase,),
            exclude_nct_ids=frozenset({target.nct_id}),
            exclude_family_ids=frozenset({target.family_id}),
        )
        line = []
        for context in contexts:
            extra = synopsis.indication if context == "indication" else ""
            for k in ks:
                shown = _shown(widest, filters, config, k, extra)  # type: ignore[arg-type]
                evidence = tagged_bounds(shown)
                hit = sum(any(_same(w, b) for b in evidence) for w in wanted)
                rows[f"{context}/k{k}"].append((hit, len(wanted), len(shown)))
                line.append(f"{context}/k{k} {hit}/{len(wanted)}")
                for size in table_sizes if context == "none" else ():
                    # the same passages plus the threshold table's, as the drafter gets them
                    table = ThresholdTable(session_factory, per_group=size)
                    extra_passages = {
                        row.passage.passage_id: (row.passage.kind, row.passage.text)
                        for facet in FACET_VARIABLES
                        for row in table.rows(facet, filters)
                    }
                    both = tagged_bounds([*shown, *extra_passages.values()])
                    hit = sum(any(_same(w, b) for b in both) for w in wanted)
                    key = f"{context}/k{k}+table{size}"
                    rows[key].append((hit, len(wanted), len(shown) + len(extra_passages)))
                    line.append(f"{key} {hit}/{len(wanted)}")
        log(f"[{index}/{len(targets)}] {target.nct_id}: " + ", ".join(line))
    out: dict[str, Any] = {"seed": seed, "trials": len(next(iter(rows.values()), []))}
    for key, values in rows.items():
        shares = [hit / total for hit, total, _ in values]
        low, high = bootstrap_ci(shares)
        out[key] = {
            "coverage_mean": round(mean(shares), 4), "ci95": [round(low, 4), round(high, 4)],
            "pooled": round(sum(h for h, _, _ in values) / sum(t for _, t, _ in values), 4),
            "passages_per_draft": round(mean([float(c) for _, _, c in values]), 1),
        }  # fmt: skip
    base = rows.get("none/k8")
    for key, values in rows.items():
        if base and key != "none/k8":
            diffs = [a[0] / a[1] - b[0] / b[1] for a, b in zip(values, base, strict=True)]
            low, high = bootstrap_ci(diffs)
            out[key]["minus_none_k8"] = [round(mean(diffs), 4), round(low, 4), round(high, 4)]
    return out


def diagnose(
    session_factory: sessionmaker[Session],
    retriever: HybridRetriever,
    run_id: int,
    *,
    config: WorkflowConfig | None = None,
    log: Any = print,
) -> dict[str, Any]:
    config = config or WorkflowConfig()
    with session_factory() as session:
        items = {
            row.item_id: row.metrics
            for row in session.execute(
                text("SELECT item_id, metrics FROM eval_item WHERE eval_run_id = :r"),
                {"r": run_id},
            )
        }
        trials = {
            row.nct_id: row
            for row in session.execute(text("SELECT nct_id, family_id, phases FROM trial"))
        }
        everything = corpus_bounds(session)
        # if the comparison gave the drafter the threshold table, so does this
        setting = session.execute(
            text("SELECT c.config -> 'threshold_table' FROM eval_run r "
                 "JOIN run_config c USING (config_hash) WHERE r.id = :r"), {"r": run_id},
        ).scalar_one_or_none()  # fmt: skip
    table = ThresholdTable(session_factory, **setting) if setting else None

    funnel: Counter[str] = Counter()
    origin: dict[str, Counter[str]] = defaultdict(Counter)
    per_trial: dict[str, Any] = {}

    for index, (nct_id, setups) in enumerate(sorted(items.items()), 1):
        with session_factory() as session:
            payload = session.execute(
                text("SELECT r.payload FROM raw_study r JOIN trial t ON t.nct_id = r.nct_id "
                     "AND t.current_hash = r.content_hash WHERE t.nct_id = :n"),
                {"n": nct_id},
            ).scalar_one()  # fmt: skip
            drafts = {
                key: [
                    (row.kind, row.text)
                    for row in session.execute(
                        text("SELECT kind, text FROM draft_claim WHERE draft_id = :d "
                             "AND verdict IS DISTINCT FROM 'unsupported' ORDER BY position"),
                        {"d": row_metrics["draft_id"]},
                    )
                ]
                for key, row_metrics in setups.items()
                if row_metrics.get("draft_id")
            }  # fmt: skip
        phase = synopsis_from_record(payload).phase
        family = trials[nct_id].family_id
        filters = RetrievalFilters(
            phases=(phase,),
            exclude_nct_ids=frozenset({nct_id}),
            exclude_family_ids=frozenset({family}),
        )
        wanted = everything.get(nct_id, [])
        others = {n: b for n, b in everything.items() if trials[n].family_id != family}
        same_phase = [
            b for n, bounds in others.items() if phase in trials[n].phases for b in bounds
        ]

        shown = _shown(retriever, filters, config, config.evidence_k)
        if table is not None:
            shown += [
                (row.passage.kind, row.passage.text)
                for facet in FACET_VARIABLES
                for row in table.rows(facet, filters)
            ]
        evidence = tagged_bounds(shown)

        # 1. The funnel, for the thresholds of the real trial.
        row: dict[str, Any] = {"reference": len(wanted)}
        in_corpus = [w for w in wanted if any(_same(w, b) for b in same_phase)]
        in_evidence = [w for w in wanted if any(_same(w, b) for b in evidence)]
        funnel["reference"] += len(wanted)
        funnel["in_allowed_corpus"] += len(in_corpus)
        funnel["in_evidence"] += len(in_evidence)
        row["in_allowed_corpus"], row["in_evidence"] = len(in_corpus), len(in_evidence)
        for key, criteria in drafts.items():
            written = tagged_bounds(criteria)
            if not key.endswith("/bare"):
                hit = [w for w in in_evidence if any(_same(w, d) for d in written)]
                funnel[f"{key}:drafted_from_evidence"] += len(hit)
                funnel[f"{key}:drafted_not_in_evidence"] += sum(
                    any(_same(w, d) for d in written) for w in wanted if w not in in_evidence
                )
            # 2. Where each of the draft's thresholds comes from.
            for bound in written:
                users = sum(any(_loose(bound, b) for b in bounds) for bounds in others.values())
                if any(_same(bound, w) for w in wanted):
                    group = "real_trial"
                elif any(_same(bound, b) for b in evidence) and not key.endswith("/bare"):
                    group = "evidence"
                elif users >= 2:
                    group = "other_trials"
                elif users == 1:
                    group = "one_other_trial"
                else:
                    group = "no_trial"
                origin[key][group] += 1
        per_trial[nct_id] = row
        log(f"[{index}/{len(items)}] {nct_id}: {len(wanted)} thresholds, "
            f"{len(in_corpus)} in allowed corpus, {len(in_evidence)} in evidence")  # fmt: skip

    return {
        "run_id": run_id,
        "funnel": dict(funnel),
        "origin": {key: dict(counts) for key, counts in sorted(origin.items())},
        "per_trial": per_trial,
    }
