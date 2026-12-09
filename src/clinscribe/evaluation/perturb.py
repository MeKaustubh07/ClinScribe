"""Testing the gate with errors made on purpose.

Take a real criterion and cite it as its own source: a pair that is supported by
construction. Then damage the claim in one known way and see whether the code checks
notice. Because we made the error, we know the right answer without a human label.

    number     the threshold is changed          "LVEF <= 40%"  ->  "LVEF <= 50%"
    operator   the comparison is reversed        "LVEF <= 40%"  ->  "LVEF >= 40%"
    unit       the unit is swapped, number kept  "2.5 mg/dL"    ->  "2.5 umol/L"
    polarity   inclusion becomes exclusion (the text is untouched)
    citation   the claim is left alone and made to cite a different criterion

This measures the code checks only (no model call), so it is free and repeatable.
"Caught" means a check returned fail or flag, i.e. the claim could not be shown as
supported. The untouched pairs measure the opposite error: a false alarm.
"""

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.ingestion.facts import extract_facts
from clinscribe.verification.checks import (
    CheckResult,
    Cited,
    check_facts,
    check_numbers_present,
    check_polarity,
)

_FLIP = {"<=": ">=", ">=": "<=", "<": ">", ">": "<", "≤": "≥", "≥": "≤"}
_SYMBOL = re.compile(r"<=|>=|≤|≥|<|>")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
# Each pair is two units for the same quantity that are not numerically equal.
_UNIT_SWAPS = [
    ("mg/dL", "µmol/L"), ("µmol/L", "mg/dL"), ("umol/L", "mg/dL"), ("g/dL", "g/L"),
    ("g/L", "g/dL"), ("pg/mL", "pmol/L"), ("pg/ml", "pmol/L"),
]  # fmt: skip


@dataclass(frozen=True)
class Case:
    kind: str  # which perturbation, or "untouched"
    claim_kind: str
    claim_text: str
    cited: Cited


def _replace_in_span(passage: str, span: str, new_span: str) -> str | None:
    return passage.replace(span, new_span, 1) if span and passage.count(span) == 1 else None


def perturb_number(passage: str) -> str | None:
    """Raise the first threshold by a quarter (and by at least 1)."""
    for fact in extract_facts(passage):
        match = _NUMBER.search(fact.raw_span)
        if match is None:
            continue
        old = float(match.group())
        new = old + max(1.0, round(old * 0.25))
        shown = f"{new:g}" if "." in match.group() or new != int(new) else str(int(new))
        span = fact.raw_span[: match.start()] + shown + fact.raw_span[match.end() :]
        if (changed := _replace_in_span(passage, fact.raw_span, span)) is not None:
            return changed
    return None


def perturb_operator(passage: str) -> str | None:
    """Reverse the first comparison that is written as a symbol."""
    for fact in extract_facts(passage):
        match = _SYMBOL.search(fact.raw_span)
        if match is None:
            continue
        span = fact.raw_span[: match.start()] + _FLIP[match.group()] + fact.raw_span[match.end() :]
        if (changed := _replace_in_span(passage, fact.raw_span, span)) is not None:
            return changed
    return None


def perturb_unit(passage: str) -> str | None:
    """Swap the unit of the first threshold for another unit of the same quantity."""
    for fact in extract_facts(passage):
        for old, new in _UNIT_SWAPS:
            if old in fact.raw_span:
                span = fact.raw_span.replace(old, new, 1)
                if (changed := _replace_in_span(passage, fact.raw_span, span)) is not None:
                    return changed
    return None


def build_cases(rows: list[Any]) -> list[Case]:
    """rows: (id, kind, text) of criteria that carry at least one extracted fact."""
    cases: list[Case] = []
    for index, row in enumerate(rows):
        cited = Cited(row.id, row.kind, row.text)
        cases.append(Case("untouched", row.kind, row.text, cited))
        for name, function in (("number", perturb_number), ("operator", perturb_operator),
                               ("unit", perturb_unit)):  # fmt: skip
            changed = function(row.text)
            if changed is not None and changed != row.text:
                cases.append(Case(name, row.kind, changed, cited))
        other_kind = "exclusion" if row.kind == "inclusion" else "inclusion"
        cases.append(Case("polarity", other_kind, row.text, cited))
        # cite the next criterion in the sample, which is about something else
        other = rows[(index + 1) % len(rows)]
        if other.text != row.text:
            cases.append(
                Case("citation", row.kind, row.text, Cited(other.id, row.kind, other.text))
            )
    return cases


def code_checks(case: Case) -> list[CheckResult]:
    facts = check_facts(case.claim_text, [case.cited])
    return [
        check_polarity(case.claim_kind, [case.cited]),
        facts,
        check_numbers_present(case.claim_text, [case.cited], facts_passed=facts.status == "pass"),
    ]


def outcome(checks: list[CheckResult]) -> str:
    """rejected: a definite error. flagged: sent to a person. passed: nothing noticed."""
    statuses = {check.status for check in checks}
    if "fail" in statuses:
        return "rejected"
    return "flagged" if statuses & {"flag", "not_checked"} else "passed"


def sample_rows(session_factory: sessionmaker[Session], n: int, seed: str) -> list[Any]:
    with session_factory() as session:
        return list(
            session.execute(
                text(
                    """
                    SELECT p.id, p.kind, p.text
                    FROM passage p
                    WHERE p.is_current AND length(p.text) BETWEEN 12 AND 400
                      AND EXISTS (SELECT 1 FROM passage_fact f
                                  WHERE f.passage_id = p.id AND f.raw_hash = p.raw_hash)
                    ORDER BY md5(p.id || :seed)
                    LIMIT :n
                    """
                ),
                {"n": n, "seed": seed},
            ).all()
        )


def run(session_factory: sessionmaker[Session], n: int = 200, seed: str = "gate-v1") -> dict:
    cases = build_cases(sample_rows(session_factory, n, seed))
    table: dict[str, dict[str, int]] = {}
    examples: dict[str, list[dict[str, str]]] = {}
    for case in cases:
        checks = code_checks(case)
        result = outcome(checks)
        table.setdefault(case.kind, {"rejected": 0, "flagged": 0, "passed": 0})[result] += 1
        wrong = result != "passed" if case.kind == "untouched" else result == "passed"
        if wrong and len(examples.setdefault(case.kind, [])) < 5:
            examples[case.kind].append(
                {
                    "claim": case.claim_text[:200],
                    "cited": case.cited.text[:200],
                    "checks": "; ".join(f"{c.name}={c.status} {c.detail}"[:120] for c in checks),
                }
            )
    return {"criteria_sampled": n, "cases": len(cases), "table": table, "examples": examples}
