"""The checks that need no model: ordinary code comparing a claim with what it cites.

Each check returns a `CheckResult` with one of five statuses:

    pass            checked, and fine
    fail            checked, and definitely wrong
    flag            something a person should look at; not proof of an error
    not_checked     the claim has numbers this code could not understand
    not_applicable  nothing for this check to look at

"Fail" is reserved for what code can be sure of. A language model is good at
meaning and weak at exact symbols ("<= 40" and "< 40" look alike to it); code is
the reverse. So numbers, operators and units are compared here, and meaning is
left to the entailment check.
"""

import re
from dataclasses import dataclass
from typing import Literal

from clinscribe.ingestion.facts import Fact, extract_facts

Status = Literal["pass", "fail", "flag", "not_checked", "not_applicable"]


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: Status
    detail: str = ""


@dataclass(frozen=True)
class Cited:
    """A passage a claim cites, as the checks need it."""

    passage_id: str
    kind: str
    text: str


# ---- citation -----------------------------------------------------------------


def check_citation(cited_ids: list[str], available: dict[str, Cited]) -> CheckResult:
    """Every cited ID must be a passage that was retrieved for this claim's topic."""
    if not cited_ids:
        return CheckResult("citation", "fail", "no citation")
    missing = [pid for pid in cited_ids if pid not in available]
    if missing:
        return CheckResult("citation", "fail", f"not among the retrieved passages: {missing}")
    return CheckResult("citation", "pass")


# ---- polarity -------------------------------------------------------------------


def check_polarity(claim_kind: str, cited: list[Cited]) -> CheckResult:
    """An inclusion criterion should rest on an inclusion passage, and likewise exclusion.

    A mismatch is a flag, not a failure: "pregnant women are excluded" and "a negative
    pregnancy test is required" can both be right. But it is exactly how "eGFR < 30"
    (who is kept out) turns into "eGFR < 30" (who is let in), so a person must look.
    """
    if any(passage.kind == claim_kind for passage in cited):
        return CheckResult("polarity", "pass")
    kinds = sorted({passage.kind for passage in cited})
    return CheckResult(
        "polarity", "flag", f"written as {claim_kind}, but every cited passage is {'/'.join(kinds)}"
    )


# ---- numbers, operators, units ------------------------------------------------------

Bound = tuple[str, str, float, bool]  # variable, "low" or "high", value, inclusive


def _bounds(fact: Fact) -> list[Bound]:
    """A fact as one or two bounds, so "30-45%" equals ">= 30% and <= 45%".

    Values are already in the variable's standard unit (the extractor converts), so
    "2.5 mg/dL" and "221 umol/L" compare as equal here.
    """
    v = fact.variable
    if fact.operator == "range" and fact.value_high is not None:
        return [(v, "low", fact.value, True), (v, "high", fact.value_high, True)]
    if fact.operator == "=":
        return [(v, "low", fact.value, True), (v, "high", fact.value, True)]
    side = "low" if fact.operator in (">", ">=") else "high"
    return [(v, side, fact.value, fact.operator in (">=", "<="))]


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= 0.01 * max(abs(a), abs(b), 1e-9)


def _show(bound: Bound) -> str:
    variable, side, value, inclusive = bound
    symbol = (">=" if inclusive else ">") if side == "low" else ("<=" if inclusive else "<")
    return f"{variable} {symbol} {value:g}"


def check_facts(claim_text: str, cited: list[Cited]) -> CheckResult:
    """Compare every threshold the claim states with the thresholds in what it cites."""
    claim_bounds = [b for fact in extract_facts(claim_text) for b in _bounds(fact)]
    cited_bounds = [b for p in cited for fact in extract_facts(p.text) for b in _bounds(fact)]

    # A threshold the citation states, whose number the claim repeats, but which the
    # claim does not carry as a readable threshold: usually the claim changed the unit
    # into one that makes no sense for that measurement ("creatinine > 2.0 umol/L"), so
    # the extractor stayed silent. Not proof of an error, so not a failure; but it must
    # not pass as "nothing to check".
    claim_numbers = _numbers(claim_text)
    unread = sorted(
        {
            f"{fact.variable} {fact.raw_span.strip()}"
            for passage in cited
            for fact in extract_facts(passage.text)
            if any(_close(n, m) for n in _numbers(fact.raw_span) for m in claim_numbers)
            and not any(
                b[0] == fact.variable and any(_close(b[2], c[2]) for c in _bounds(fact))
                for b in claim_bounds
            )
        }
    )
    unread_note = (
        f"the citation states {unread}; the claim repeats the number but that threshold "
        "could not be read from it (check the unit)"
    )
    if not claim_bounds:
        if unread:
            return CheckResult("facts", "not_checked", unread_note)
        return CheckResult("facts", "not_applicable", "no threshold on a known variable")

    problems: list[str] = []
    unknown: list[str] = []
    for bound in claim_bounds:
        variable, side, value, inclusive = bound
        same_variable = [c for c in cited_bounds if c[0] == variable]
        if not same_variable:
            # The extractor prefers silence to a guess, so the passage may well state
            # this and simply not have been understood. That is "could not check".
            unknown.append(_show(bound))
        elif not any(c[1] == side and c[3] == inclusive and _close(c[2], value)
                     for c in same_variable):  # fmt: skip
            found = ", ".join(sorted({_show(c) for c in same_variable}))
            problems.append(f"claim says {_show(bound)}; cited passages say {found}")
    if problems:
        return CheckResult("facts", "fail", "; ".join(problems))
    if unknown:
        return CheckResult(
            "facts", "not_checked", f"no comparable threshold found in the citations for: {unknown}"
        )
    if unread:
        return CheckResult("facts", "not_checked", unread_note)
    return CheckResult("facts", "pass", ", ".join(_show(b) for b in claim_bounds))


_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?")


def _numbers(text: str) -> set[float]:
    return {float(token.replace(",", ".")) for token in _NUMBER.findall(text)}


def check_numbers_present(
    claim_text: str, cited: list[Cited], facts_passed: bool = False
) -> CheckResult:
    """Every number written in the claim should be written somewhere in what it cites.

    This catches numbers on things the fact extractor does not know ("within 60 days",
    "3 times the upper limit"). It only reads digits, so a passage saying "three
    months" where the claim says "3 months" raises a flag for a person, not a failure.
    """
    wanted = _numbers(claim_text)
    if facts_passed:
        # A threshold that matched after unit conversion ("221 umol/L" against
        # "2.5 mg/dL") is accounted for, though its digits differ.
        wanted -= {n for fact in extract_facts(claim_text) for n in _numbers(fact.raw_span)}
    if not wanted:
        return CheckResult("numbers_present", "not_applicable", "no numbers")
    available = set().union(*(_numbers(p.text) for p in cited)) if cited else set()
    missing = sorted(n for n in wanted if not any(_close(n, a) for a in available))
    if missing:
        shown = ", ".join(f"{n:g}" for n in missing)
        return CheckResult("numbers_present", "flag", f"not written in any cited passage: {shown}")
    return CheckResult("numbers_present", "pass")
