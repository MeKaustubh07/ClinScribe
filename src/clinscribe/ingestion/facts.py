"""Extract structured facts from a criterion: (variable, operator, value, unit).

    "LVEF <= 40% within 6 months"        -> (lvef, <=, 40, %)
    "eGFR below 30 mL/min/1.73 m2"       -> (egfr, <, 30, mL/min/1.73m2)
    "Aged 18 to 80 years"                -> (age, range, 18..80, years)
    "NYHA class II-IV"                   -> (nyha, range, 2..4, class)
    "Creatinine > 2.5 mg/dL"             -> (creatinine, >, 221, umol/L)   (converted)

These facts drive the deterministic checks of the verification gate (guide,
chapter 6), so the extractor is built to prefer silence over a guess: when it is
not sure, it returns nothing. A missed fact means a claim is "not checked". A wrong
fact would mean a wrong verdict.
"""

import re
from dataclasses import dataclass

from clinscribe.ingestion.units import UNIT_PATTERN, VARIABLES, to_canonical

NUMBER = r"\d+(?:[.,]\d+)?"

# Operator phrases, longest first so "greater than or equal to" wins over "greater than".
_OPERATOR_WORDS: list[tuple[str, str]] = [
    (r"greater\s+than\s+or\s+equal\s+to|more\s+than\s+or\s+equal\s+to|equal\s+to\s+or\s+greater\s+than"
     r"|equal\s+to\s+or\s+more\s+than|equal\s+or\s+(?:greater|more|higher)\s+than"
     r"|at\s+or\s+(?:above|over|greater\s+than|more\s+than|higher\s+than)"
     r"|at\s+least|no\s+less\s+than|not\s+less\s+than|≥|>=|=>|≧|>\s*or\s*=|>\s*/\s*=", ">="),
    (r"less\s+than\s+or\s+equal\s+to|lower\s+than\s+or\s+equal\s+to|equal\s+to\s+or\s+less\s+than"
     r"|equal\s+or\s+(?:less|lower)\s+than|at\s+or\s+(?:below|under|less\s+than|lower\s+than)"
     r"|at\s+most|no\s+more\s+than|not\s+more\s+than|no\s+greater\s+than|not\s+exceeding"
     r"|up\s+to|≤|<=|=<|≦|<\s*or\s*=|<\s*/\s*=", "<="),
    (r"greater\s+than|more\s+than|higher\s+than|above|over|exceeding|exceeds|>", ">"),
    (r"less\s+than|lower\s+than|below|under|<", "<"),
]  # fmt: skip
_OPERATOR_PATTERN = "|".join(pattern for pattern, _ in _OPERATOR_WORDS)

# "40% or less", "18 years or older"
_TRAILING: list[tuple[str, str]] = [
    (r"or\s+(?:less|lower|below|under|younger|fewer)|and\s+(?:below|under|younger)", "<="),
    (r"or\s+(?:more|greater|higher|above|over|older)|and\s+(?:above|over|older)", ">="),
]
_TRAILING_PATTERN = "|".join(pattern for pattern, _ in _TRAILING)

_OP_NUM = re.compile(
    rf"(?P<op>{_OPERATOR_PATTERN})\s*(?:or\s+equal\s+to\s+)?(?P<num>{NUMBER})\s*(?P<unit>{UNIT_PATTERN})?",
    re.IGNORECASE,
)
_RANGE = re.compile(
    rf"(?:between\s+|from\s+)?(?P<lo>{NUMBER})\s*(?:{UNIT_PATTERN})?\s*(?:-|–|—|to|and)\s*"
    rf"(?P<hi>{NUMBER})\s*(?P<unit>{UNIT_PATTERN})?",
    re.IGNORECASE,
)
_NUM_TRAIL = re.compile(
    rf"(?P<num>{NUMBER})\s*(?P<unit>{UNIT_PATTERN})?\s*(?:of\s+age\s+|old\s+)?(?P<trail>{_TRAILING_PATTERN})\b",
    re.IGNORECASE,
)

