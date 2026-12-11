import pytest

from clinscribe.ingestion.facts import extract_facts

pytestmark = pytest.mark.req("R-006")


def simple(text):
    """(variable, operator, value, value_high, unit) tuples, for compact assertions."""
    return [(f.variable, f.operator, f.value, f.value_high, f.unit) for f in extract_facts(text)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("LVEF ≤ 40%", [("lvef", "<=", 40.0, None, "%")]),
        ("LVEF <= 40 %", [("lvef", "<=", 40.0, None, "%")]),
        ("Left ventricular ejection fraction less than or equal to 35% by echo",
         [("lvef", "<=", 35.0, None, "%")]),
        ("LVEF of 40% or less", [("lvef", "<=", 40.0, None, "%")]),
        ("EF<45", [("lvef", "<", 45.0, None, "%")]),
        ("LVEF ≥ 30% and ≤ 45%", [("lvef", ">=", 30.0, None, "%"), ("lvef", "<=", 45.0, None, "%")]),
        ("Left ventricular ejection fraction 20-40% by echocardiography",
         [("lvef", "range", 20.0, 40.0, "%")]),
        ("Age ≥ 18 years", [("age", ">=", 18.0, None, "years")]),
        ("Men and women aged 18 years and older", [("age", ">=", 18.0, None, "years")]),
        ("At least 18 years of age", [("age", ">=", 18.0, None, "years")]),
        ("Patients aged 18-80 years", [("age", "range", 18.0, 80.0, "years")]),
        ("Age under 18", [("age", "<", 18.0, None, "years")]),
        ("eGFR < 30 mL/min/1.73 m² (CKD-EPI)", [("egfr", "<", 30.0, None, "mL/min/1.73m2")]),
        ("Creatinine clearance below 30 ml/min", [("egfr", "<", 30.0, None, "mL/min/1.73m2")]),
        ("Serum creatinine > 2.5 mg/dL", [("creatinine", ">", 221.0, None, "umol/L")]),
        ("NT-proBNP ≥ 600 pg/mL", [("nt_probnp", ">=", 600.0, None, "pg/mL")]),
        ("Serum potassium > 5.2 mmol/L at screening", [("potassium", ">", 5.2, None, "mmol/L")]),
        ("Potassium ≥5.5 mEq/L", [("potassium", ">=", 5.5, None, "mmol/L")]),
        ("Systolic blood pressure < 100 mm Hg", [("sbp", "<", 100.0, None, "mmHg")]),
        ("Hemoglobin less than 10 g/dL", [("hemoglobin", "<", 10.0, None, "g/dL")]),
        ("BMI of 40 kg/m2 or greater", [("bmi", ">=", 40.0, None, "kg/m2")]),
        ("HbA1c > 48 mmol/mol", [("hba1c", ">", 6.542, None, "%")]),
        ("NYHA class II-IV", [("nyha", "range", 2.0, 4.0, "class")]),
        ("New York Heart Association functional class II or III", [("nyha", "range", 2.0, 3.0, "class")]),
        ("NYHA Class IV symptoms", [("nyha", "=", 4.0, None, "class")]),
        ("Symptomatic heart failure (≥ NYHA Class II)", [("nyha", ">=", 2.0, None, "class")]),
        ("LVEF =<30% and NYHA II or more", [("lvef", "<=", 30.0, None, "%"), ("nyha", ">=", 2.0, None, "class")]),
        ("NT-pro BNP ≥660 pg/mL", [("nt_probnp", ">=", 660.0, None, "pg/mL")]),
        ("HR > 100 bpm", [("heart_rate", ">", 100.0, None, "bpm")]),
    ],
)  # fmt: skip
def test_extraction(text, expected):
    assert simple(text) == [pytest.approx(e) for e in expected]


def test_two_variables_in_one_criterion():
    facts = simple("BNP ≥ 100 pg/ml or NT-proBNP ≥ 300 pg/ml")
    assert ("bnp", ">=", 100.0, None, "pg/mL") in facts
    assert ("nt_probnp", ">=", 300.0, None, "pg/mL") in facts
    assert len(facts) == 2  # "BNP" inside "NT-proBNP" is not counted twice


def test_a_value_is_not_borrowed_from_the_next_variable():
    assert simple("Reduced LVEF and SBP < 90 mmHg") == [("sbp", "<", 90.0, None, "mmHg")]


@pytest.mark.parametrize(
    "text",
    [
        "LVEF measured within 6 months",  # a duration, not an LVEF value
        "Age greater than 1 week if born at 35 weeks gestation",  # weeks, not years
        "Creatinine > 2.5",  # no unit: mg/dL or µmol/L cannot be known
        "History of reduced ejection fraction",
        "Written informed consent",
        "LVEF 400%",  # implausible, and no operator
        "urine output ≤ 125 ml/hr over 2 hours",  # "hr" is hours here, not heart rate
    ],
)
def test_prefers_silence_to_a_guess(text):
    assert simple(text) == []


