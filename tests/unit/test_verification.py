"""The verification gate: each code check on a table of claim/passage pairs, then
the verdict table row by row. No model is involved in any of this."""

import pytest

from clinscribe.core.llm import FakeProvider, ModelConfig
from clinscribe.evaluation.perturb import (
    Case,
    code_checks,
    outcome,
    perturb_number,
    perturb_operator,
    perturb_unit,
)
from clinscribe.verification.checks import (
    CheckResult,
    Cited,
    check_citation,
    check_facts,
    check_numbers_present,
    check_polarity,
)
from clinscribe.verification.gate import Verifier, decide

MODEL = ModelConfig("small", "model-x", 1.0, 5.0)


def cite(text: str, kind: str = "inclusion") -> list[Cited]:
    return [Cited("NCT1:inc:1", kind, text)]


@pytest.mark.req("R-030")
@pytest.mark.parametrize(
    ("claim", "passage", "status"),
    [
        # the same threshold, however it is worded
        ("LVEF <= 40%", "Left ventricular ejection fraction of 40% or less", "pass"),
        ("LVEF between 30% and 45%", "LVEF >= 30% and <= 45%", "pass"),
        ("NYHA class II-IV", "NYHA functional class II, III or IV", "pass"),
        ("eGFR < 30 mL/min/1.73m2", "eGFR (MDRD) < 30 ml/min/1.73m2 or on dialysis", "pass"),
        ("Systolic blood pressure >= 180 mmHg", "SBP >= 180 mmHg or DBP >= 110 mmHg", "pass"),
        # the same threshold in another unit: 2.5 mg/dL x 88.4 = 221 umol/L
        ("Creatinine > 221 umol/L", "Serum creatinine > 2.5 mg/dL", "pass"),
        # a changed number
        ("LVEF <= 35%", "LVEF <= 40%", "fail"),
        ("Serum potassium > 5.0 mmol/L", "Serum potassium > 5.5 mmol/L", "fail"),
        ("eGFR < 45 mL/min/1.73m2", "eGFR < 30 mL/min/1.73m2", "fail"),
        # a changed comparison
        ("LVEF < 40%", "LVEF <= 40%", "fail"),
        # same number, opposite direction: one of the two is wrong, a person decides
        ("LVEF >= 40%", "LVEF <= 40%", "flag"),
        ("Hemoglobin > 9 g/dL", "Hemoglobin < 9 g/dL", "flag"),
        # opposite direction and a different number is simply a different threshold
        ("LVEF >= 50%", "LVEF <= 40%", "fail"),
        # an opposite direction next to a definite error does not rescue the claim
        ("LVEF >= 40% and age >= 21 years", "LVEF <= 40% and age >= 18 years", "fail"),
        # one of two thresholds changed
        ("SBP >= 180 mmHg or DBP >= 100 mmHg", "SBP >= 180 mmHg or DBP >= 110 mmHg", "fail"),
        # the claim states a threshold; the citation has none this code can read
        ("eGFR < 30 mL/min/1.73m2", "Severe renal impairment", "not_checked"),
        ("LVEF <= 40%", "Reduced ejection fraction on echocardiography", "not_checked"),
        # nothing numeric on a known variable
        ("Written informed consent", "Signed informed consent", "not_applicable"),
        ("Stroke within 60 days", "Stroke within 90 days", "not_applicable"),
        # the unit was swapped for one that makes no sense here, so the claim's threshold
        # cannot be read; the citation's can, and the claim repeats its number
        ("Serum creatinine > 2.0 umol/L", "Serum creatinine > 2.0 mg/dL", "not_checked"),
        ("Hemoglobin < 10 g/L", "Hemoglobin < 10 g/dL", "not_checked"),
        # ... also when another threshold in the same claim is fine
        (
            "Creatinine > 3 umol/L or eGFR < 30 mL/min",
            "Creatinine > 3 mg/dL or eGFR < 30 mL/min",
            "not_checked",
        ),
        # a claim that takes one condition from a longer passage is not caught by that rule
        ("Age >= 18 years", "Age >= 18 years and LVEF <= 40%", "pass"),
        ("Written informed consent", "Informed consent; LVEF <= 40%", "not_applicable"),
    ],
)
def test_check_facts(claim, passage, status):
    assert check_facts(claim, cite(passage)).status == status