_VARIABLE_REGEX = [(spec, re.compile(spec.pattern, re.IGNORECASE)) for spec in VARIABLES]
_ANY_VARIABLE = re.compile(
    "|".join(f"(?:{spec.pattern})" for spec in VARIABLES) + r"|NYHA|New\s+York\s+Heart",
    re.IGNORECASE,
)

# NYHA functional class is written in Roman numerals.
_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4}
_CLASS = r"(?:IV|III|II|I)"
_NYHA_MENTION = re.compile(r"NYHA|New\s+York\s+Heart\s+Association", re.IGNORECASE)
_NYHA_OP = re.compile(rf"(?P<op>≥|>=|≤|<=|>|<)\s*(?P<cls>{_CLASS})\b")
_NYHA_CHAIN = re.compile(
    rf"\b(?P<first>{_CLASS})(?P<more>(?:\s*(?:-|–|—|to|or|and|,|/|&)\s*(?:or\s+|and\s+)?{_CLASS})*)\b"
)

WINDOW = 90  # characters after a variable mention in which its value is looked for


@dataclass(frozen=True)
class Fact:
    variable: str
    operator: str  # < <= = >= > range
    value: float
    value_high: float | None
    unit: str
    raw_span: str


def _number(text: str) -> float:
    return float(text.replace(",", "."))


def _operator_symbol(text: str) -> str:
    for pattern, symbol in _OPERATOR_WORDS:
        if re.fullmatch(pattern, text.strip(), re.IGNORECASE):
            return symbol
    raise ValueError(f"not an operator: {text!r}")


def _trailing_symbol(text: str) -> str:
    for pattern, symbol in _TRAILING:
        if re.fullmatch(pattern, text.strip(), re.IGNORECASE):
            return symbol
    raise ValueError(f"not a trailing operator: {text!r}")


# Measurements this extractor does not handle. A number after one of these belongs
# to it, not to the variable named earlier: "eGFR<30, or ALT/AST>120" is not eGFR > 120.
_OTHER_MEASUREMENT = re.compile(
    r"\b(?:ALT|AST|ALP|GGT|ULN|INR|WBC|LDL|HDL|TSH|BUN|PCWP|MAP|QTc?|QRS|CK|CRP)\b"
    r"|bilirubin|platelets?|ha?ematocrit|albumin|troponin|glucose|magnesium|calcium|urea"
    r"|transaminase|pulse\s+pressure|wedge\s+pressure|cardiac\s+index",
    re.IGNORECASE,
)
# "systolic minus diastolic blood pressure > 60" is about the difference, not either one.
_ARITHMETIC_BEFORE = re.compile(r"\b(?:minus|difference\s+between|ratio\s+of)\b", re.IGNORECASE)


def _window_after(text: str, end: int) -> str:
    """Text after a variable mention, cut at the next variable, sentence or clause end."""
    window = text[end : end + WINDOW]
    cuts = [len(window)]
    next_variable = _ANY_VARIABLE.search(window, 1)
    if next_variable:
        cuts.append(next_variable.start())
    other = _OTHER_MEASUREMENT.search(window)
    if other:
        cuts.append(other.start())
    clause_end = re.search(r";|\.\s+[A-Z]|\)\s*(?:or|and)\s", window)
    if clause_end:
        cuts.append(clause_end.start())
    return window[: min(cuts)]


def _gap(text: str, position: int) -> int:
    """Length of the spaces and opening bracket between a name and its abbreviation."""
    match = re.compile(r"\s*[(\[]?\s*").match(text, position)
    return match.end() - position if match else 0


