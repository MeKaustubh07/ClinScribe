"""The metadata filters and leakage guards, in one place.

They exist in two forms that must agree: a SQL condition (used by the Postgres
keyword search and the dense search) and a Python check (used by the in-memory
BM25 search). A test runs both over the same data and compares.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any

from clinscribe.retrieval.types import RetrievalFilters


def sql_condition(filters: RetrievalFilters) -> tuple[str, dict[str, Any]]:
    """A WHERE fragment over `passage p` joined to `trial t`, with its parameters."""
    clauses = ["p.is_current"]
    params: dict[str, Any] = {}
    if filters.target_indication_only:
        clauses.append("t.is_target_indication")
    if filters.phases:
        clauses.append("t.phases && CAST(:f_phases AS text[])")  # && means "arrays overlap"
        params["f_phases"] = list(filters.phases)
    if filters.intervention_type:
        clauses.append(":f_itype = ANY(t.intervention_types)")
        params["f_itype"] = filters.intervention_type
    if filters.exclude_nct_ids:
        clauses.append("NOT (t.nct_id = ANY(CAST(:f_ex_nct AS text[])))")
        params["f_ex_nct"] = sorted(filters.exclude_nct_ids)
    if filters.exclude_family_ids:
        clauses.append("NOT (t.family_id = ANY(CAST(:f_ex_fam AS text[])))")
        params["f_ex_fam"] = sorted(filters.exclude_family_ids)
    if filters.posted_before:
        clauses.append("t.first_posted < :f_before")
        params["f_before"] = filters.posted_before
    return " AND ".join(clauses), params


@dataclass(frozen=True)
class TrialMeta:
    """The trial fields the filters look at, held in memory by the BM25 index."""

    nct_id: str
    family_id: str
    phases: frozenset[str]
    intervention_types: frozenset[str]
    first_posted: date | None
    is_target_indication: bool


def matches(meta: TrialMeta, filters: RetrievalFilters) -> bool:
    """The same conditions as `sql_condition`, for one trial, in Python."""
    if filters.target_indication_only and not meta.is_target_indication:
        return False
    if filters.phases and not meta.phases & set(filters.phases):
        return False
    if filters.intervention_type and filters.intervention_type not in meta.intervention_types:
        return False
    if meta.nct_id in filters.exclude_nct_ids or meta.family_id in filters.exclude_family_ids:
        return False
    if filters.posted_before:  # noqa: SIM102 - kept separate to mirror the SQL clause
        # SQL: `first_posted < date` is not true when first_posted is NULL
        if meta.first_posted is None or meta.first_posted >= filters.posted_before:
            return False
    return True
