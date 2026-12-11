"""The thresholds precedent trials actually set, as a table for the drafter.

Search returns the eight passages most relevant to a topic. For a topic that carries
a number that is the wrong shape of evidence: trials have used a dozen different
ejection-fraction limits, and eight passages show two or three of them, mostly the
commonest one several times over. Measured on 30 test trials, 93% of the real trial's
thresholds were in the corpus and 48% reached the drafter.

The corpus already holds every threshold as a structured fact, so this asks the
database instead: for each measurement of the topic, which thresholds are in use,
how many unrelated groups of trials use each, and one short passage to cite for it.

Groups of trials (families) are counted, not trials: sister trials from one sponsor
share their text, mistakes included, so five of them agreeing is one piece of
evidence. The same filters as the search apply, so the trial being drafted and its
family can never appear here either.
"""

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.generation.schemas import Evidence
from clinscribe.retrieval.filters import sql_condition
from clinscribe.retrieval.types import RetrievalFilters

# Which measurements belong to which checklist topic. A topic not listed carries no
# number the extractor knows, and gets no table.
FACET_VARIABLES: dict[str, tuple[str, ...]] = {
    "age": ("age",),
    "lvef": ("lvef",),
    "nyha": ("nyha",),
    "natriuretic_peptide": ("nt_probnp", "bnp"),
    "renal": ("egfr", "creatinine"),
    "potassium": ("potassium",),
    "blood_pressure": ("sbp", "dbp"),
    "heart_rhythm_device": ("heart_rate",),
    "hematology": ("hemoglobin",),
    "diabetes_metabolic": ("hba1c", "bmi"),
}


@dataclass(frozen=True)
class ThresholdRow:
    kind: str  # inclusion | exclusion
    variable: str
    shown: str  # "lvef <= 40 %"
    families: int  # unrelated groups of trials that set this threshold
    passage: Evidence  # a passage that states it, to cite


@dataclass(frozen=True)
class ThresholdTable:
    session_factory: sessionmaker[Session]
    per_group: int = 5  # rows kept for each measurement, separately for inclusion and exclusion
    min_families: int = 2  # a threshold only one family uses is not precedent

    def describe(self) -> dict[str, int]:
        return {"per_group": self.per_group, "min_families": self.min_families}

    def rows(self, facet: str, filters: RetrievalFilters) -> list[ThresholdRow]:
        variables = FACET_VARIABLES.get(facet)
        if not variables:
            return []
        condition, params = sql_condition(filters)
        query = text(
            f"""
            WITH facts AS (
                SELECT p.kind, f.variable, f.operator, f.value, f.value_high, f.unit,
                       p.id, p.nct_id, p.text, t.family_id
                FROM passage_fact f
                JOIN passage p ON p.id = f.passage_id AND p.raw_hash = f.raw_hash
                JOIN trial t ON t.nct_id = p.nct_id
                WHERE {condition} AND f.variable = ANY(CAST(:variables AS text[]))
            ), grouped AS (
                SELECT kind, variable, operator, value, value_high, unit,
                       count(DISTINCT family_id) AS families,
                       -- the shortest passage states the threshold with the least else
                       (array_agg(id ORDER BY length(text), id))[1] AS passage_id
                FROM facts
                GROUP BY kind, variable, operator, value, value_high, unit
            ), ranked AS (
                SELECT *, row_number() OVER (
                    PARTITION BY kind, variable ORDER BY families DESC, value, operator
                ) AS position
                FROM grouped WHERE families >= :min_families
            )
            SELECT r.kind, r.variable, r.operator, r.value, r.value_high, r.unit, r.families,
                   p.id, p.nct_id, p.text
            FROM ranked r JOIN passage p ON p.id = r.passage_id AND p.is_current
            WHERE r.position <= :per_group
            ORDER BY r.variable, r.kind DESC, r.families DESC, r.value, r.operator
            """
        )
        with self.session_factory() as session:
            found = session.execute(
                query,
                {**params, "variables": list(variables), "min_families": self.min_families,
                 "per_group": self.per_group},
            ).all()  # fmt: skip
        return [
            ThresholdRow(
                kind=row.kind, variable=row.variable,
                shown=_shown(row.variable, row.operator, row.value, row.value_high, row.unit),
                families=row.families,
                passage=Evidence(
                    passage_id=row.id, nct_id=row.nct_id, kind=row.kind, text=row.text,
                    support_count=row.families,
                ),
            )
            for row in found
        ]  # fmt: skip


def _shown(variable: str, operator: str, value: float, high: float | None, unit: str) -> str:
    unit = f" {unit}" if unit else ""
    if operator == "range" and high is not None:
        return f"{variable} {value:g} to {high:g}{unit}"
    return f"{variable} {operator} {value:g}{unit}"
