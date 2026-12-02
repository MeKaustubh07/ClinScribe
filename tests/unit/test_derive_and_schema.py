import pytest
from pydantic import ValidationError

from clinscribe.ingestion.derive import family_id, is_target_indication, normalise_sponsor
from clinscribe.ingestion.schema import StudyRecord
from tests.conftest import make_study


@pytest.mark.req("R-002")
def test_valid_record():
    record = StudyRecord.from_api(make_study("NCT01234567", protocol_doc=True))
    assert record.nct_id == "NCT01234567"
    assert record.phases == ["PHASE3"]
    assert record.has_protocol_doc
    assert record.start_date.isoformat() == "2015-04-01"  # "2015-04" -> first of the month


@pytest.mark.req("R-002")
@pytest.mark.parametrize(
    "study",
    [
        make_study("BAD-ID"),
        make_study(criteria=None),
        make_study(criteria="   \n "),
        {"protocolSection": {}},
        {},
    ],
)
def test_invalid_records_are_rejected(study):
    with pytest.raises(ValidationError):
        StudyRecord.from_api(study)


@pytest.mark.req("R-008")
def test_target_indication_needs_heart_failure_as_a_named_condition():
    assert is_target_indication(["Heart Failure, Systolic"])
    assert is_target_indication(["Dilated Cardiomyopathy"])
    assert not is_target_indication(["Atrial Fibrillation", "Stroke"])


@pytest.mark.req("R-008")
def test_sponsor_spellings_normalise_to_the_same_name():
    assert normalise_sponsor("Acme Pharma Inc.") == normalise_sponsor("ACME Pharmaceuticals, Ltd")


@pytest.mark.req("R-008")
def test_sister_trials_share_a_family():
    phase2 = StudyRecord.from_api(
        make_study("NCT00000001", sponsor="Acme Pharma Inc.",
                   interventions=[("DRUG", "Drug X 5 mg"), ("DRUG", "Placebo")])
    )  # fmt: skip
    phase3 = StudyRecord.from_api(
        make_study("NCT00000002", sponsor="Acme Pharmaceuticals Ltd",
                   interventions=[("DRUG", "Matching placebo"), ("DRUG", "Drug X 10 mg")])
    )  # fmt: skip
    other = StudyRecord.from_api(
        make_study("NCT00000003", sponsor="Acme Pharma Inc.", interventions=[("DRUG", "Drug Y")])
    )
    assert family_id(phase2) == family_id(phase3)
    assert family_id(other) != family_id(phase2)


@pytest.mark.req("R-008")
def test_trial_with_only_generic_interventions_is_its_own_family():
    record = StudyRecord.from_api(
        make_study("NCT00000009", interventions=[("OTHER", "Usual care")])
    )
    assert family_id(record) == "NCT00000009"
