"""Every conversion factor is checked against a published reference value."""

import pytest

from clinscribe.ingestion.units import to_canonical, unit_key

pytestmark = pytest.mark.req("R-007")


@pytest.mark.parametrize(
    ("written", "key"),
    [
        ("mL / min / 1.73 m²", "ml/min/1.73m2"),
        ("ml/min/1.73m^2", "ml/min/1.73m2"),
        ("mL/min per 1,73 m2", "ml/min/1.73m2"),
        ("µmol/L", "umol/l"),
        ("μmol / L", "umol/l"),
        ("mm Hg", "mmhg"),
        ("percent", "%"),
        ("yrs", "years"),
        ("beats per minute", "bpm"),
        ("kg/m²", "kg/m2"),
    ],
)
def test_unit_key(written, key):
    assert unit_key(written) == key


@pytest.mark.parametrize(
    ("variable", "value", "unit", "expected", "canonical_unit"),
    [
        # creatinine: 1 mg/dL = 88.4 µmol/L (molar mass 113.12 g/mol)
        ("creatinine", 1.0, "mg/dL", 88.4, "umol/L"),
        ("creatinine", 2.5, "mg/dL", 221.0, "umol/L"),
        ("creatinine", 221, "µmol/L", 221.0, "umol/L"),
        # NT-proBNP: 1 pg/mL = 0.118 pmol/L (molar mass about 8457 g/mol)
        ("nt_probnp", 118, "pmol/L", 1000.0, "pg/mL"),
        ("nt_probnp", 600, "ng/L", 600.0, "pg/mL"),
        # BNP: 1 pg/mL = 0.289 pmol/L (molar mass about 3464 g/mol)
        ("bnp", 28.9, "pmol/L", 100.0, "pg/mL"),
        # potassium is monovalent: 1 mEq/L = 1 mmol/L
        ("potassium", 5.5, "mEq/L", 5.5, "mmol/L"),
        # haemoglobin: g/L -> g/dL is /10; 1 mmol/L (monomer) = 1.611 g/dL
        ("hemoglobin", 100, "g/L", 10.0, "g/dL"),
        ("hemoglobin", 6.2, "mmol/L", 9.9882, "g/dL"),
        # HbA1c: NGSP % = IFCC mmol/mol / 10.929 + 2.15; 48 mmol/mol is 6.5%
        ("hba1c", 48, "mmol/mol", 6.542, "%"),
        ("egfr", 30, "mL/min", 30.0, "mL/min/1.73m2"),
    ],
)
def test_conversion(variable, value, unit, expected, canonical_unit):
    converted = to_canonical(variable, value, unit)
    assert converted is not None
    assert converted[0] == pytest.approx(expected, rel=1e-3)
    assert converted[1] == canonical_unit


def test_unit_that_does_not_belong_to_the_variable_gives_no_fact():
    assert to_canonical("lvef", 6, "months") is None
    assert to_canonical("potassium", 5.5, "mg/dL") is None


def test_unitless_is_accepted_only_where_the_unit_is_unambiguous():
    assert to_canonical("lvef", 40, None) == (40.0, "%")
    assert to_canonical("creatinine", 2.5, None) is None  # mg/dL or µmol/L? cannot know


def test_implausible_values_are_discarded():
    assert to_canonical("lvef", 400, "%") is None
    assert to_canonical("potassium", 55, "mmol/L") is None