def extract_facts(text: str) -> list[Fact]:
    facts: list[Fact] = []
    for spec, regex in _VARIABLE_REGEX:
        for mention in regex.finditer(text):
            if _ARITHMETIC_BEFORE.search(text[max(0, mention.start() - 45) : mention.start()]):
                continue
            window = _window_after(text, mention.end())
            found = _facts_in_window(spec.name, window)
            if not found and regex.match(text, mention.end() + _gap(text, mention.end())):
                # "N-terminal pro-BNP (NT-proBNP) > 300": the same measurement is named
                # again straight away, and that second mention carries the value. Looking
                # backwards from the first would take the number of whatever came before
                # ("BNP >= 300 pg/mL or N-terminal pro-BNP (NT-proBNP) > 300").
                continue
            if not found:
                # the value may come first: ">= 18 years of age", "<= 40% LVEF"
                before = text[max(0, mention.start() - 40) : mention.start()]
                found = _facts_before(spec.name, before)
            for fact in found:
                if fact not in facts:
                    facts.append(fact)
    facts.extend(fact for fact in _nyha_facts(text) if fact not in facts)
    for fact in _age_phrase_facts(text):
        # only where the general rules found no age at all: these are fallbacks
        if not any(existing.variable == "age" for existing in facts):
            facts.append(fact)
    return facts


# Ages written with the number first and the comparison in words, which the general
# rules miss because they look for the comparison next to the number:
#   "18 years of age or older"   "21 years old and above"   "18 years or older"
#   "older than 18 years"        "younger than 80 years"
# With a bare "years", only older/younger/over/under count: "10 years or more" is
# usually a duration (of diabetes, of smoking), not an age.
_AGE_NUMBER_FIRST = re.compile(
    r"(?<![\d.,<>≤≥=/-])(?<![<>≤≥=] )(?P<num>\d{1,3})\s*(?:years?|yrs?)"
    r"(?:(?P<marked>\s+of\s+age|\s+old)\s*,?\s*(?:or|and)\s+"
    r"(?P<word1>older|above|over|more|greater|younger|below|under|less)"
    r"|\s*,?\s*(?:or|and)\s+(?P<word2>older|over|younger|under))\b",
    re.IGNORECASE,
)
_AGE_COMPARATIVE = re.compile(
    r"\b(?P<word>older|younger)\s+than\s+(?P<num>\d{1,3})\s*(?:years?|yrs?)?\b(?!\s*(?:weeks?|months?|days?))",
    re.IGNORECASE,
)
_YOUNGER = {"younger", "below", "under", "less"}


def _age_phrase_facts(text: str) -> list[Fact]:
    facts: list[Fact] = []
    for match in _AGE_NUMBER_FIRST.finditer(text):
        word = (match["word1"] or match["word2"]).lower()
        fact = _make("age", "<=" if word in _YOUNGER else ">=", float(match["num"]), None,
                     "years", match.group(0))  # fmt: skip
        if fact and fact not in facts:
            facts.append(fact)
    for match in _AGE_COMPARATIVE.finditer(text):
        symbol = ">" if match["word"].lower() == "older" else "<"
        fact = _make("age", symbol, float(match["num"]), None, "years", match.group(0))
        if fact and fact not in facts:
            facts.append(fact)
    return facts


# A number with no recognised unit must not be followed by some other unit:
# "age greater than 1 week" is not an age of 1 year.
_FOREIGN_UNIT = re.compile(
    r"\s*(?:weeks?|wks?|months?|mos?|days?|hours?|hrs?|minutes?|mins?|seconds?|secs?|ms|msec"
    r"|times|fold|x\b|mg|mcg|ug|µg|ng|pg|g\b|kg|ml|l\b|dl|mm|cm|m\b|meters?|metres?|iu|units?"
    r"|mmol|meq|beats|episodes?|doses?|hospitali[sz]ations?)",
    re.IGNORECASE,
)


def _make(
    variable: str,
    op: str,
    lo: float,
    hi: float | None,
    unit: str | None,
    span: str,
    after: str = "",
) -> "Fact | None":
    if unit is None and _FOREIGN_UNIT.match(after):
        return None
    low = to_canonical(variable, lo, unit)
    if low is None:
        return None
    high_value = None
    if hi is not None:
        high = to_canonical(variable, hi, unit)
        if high is None or high[0] <= low[0]:
            return None
        high_value = high[0]
    return Fact(variable, op, low[0], high_value, low[1], " ".join(span.split()))