def test_check_facts_explains_a_failure_in_words():
    result = check_facts("LVEF <= 35%", cite("LVEF <= 40%"))
    assert result.detail == "claim says lvef <= 35; cited passages say lvef <= 40"


def test_check_facts_reads_every_cited_passage():
    cited = [Cited("a", "inclusion", "Age >= 18 years"), Cited("b", "inclusion", "LVEF <= 40%")]
    assert check_facts("Age >= 18 years and LVEF <= 40%", cited).status == "pass"
    assert check_facts("Age >= 18 years and LVEF <= 35%", cited).status == "fail"


@pytest.mark.req("R-030")
@pytest.mark.parametrize(
    ("claim", "passage", "status"),
    [
        ("Stroke within 60 days", "Stroke within 60 days of screening", "pass"),
        ("Stroke within 60 days", "Stroke within 90 days", "flag"),
        ("ALT > 3 times the upper limit of normal", "ALT or AST > 3x ULN", "pass"),
        ("ALT > 5 times the upper limit of normal", "ALT or AST > 3x ULN", "flag"),
        ("HbA1c > 8.0%", "HbA1c > 8%", "pass"),  # 8.0 and 8 are the same number
        ("Stroke within 3 months", "Stroke within three months", "flag"),  # digits only
        ("Written informed consent", "Signed informed consent", "not_applicable"),
    ],
)
def test_check_numbers_present(claim, passage, status):
    assert check_numbers_present(claim, cite(passage)).status == status


def test_a_converted_unit_is_not_flagged_as_a_missing_number():
    cited = cite("Serum creatinine > 2.5 mg/dL")
    assert check_numbers_present("Creatinine > 221 umol/L", cited).status == "flag"
    assert check_numbers_present("Creatinine > 221 umol/L", cited, facts_passed=True).status in (
        "pass", "not_applicable",
    )  # fmt: skip


@pytest.mark.req("R-030")
def test_citation_and_polarity():
    available = {"NCT1:inc:1": Cited("NCT1:inc:1", "inclusion", "LVEF <= 40%")}
    assert check_citation(["NCT1:inc:1"], available).status == "pass"
    assert check_citation(["NCT9:inc:9"], available).status == "fail"
    assert check_citation([], available).status == "fail"
    assert check_polarity("inclusion", cite("x", "inclusion")).status == "pass"
    flipped = check_polarity("inclusion", cite("x", "exclusion"))
    assert flipped.status == "flag" and "exclusion" in flipped.detail
    mixed = [Cited("a", "exclusion", "x"), Cited("b", "inclusion", "y")]
    assert check_polarity("inclusion", mixed).status == "pass"  # one matching citation is enough


SOURCE_WITH_AN_ERROR = (
    "Uncontrolled hypertension (defined as systolic at 180 mmHg or above and/or "
    "diastolic blood pressure at 110 mmHg or below)"
)


@pytest.mark.req("R-031")
def test_an_opposite_direction_is_recorded_with_both_versions_and_the_source_words():
    # found in real drafts: the registry text says "or below" where it means "or above";
    # the drafter corrected it. Code cannot know who is right, so it keeps both.
    result = check_facts(
        "Uncontrolled hypertension (diastolic blood pressure at 110 mmHg or above)",
        [Cited("NCT9:exc:10", "exclusion", SOURCE_WITH_AN_ERROR)],
    )
    assert result.status == "flag"
    assert result.mismatches == (
        {
            "variable": "dbp", "generated": "dbp >= 110", "source": "dbp <= 110",
            "source_passage_id": "NCT9:exc:10", "source_text": SOURCE_WITH_AN_ERROR,
            "reason": "same measurement and number, opposite direction",
        },
    )  # fmt: skip
    assert "draft says dbp >= 110, source [NCT9:exc:10] says dbp <= 110" in result.detail
    # the draft that copies the source has nothing to flag
    assert (
        check_facts(SOURCE_WITH_AN_ERROR, [Cited("x", "exclusion", SOURCE_WITH_AN_ERROR)]).status
        == "pass"
    )


