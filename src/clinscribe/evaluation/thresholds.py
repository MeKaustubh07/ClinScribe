"""Scoring a draft's numbers against the real trial's numbers.

A measure that works the same for all three setups (model alone, with retrieval,
with retrieval and the gate), because it needs no citations: only the draft's text
and the real trial's own eligibility criteria.

Every threshold on a known variable is reduced to bounds (the same form the gate
uses), tagged with inclusion or exclusion. Then:

    threshold recall     of the real trial's bounds, the share the draft also states
    threshold precision  of the draft's bounds, the share the real trial states
    variable recall      of the variables the real trial constrains, the share the draft
                         constrains at all (right topic, whatever the number)

"The real trial states it" is a strict test and a proxy. A draft that says LVEF <= 35%
where the trial chose 40% is marked wrong here although it may be a reasonable
protocol; and it says nothing about criteria that have no number.
"""

from dataclasses import dataclass

from clinscribe.ingestion.facts import extract_facts
from clinscribe.verification.checks import _bounds, _close

Tagged = tuple[str, str, str, float, bool]  # kind, variable, side, value, inclusive


def tagged_bounds(criteria: list[tuple[str, str]]) -> list[Tagged]:
    """criteria: (kind, text). Duplicates are removed: a section that says it twice
    is not twice as right."""
    found: list[Tagged] = []
    for kind, text in criteria:
        for fact in extract_facts(text):
            for variable, side, value, inclusive in _bounds(fact):
                item = (kind, variable, side, value, inclusive)
                if not any(_same(item, other) for other in found):
                    found.append(item)
    return found


def _same(a: Tagged, b: Tagged) -> bool:
    return a[:3] == b[:3] and a[4] == b[4] and _close(a[3], b[3])


@dataclass(frozen=True)
class ThresholdScore:
    reference_bounds: int
    draft_bounds: int
    matched: int
    reference_variables: int
    variables_covered: int

    @property
    def recall(self) -> float | None:
        return self.matched / self.reference_bounds if self.reference_bounds else None

    @property
    def precision(self) -> float | None:
        return self.matched / self.draft_bounds if self.draft_bounds else None

    @property
    def variable_recall(self) -> float | None:
        if not self.reference_variables:
            return None
        return self.variables_covered / self.reference_variables


def score_thresholds(
    draft: list[tuple[str, str]], reference: list[tuple[str, str]]
) -> ThresholdScore:
    """Both arguments are lists of (kind, text): the draft's criteria and the real trial's."""
    wanted, written = tagged_bounds(reference), tagged_bounds(draft)
    matched = sum(any(_same(w, d) for d in written) for w in wanted)
    reference_variables = {(kind, variable) for kind, variable, *_ in wanted}
    draft_variables = {(kind, variable) for kind, variable, *_ in written}
    return ThresholdScore(
        reference_bounds=len(wanted),
        draft_bounds=len(written),
        matched=matched,
        reference_variables=len(reference_variables),
        variables_covered=len(reference_variables & draft_variables),
    )
