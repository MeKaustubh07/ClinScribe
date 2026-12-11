"""Scoring a draft's thresholds against the real trial's."""

import pytest

from clinscribe.evaluation.thresholds import score_thresholds, tagged_bounds

REFERENCE = [
    ("inclusion", "Age >= 18 years"),
    ("inclusion", "LVEF <= 40% by echocardiography"),
    ("exclusion", "eGFR < 30 mL/min/1.73m2"),
    ("exclusion", "Serum potassium > 5.5 mmol/L"),
    ("exclusion", "Pregnant or breastfeeding"),  # no number: invisible to this measure
]


@pytest.mark.req("R-040")
def test_recall_precision_and_variable_recall():
    draft = [
        ("inclusion", "Adults 18 years of age or older"),  # same bound, other words
        (
            "inclusion",
            "Left ventricular ejection fraction of 35% or less",
        ),  # right topic, wrong number
        ("exclusion", "Estimated GFR < 30 mL/min/1.73m2"),
        ("exclusion", "Hemoglobin < 9 g/dL"),  # not in the real trial
    ]
    score = score_thresholds(draft, REFERENCE)
    assert (score.reference_bounds, score.draft_bounds, score.matched) == (4, 4, 2)
    assert score.recall == 0.5 and score.precision == 0.5
    # age, LVEF and eGFR are constrained at all; potassium is not
    assert (score.reference_variables, score.variables_covered) == (4, 3)
    assert score.variable_recall == 0.75


def test_kind_matters_and_repeats_do_not():
    # the same threshold as an inclusion is the opposite criterion
    flipped = score_thresholds([("inclusion", "eGFR < 30 mL/min/1.73m2")], REFERENCE)
    assert flipped.matched == 0 and flipped.variables_covered == 0
    twice = [("inclusion", "Age >= 18 years"), ("inclusion", "Aged 18 years or over")]
    assert len(tagged_bounds(twice)) == 1
    assert score_thresholds(twice, REFERENCE).precision == 1.0


def test_units_are_compared_after_conversion_and_ranges_as_two_bounds():
    reference = [("exclusion", "Creatinine > 2.5 mg/dL"), ("inclusion", "LVEF >= 30% and <= 45%")]
    draft = [("exclusion", "Serum creatinine > 221 umol/L"), ("inclusion", "LVEF 30-45%")]
    score = score_thresholds(draft, reference)
    assert (score.reference_bounds, score.matched) == (3, 3)


def test_nothing_to_score_is_none_not_zero():
    score = score_thresholds([("inclusion", "Written informed consent")], REFERENCE)
    assert score.recall == 0.0 and score.precision is None
    assert score_thresholds([], [("inclusion", "Informed consent")]).recall is None
