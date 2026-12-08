"""Shared types for retrieval (implementation plan, section 2.1)."""

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class RetrievalFilters:
    """Exact conditions applied inside every search, before ranking.

    The three `exclude_*` / `posted_before` fields are the leakage guards used in
    evaluation: remove the target trial, remove its sister trials, and optionally
    remove anything published after the target started (guide, chapter 4).
    """

    phases: tuple[str, ...] = ()  # keep trials sharing at least one phase; empty = any
    intervention_type: str | None = None  # e.g. "DRUG"
    target_indication_only: bool = True  # heart failure must be a named condition
    exclude_nct_ids: frozenset[str] = frozenset()
    exclude_family_ids: frozenset[str] = frozenset()
    posted_before: date | None = None


@dataclass(frozen=True)
class ScoredPassage:
    passage_id: str
    raw_hash: str
    nct_id: str
    kind: str  # inclusion | exclusion
    text: str
    score: float  # fused score (or the single leg's rank score)
    support_count: int  # how many allowed trials use this same criterion
    ranks: dict[str, int] = field(default_factory=dict)  # rank in each leg, 1 = best
    rerank_score: float | None = None  # set only when a reranker re-ordered the list
