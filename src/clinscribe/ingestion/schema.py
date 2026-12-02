"""The shape we require of a registry record.

Only the fields ClinScribe uses are modelled. A record that does not fit is
quarantined with the validation error; it is never guessed at.
"""

from datetime import date
from typing import Any

from pydantic import BaseModel, Field, field_validator


def _dig(data: dict[str, Any], *path: str) -> Any:
    """Walk nested dicts; return None if any step is missing."""
    current: Any = data
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _parse_partial_date(value: Any) -> date | None:
    """Registry dates are 'YYYY-MM-DD' or 'YYYY-MM'. A missing day becomes the 1st."""
    if not isinstance(value, str) or not value:
        return None
    parts = value.split("-")
    try:
        year = int(parts[0])
        month = int(parts[1]) if len(parts) > 1 else 1
        day = int(parts[2]) if len(parts) > 2 else 1
        return date(year, month, day)
    except (ValueError, IndexError):
        return None


class Intervention(BaseModel):
    type: str | None = None
    name: str


class StudyRecord(BaseModel):
    nct_id: str = Field(pattern=r"^NCT\d{8}$")
    title: str | None = None
    conditions: list[str] = []
    phases: list[str] = Field(min_length=1)
    study_type: str | None = None
    status: str | None = None
    sponsor: str | None = None
    sponsor_class: str | None = None
    interventions: list[Intervention] = []
    eligibility_criteria: str = Field(min_length=1)
    first_posted: date | None = None
    start_date: date | None = None
    last_update_posted: date | None = None
    has_protocol_doc: bool = False

    @field_validator("eligibility_criteria")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("eligibility criteria are blank")
        return value

    @classmethod
    def from_api(cls, study: dict[str, Any]) -> "StudyRecord":
        """Build from the API's nested JSON. Raises pydantic.ValidationError if it does not fit."""
        ps = study.get("protocolSection") or {}
        large_docs = _dig(study, "documentSection", "largeDocumentModule", "largeDocs") or []
        return cls.model_validate(
            {
                "nct_id": _dig(ps, "identificationModule", "nctId") or "",
                "title": _dig(ps, "identificationModule", "officialTitle")
                or _dig(ps, "identificationModule", "briefTitle"),
                "conditions": _dig(ps, "conditionsModule", "conditions") or [],
                "phases": _dig(ps, "designModule", "phases") or [],
                "study_type": _dig(ps, "designModule", "studyType"),
                "status": _dig(ps, "statusModule", "overallStatus"),
                "sponsor": _dig(ps, "sponsorCollaboratorsModule", "leadSponsor", "name"),
                "sponsor_class": _dig(ps, "sponsorCollaboratorsModule", "leadSponsor", "class"),
                "interventions": [
                    {"type": item.get("type"), "name": item.get("name") or ""}
                    for item in (_dig(ps, "armsInterventionsModule", "interventions") or [])
                    if item.get("name")
                ],
                "eligibility_criteria": _dig(ps, "eligibilityModule", "eligibilityCriteria") or "",
                "first_posted": _parse_partial_date(
                    _dig(ps, "statusModule", "studyFirstPostDateStruct", "date")
                ),
                "start_date": _parse_partial_date(
                    _dig(ps, "statusModule", "startDateStruct", "date")
                ),
                "last_update_posted": _parse_partial_date(
                    _dig(ps, "statusModule", "lastUpdatePostDateStruct", "date")
                ),
                "has_protocol_doc": any(doc.get("hasProtocol") for doc in large_docs),
            }
        )