@pytest.mark.req("R-031")
def test_the_real_case_a_corrected_source_error_reaches_a_person():
    # what the large model actually wrote: it also spelt out "systolic blood pressure",
    # which this code reads in the draft and cannot read in the source
    claim = (
        "Uncontrolled hypotension (defined as symptomatic systolic blood pressure < 90 mmHg) or "
        "hypertension (defined as systolic blood pressure at 180 mmHg or above and/or diastolic "
        "blood pressure at 110 mmHg or above)"
    )
    source = (
        "Uncontrolled hypotension (defined as symptomatic systolic blood pressure < 90 mmHg) - or "
        + (SOURCE_WITH_AN_ERROR.removeprefix("Uncontrolled "))
    )
    result = check_facts(claim, [Cited("NCT9:exc:14", "exclusion", source)])
    assert result.status == "flag"
    assert [(m["generated"], m["source"]) for m in result.mismatches] == [
        ("dbp >= 110", "dbp <= 110")
    ]
    assert "sbp >= 180" in result.detail  # said to be unread, not said to be wrong
    # a number that is nowhere in the source is still a definite error
    assert (
        check_facts(claim.replace("180", "170"), [Cited("x", "exclusion", source)]).status == "fail"
    )


@pytest.mark.req("R-031")
def test_an_opposite_direction_stays_uncertain_whatever_the_second_model_says():
    available = {"NCT9:exc:10": Cited("NCT9:exc:10", "exclusion", SOURCE_WITH_AN_ERROR)}
    for label in ("entails", "contradicts"):
        verifier, _ = _verifier(label)
        result = verifier.verify(
            kind="exclusion", cited_ids=["NCT9:exc:10"], adapted=False, available=available,
            text="Uncontrolled hypertension (diastolic blood pressure at 110 mmHg or above)",
        )  # fmt: skip
        assert result.verdict == "uncertain"
        assert any("a person must decide which is right" in reason for reason in result.reasons)


def _checks(**status):
    base = {"citation": "pass", "polarity": "pass", "facts": "pass", "numbers_present": "pass"}
    return [CheckResult(name, s) for name, s in {**base, **status}.items()]


@pytest.mark.req("R-030")
@pytest.mark.parametrize(
    ("checks", "entailment", "adapted", "verdict"),
    [
        (_checks(), "entails", False, "supported"),
        (_checks(facts="not_applicable", numbers_present="not_applicable"), "entails", False,
         "supported"),
        # definite errors
        (_checks(citation="fail"), None, False, "unsupported"),
        (_checks(citation="fail"), None, True, "unsupported"),  # even if declared adapted
        (_checks(facts="fail"), None, False, "unsupported"),
        # anything short of certain goes to a person
        (_checks(), "neutral", False, "uncertain"),
        (_checks(), "partial", False, "uncertain"),  # a detail was added or dropped
        # the second model alone never removes a claim: its "contradicts" goes to a person
        (_checks(), "contradicts", False, "uncertain"),
        (_checks(facts="fail"), "contradicts", False, "unsupported"),  # code did; that removes it
        (_checks(), None, False, "uncertain"),  # the second model was never asked
        (_checks(polarity="flag"), "entails", False, "uncertain"),
        (_checks(numbers_present="flag"), "entails", False, "uncertain"),
        (_checks(facts="not_checked"), "entails", False, "uncertain"),
        # opposite direction to the source: never removed by code, never passed by a model
        (_checks(facts="flag"), "entails", False, "uncertain"),
        (_checks(facts="flag"), "contradicts", False, "uncertain"),
        (_checks(facts="flag"), None, False, "uncertain"),
        # a declared change is a decision for a person, never deleted, never waved through
        (_checks(), "entails", True, "uncertain"),
        (_checks(facts="fail"), "contradicts", True, "uncertain"),
    ],
)  # fmt: skip
def test_verdict_table(checks, entailment, adapted, verdict):
    assert decide(checks, entailment, adapted) == verdict


def _verifier(label: str) -> tuple[Verifier, FakeProvider]:
    provider = FakeProvider(lambda *_: {"differences": "none", "label": label, "reason": "because"})
    return Verifier(provider, MODEL), provider