# The seven errors found by the hand check of 100 facts (docs/reports/evaluation.md).
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("left ventricular ejection fraction equal or less than 40%", [("lvef", "<=", 40.0, None, "%")]),
        ("ejection fraction at or lower than 45%", [("lvef", "<=", 45.0, None, "%")]),
        ("LVEF at or above 50%", [("lvef", ">=", 50.0, None, "%")]),
        ("New York Heart Association Class greater than or equal to II",
         [("nyha", ">=", 2.0, None, "class")]),
        ("NYHA class less than III", [("nyha", "<", 3.0, None, "class")]),
        ("eGFR<30ml/min, or ALT/AST>120U/L.", [("egfr", "<", 30.0, None, "mL/min/1.73m2")]),
        ("For newly enrolled infants <6 months of age: heart failure", []),
        ("Bone age ≤ 11 years for boys, and ≤ 10 years for girls", []),
    ],
)  # fmt: skip
def test_errors_found_by_the_hand_check(text, expected):
    assert simple(text) == [pytest.approx(e) for e in expected]


def test_pulse_pressure_is_not_read_as_diastolic_pressure():
    text = (
        "systolic blood pressure >140 mm Hg, and a diastolic blood pressure (less than or equal to) "
        "95 mm Hg) and elevated pulse pressure (systolic blood pressure [SBP] minus diastolic "
        "blood pressure [DBP] greater than 60 mm Hg)."
    )
    facts = simple(text)
    assert ("sbp", ">", 140.0, None, "mmHg") in facts
    assert not any(variable == "dbp" and value == 60.0 for variable, _, value, _, _ in facts)


def test_two_thresholds_for_one_variable_are_still_both_read():
    """The new stop at other measurements must not cost the ordinary double threshold."""
    assert simple("Systolic blood pressure <90mmHg or >160mmHg") == [
        ("sbp", "<", 90.0, None, "mmHg"), ("sbp", ">", 160.0, None, "mmHg"),
    ]  # fmt: skip


def test_raw_span_shows_where_the_fact_was_read():
    (fact,) = extract_facts("LVEF ≤ 40% within 6 months")
    assert fact.raw_span == "≤ 40%"


@pytest.mark.req("R-006")
@pytest.mark.parametrize(
    ("text", "operator", "value"),
    [
        # found when the first verified draft wrote an age this way and the gate could
        # not read it back
        ("Adults 18 years of age or older", ">=", 18.0),
        ("Men and women 21 years of age or above", ">=", 21.0),
        ("18 years of age and older", ">=", 18.0),
        ("Participants 18 years or older at screening", ">=", 18.0),
        ("Patients 80 years old or younger", "<=", 80.0),
        ("Patients older than 18 years", ">", 18.0),
        ("Subjects younger than 85 years", "<", 85.0),
    ],
)
def test_age_written_with_the_number_first(text, operator, value):
    facts = [f for f in extract_facts(text) if f.variable == "age"]
    assert [(f.operator, f.value) for f in facts] == [(operator, value)]


@pytest.mark.parametrize(
    "text",
    [
        "Diabetes for 10 years or more",  # a duration, not an age
        "Follow-up of 5 years or more",
        "Older than 6 months at enrolment",  # not years
        "History of smoking: 20 pack-years or more",
    ],
)
def test_durations_are_not_read_as_ages(text):
    assert [f for f in extract_facts(text) if f.variable == "age"] == []


def test_the_new_age_rule_never_adds_a_second_age():
    facts = [f for f in extract_facts("Age >= 18 years, i.e. 18 years of age or older")]
    assert [(f.variable, f.operator, f.value) for f in facts] == [("age", ">=", 18.0)]


@pytest.mark.req("R-006")
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # spellings the second labelling batch found the extractor had missed
        ("LVEF < or = 35%", ("lvef", "<=", 35.0)),
        ("Age > or = 18 years", ("age", ">=", 18.0)),
        ("Age >/= 18 years", ("age", ">=", 18.0)),
        ("Hemoglobin < 9 gm/dl", ("hemoglobin", "<", 9.0)),
        ("BMI > 45 kg/m*2", ("bmi", ">", 45.0)),
        ("Estimated GFR < 30 mL/min/1.73m2", ("egfr", "<", 30.0)),  # "GFR" without the "e"
    ],
)
def test_unusual_spellings_of_comparisons_and_units(text, expected):
    facts = extract_facts(text)
    assert [(f.variable, f.operator, f.value) for f in facts] == [expected]


def test_a_unit_written_once_for_two_measurements_is_not_borrowed():
    # "NT-proBNP >= 300 or BNP >= 100 pg/mL": the 300 has no unit of its own. Guessing
    # that it shares the next one's would usually be right and sometimes badly wrong.
    facts = extract_facts("NT-proBNP ≥ 300 or BNP ≥ 100 pg/mL")
    assert [(f.variable, f.value) for f in facts] == [("bnp", 100.0)]


def test_a_name_followed_by_its_abbreviation_does_not_take_the_previous_number():
    # found in real drafts: the gate removed a correct criterion because NT-proBNP was
    # read as both ">= 300" (BNP's number) and "> 300"
    facts = extract_facts(
        "Brain natriuretic peptide (BNP) ≥ 300 pg/mL or N-terminal pro-BNP (NT-proBNP) > 300 pg/mL"
    )
    assert {(f.variable, f.operator, f.value) for f in facts} == {
        ("bnp", ">=", 300.0), ("nt_probnp", ">", 300.0),
    }  # fmt: skip
    # the value-first form still works when no abbreviation follows
    assert [(f.variable, f.operator, f.value) for f in extract_facts("≤ 40% LVEF")] == [
        ("lvef", "<=", 40.0)
    ]
