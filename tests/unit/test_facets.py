"""The topic guesser. Every case here was a wrong guess when the first ten trials
were labelled by hand (eval/gold/v1/pilot_sections.csv)."""

import pytest

from clinscribe.evaluation.facets import FACETS, propose_facet


@pytest.mark.parametrize(
    ("text", "facet"),
    [
        # an age written in full wins over the word "consent" later in the sentence
        ("Must be >= 40 years old at the time of signing the informed consent", "age"),
        ("Able to provide written informed consent", "consent"),
        # "adrenal" contains "renal"
        ("Known adrenal insufficiency", "other"),
        ("Severe renal impairment (eGFR < 20 mL/min/1.73m2)", "renal"),
        ("Portal hypertension", "other"),
        ("Uncontrolled hypertension", "blood_pressure"),
        # a contraindication that lists vital signs is about the contraindication
        ("Contraindication to beta-blockers (heart rate < 45, systolic blood pressure < 100)",
         "allergy_contraindication"),
        ("Patients with an implantable cardioverter-defibrillator", "heart_rhythm_device"),
        # a transplant rule that also mentions a pacing device
        ("Heart transplant, LVAD or CRT implantation planned", "transplant_mcs"),
        ("Hypertrophic obstructive cardiomyopathy", "valvular_structural"),
        ("Any condition limiting survival to less than one year, including heart failure",
         "malignancy_life_expectancy"),
        ("Documented HFpEF", "hf_diagnosis"),
        ("History of T2DM", "diabetes_metabolic"),
        ("Men must agree not to donate sperm", "pregnancy_contraception"),
        ("Participation in another clinical trial within 30 days", "other_trial_participation"),
        ("Willing to attend all study visits", "other"),
    ],
)  # fmt: skip
def test_propose_facet(text, facet):
    assert propose_facet(text) == facet


def test_every_rule_names_a_listed_facet_and_other_is_last():
    assert FACETS[-1] == "other" and len(FACETS) == len(set(FACETS)) == 26
