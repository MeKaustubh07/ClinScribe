"""Variables found in heart-failure eligibility criteria, and their units.

Each variable has ONE canonical unit. A value written in any accepted unit is
converted to it, so "creatinine <= 2.5 mg/dL" and "creatinine <= 221 µmol/L"
compare as equal. Conversion factors are molecule-specific (they depend on
molecular weight), which is why they are written out here and unit-tested
against reference values, not taken from a general units library.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class VariableSpec:
    name: str
    pattern: str  # regex (case-insensitive) that finds a mention of the variable
    canonical_unit: str
    # accepted unit key -> function converting a value in that unit to the canonical unit
    units: dict[str, Callable[[float], float]]
    plausible: tuple[float, float]  # canonical values outside this range are discarded
    allow_unitless: bool = True  # "LVEF < 40" without "%" is still usable


def _same(value: float) -> float:
    return value


def _times(factor: float) -> Callable[[float], float]:
    return lambda value: value * factor


VARIABLES: list[VariableSpec] = [
    VariableSpec(
        "lvef",
        r"\bLVEF\b|(?-i:\bEF\b)|ejection\s+fraction",
        "%",
        {"%": _same},
        (5, 85),
    ),
    VariableSpec(
        "age",
        # "bone age" and "gestational age" are other measurements, not the patient's age
        r"(?<!bone )(?<!gestational )\bage[ds]?\b|\byears?\s+of\s+age\b|\byears?\s+old\b",
        "years",
        {"years": _same},
        (0, 120),
    ),
    VariableSpec(
        "egfr",
        r"\be-?GFR\b|\bGFR\b|glomerular\s+filtration\s+rate|creatinine\s+clearance|\bCrCl\b",
        "mL/min/1.73m2",
        {"ml/min/1.73m2": _same, "ml/min": _same},
        (5, 150),
    ),
    VariableSpec(
        "creatinine",
        r"(?<!\w)creatinine(?!\s+clearance)",
        "umol/L",
        {"umol/l": _same, "mg/dl": _times(88.4)},
        (20, 1500),
        allow_unitless=False,
    ),
    VariableSpec(
        "nt_probnp",
        r"NT[\s-]*pro[\s-]*BNP|N[\s-]terminal\s+pro[\s-]*(?:BNP|B[\s-]type\s+natriuretic\s+peptide)",
        "pg/mL",
        {"pg/ml": _same, "ng/l": _same, "pmol/l": _times(1 / 0.118)},
        (10, 50000),
        allow_unitless=False,
    ),
    VariableSpec(
        "bnp",
        r"(?<![\w-])(?<!pro\s)BNP\b|(?<!pro[\s-])(?<!pro)B[\s-]type\s+natriuretic\s+peptide",
        "pg/mL",
        {"pg/ml": _same, "ng/l": _same, "pmol/l": _times(1 / 0.289)},
        (5, 20000),
        allow_unitless=False,
    ),
    VariableSpec(
        "potassium",
        r"potassium|(?-i:\bK\+)",
        "mmol/L",
        {"mmol/l": _same, "meq/l": _same},
        (2, 8),
    ),
    VariableSpec(
        "sodium",
        r"(?<!\w)sodium\b",
        "mmol/L",
        {"mmol/l": _same, "meq/l": _same},
        (100, 170),
    ),
    VariableSpec(
        "sbp",
        r"systolic\s+(?:blood\s+)?pressure|\bSBP\b|systolic\s+BP",
        "mmHg",
        {"mmhg": _same},
        (50, 260),
    ),
    VariableSpec(
        "dbp",
        r"diastolic\s+(?:blood\s+)?pressure|\bDBP\b|diastolic\s+BP",
        "mmHg",
        {"mmhg": _same},
        (30, 160),
    ),
    VariableSpec(
        "heart_rate",
        r"heart\s+rate|(?-i:\bHR\b)",
        "bpm",
        {"bpm": _same},
        (20, 220),
    ),
    VariableSpec(
        "hemoglobin",
        r"ha?emoglobin(?!\s*A1c)|\bHgb\b|(?-i:\bHb\b)(?!\s*A1c)",
        "g/dL",
        {"g/dl": _same, "g/l": _times(0.1), "mmol/l": _times(1.611)},
        (3, 22),
        allow_unitless=False,
    ),
    VariableSpec(
        "bmi",
        r"\bBMI\b|body\s+mass\s+index",
        "kg/m2",
        {"kg/m2": _same},
        (10, 80),
    ),
    VariableSpec(
        "hba1c",
        r"HbA1c|A1c\b|glycated\s+ha?emoglobin|glycosylated\s+ha?emoglobin",
        "%",
        {"%": _same, "mmol/mol": lambda v: v / 10.929 + 2.15},
        (3, 20),
    ),
]

VARIABLE_BY_NAME = {spec.name: spec for spec in VARIABLES}

# Finds a unit as written in text. Longer alternatives first.
UNIT_PATTERN = (
    r"%|percent"
    r"|years?|yrs?"
    r"|mL\s*/\s*min(?:ute)?(?:\s*(?:/|per)\s*1[.,]73\s*m\s*(?:2|²|\^2))?"
    r"|mg\s*/\s*dL"
    r"|[µμu]mol\s*/\s*L"
    r"|pg\s*/\s*mL|ng\s*/\s*L|pmol\s*/\s*L"
    r"|mmol\s*/\s*mol|mmol\s*/\s*L|mEq\s*/\s*L"
    r"|mm\s*Hg"
    r"|gm?\s*/\s*dL|g\s*/\s*L"
    r"|kg\s*/\s*m\s*(?:2|²|\^2|\*\s*2)"
    r"|bpm|beats\s*(?:/|per)\s*min(?:ute)?|b\s*/\s*min"
)


def unit_key(raw_unit: str) -> str:
    """Normalise a unit as written ("mL / min / 1.73 m²") to a lookup key ("ml/min/1.73m2")."""
    key = re.sub(r"\s+", "", raw_unit.lower())
    key = key.replace("µ", "u").replace("μ", "u").replace("²", "2").replace("^2", "2")
    key = key.replace("minute", "min").replace("per", "/").replace(",", ".")
    key = key.replace("*2", "2").replace(
        "gm/dl", "g/dl"
    )  # "kg/m*2", "gm/dl" as some records write them
    if key in {"percent", "/cent"}:
        return "%"
    if key in {"year", "years", "yr", "yrs"}:
        return "years"
    if key in {"beats/min", "b/min"}:
        return "bpm"
    return key


def to_canonical(variable: str, value: float, raw_unit: str | None) -> tuple[float, str] | None:
    """Convert to the variable's canonical unit.

    Returns None when the unit does not belong to this variable (e.g. "months" after
    an LVEF mention), or is missing where it is needed to interpret the number, or
    the result is implausible. None means "no fact", never "a guessed fact".
    """
    spec = VARIABLE_BY_NAME[variable]
    if raw_unit is None:
        if not spec.allow_unitless:
            return None
        converted = value
    else:
        convert = spec.units.get(unit_key(raw_unit))
        if convert is None:
            return None
        converted = convert(value)
    low, high = spec.plausible
    if not low <= converted <= high:
        return None
    return round(converted, 4), spec.canonical_unit