def _facts_in_window(variable: str, window: str) -> list[Fact]:
    # 1. explicit operators: "<= 40%", and double bounds ">= 30% and <= 45%"
    found: list[Fact] = []
    for match in _OP_NUM.finditer(window):
        fact = _make(
            variable, _operator_symbol(match["op"]), _number(match["num"]), None,
            match["unit"], match.group(0), window[match.end() :],
        )  # fmt: skip
        if fact:
            found.append(fact)
        if len(found) == 2:
            break
    if found:
        return found
    # 2. ranges: "18 to 80 years", "between 3.5 and 5.0 mmol/L"
    ranged = _RANGE.search(window)
    if ranged and (ranged["unit"] or variable in {"age", "lvef"}):
        fact = _make(
            variable, "range", _number(ranged["lo"]), _number(ranged["hi"]),
            ranged["unit"], ranged.group(0),
        )  # fmt: skip
        if fact:
            return [fact]
    # 3. trailing operators: "40% or less", "18 years or older"
    trailing = _NUM_TRAIL.search(window)
    if trailing:
        fact = _make(
            variable, _trailing_symbol(trailing["trail"]), _number(trailing["num"]), None,
            trailing["unit"], trailing.group(0),
        )  # fmt: skip
        if fact:
            return [fact]
    return []


def _facts_before(variable: str, before: str) -> list[Fact]:
    """A value written just before the variable name: '>= 18 years of age'."""
    matches = list(_OP_NUM.finditer(before))
    if not matches:
        return []
    match = matches[-1]
    if len(before) - match.end() > 12:  # must sit right next to the mention
        return []
    fact = _make(
        variable, _operator_symbol(match["op"]), _number(match["num"]), None,
        match["unit"], match.group(0), before[match.end() :],
    )  # fmt: skip
    return [fact] if fact else []


def _nyha_facts(text: str) -> list[Fact]:
    facts: list[Fact] = []
    for mention in _NYHA_MENTION.finditer(text):
        window = text[mention.end() : mention.end() + 60]
        stop = re.search(r";|\.\s+[A-Z]", window)
        if stop:
            window = window[: stop.start()]
        chain = _NYHA_CHAIN.search(window)
        before = re.search(
            r"(≥|>=|≤|<=|>|<)\s*\(?$", text[max(0, mention.start() - 6) : mention.start()]
        )
        if before and chain:
            symbol = _operator_symbol(before.group(1))
            value = float(_ROMAN[chain["first"]])
            facts.append(
                Fact("nyha", symbol, value, None, "class", f"{before.group(1)} {chain['first']}")
            )
            continue
        with_operator = _NYHA_OP.search(window)
        if with_operator:
            symbol = _operator_symbol(with_operator["op"])
            value = float(_ROMAN[with_operator["cls"]])
            facts.append(Fact("nyha", symbol, value, None, "class", with_operator.group(0)))
            continue
        if not chain:
            continue
        classes = [_ROMAN[token] for token in re.findall(_CLASS, chain.group(0))]
        low, high = float(min(classes)), float(max(classes))
        span = " ".join(chain.group(0).split())
        # "Class greater than or equal to II": the comparison is in words before the numeral
        worded = re.search(
            rf"({_OPERATOR_PATTERN})\s*(?:or\s+equal\s+to\s+)?$",
            window[: chain.start()],
            re.IGNORECASE,
        )
        if worded and low == high:
            symbol = _operator_symbol(worded.group(1))
            facts.append(Fact("nyha", symbol, low, None, "class", f"{worded.group(1)} {span}"))
            continue
        # "NYHA II or more", "class III or higher"
        open_ended = re.match(
            r"\s*or\s+(?P<up>more|higher|greater|above|worse)|\s*or\s+(?P<down>less|lower|below|better)",
            window[chain.end() :],
            re.IGNORECASE,
        )
        if open_ended and low == high:
            symbol = ">=" if open_ended["up"] else "<="
            facts.append(Fact("nyha", symbol, low, None, "class", span))
            continue
        if low == high:
            facts.append(Fact("nyha", "=", low, None, "class", span))
        else:
            facts.append(Fact("nyha", "range", low, high, "class", span))
    return facts