@pytest.mark.req("R-030")
def test_verifier_end_to_end():
    available = {"NCT1:inc:1": Cited("NCT1:inc:1", "inclusion", "LVEF <= 40% on echocardiography")}
    ask = {"kind": "inclusion", "cited_ids": ["NCT1:inc:1"], "adapted": False,
           "available": available}  # fmt: skip

    verifier, provider = _verifier("entails")
    good = verifier.verify(text="LVEF <= 40%", **ask)
    assert good.verdict == "supported" and good.reasons == [] and good.entailment == "entails"
    assert [c.name for c in good.checks] == [
        "citation", "polarity", "facts", "numbers_present", "entailment",
    ]  # fmt: skip
    # the second model saw the claim and its citation, and nothing else
    _, user = provider.calls[0]
    assert "LVEF <= 40%" in user and "[NCT1:inc:1] (inclusion)" in user

    # code already proved it wrong: the model is not asked (no cost, and no second
    # opinion that could talk the gate out of a wrong number)
    verifier, provider = _verifier("entails")
    wrong = verifier.verify(text="LVEF <= 35%", **ask)
    assert wrong.verdict == "unsupported" and provider.calls == []
    assert wrong.reasons == ["facts: claim says lvef <= 35; cited passages say lvef <= 40",
                             "numbers_present: not written in any cited passage: 35"]  # fmt: skip

    verifier, _ = _verifier("contradicts")
    disputed = verifier.verify(text="Reduced ejection fraction", **ask)
    assert disputed.verdict == "uncertain" and disputed.reasons == ["entailment: because"]
    verifier, _ = _verifier("neutral")
    unsure = verifier.verify(text="Reduced ejection fraction", **ask)
    assert unsure.verdict == "uncertain" and unsure.reasons == ["entailment: because"]

    code_only = Verifier(None).verify(text="LVEF <= 40%", **ask)
    assert code_only.verdict == "uncertain" and code_only.entailment is None


def test_a_failing_second_model_does_not_lose_the_claim():
    def broken(*_):
        raise TimeoutError("no answer")

    available = {"NCT1:inc:1": Cited("NCT1:inc:1", "inclusion", "LVEF <= 40%")}
    result = Verifier(FakeProvider(broken), MODEL).verify(
        kind="inclusion", text="LVEF <= 40%", cited_ids=["NCT1:inc:1"], adapted=False,
        available=available,
    )  # fmt: skip
    assert result.verdict == "uncertain"
    assert result.reasons == ["entailment: TimeoutError: no answer"]


# ---- errors made on purpose ---------------------------------------------------------


def test_perturbations_change_exactly_one_thing():
    assert perturb_number("LVEF <= 40% at screening") == "LVEF <= 50% at screening"
    assert perturb_number("Serum potassium > 5.5 mmol/L") == "Serum potassium > 6.5 mmol/L"
    assert perturb_operator("LVEF <= 40% at screening") == "LVEF >= 40% at screening"
    assert perturb_operator("eGFR ≥ 30 mL/min/1.73m2") == "eGFR ≤ 30 mL/min/1.73m2"
    assert perturb_unit("Serum creatinine > 2.5 mg/dL") == "Serum creatinine > 2.5 µmol/L"
    assert perturb_number("Written informed consent") is None  # nothing to damage
    assert perturb_operator("LVEF of 40% or less") is None  # the comparison is in words


@pytest.mark.req("R-030")
@pytest.mark.parametrize(
    ("kind", "claim_kind", "claim", "expected"),
    [
        ("untouched", "inclusion", "LVEF <= 40% at screening", "passed"),
        ("number", "inclusion", "LVEF <= 50% at screening", "rejected"),
        ("operator", "inclusion", "LVEF >= 40% at screening", "flagged"),
        ("polarity", "exclusion", "LVEF <= 40% at screening", "flagged"),
    ],
)
def test_the_code_checks_catch_each_kind_of_damage(kind, claim_kind, claim, expected):
    cited = Cited("NCT1:inc:1", "inclusion", "LVEF <= 40% at screening")
    assert outcome(code_checks(Case(kind, claim_kind, claim, cited))) == expected
