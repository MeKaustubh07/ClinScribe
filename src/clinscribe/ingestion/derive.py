"""Fields derived from a record: is it really a heart-failure trial, and its 'family'.

A *family* groups trials from the same sponsor testing the same intervention.
Sister trials reuse eligibility criteria almost word for word, so evaluation must
keep a family on one side of the dev/test split and remove the whole family from
retrieval when one of its trials is the target (guide, chapter 4).
"""

import re

from clinscribe.core.hashing import sha256_hex
from clinscribe.ingestion.schema import StudyRecord

TARGET_CONDITION = re.compile(r"heart failure|cardiac failure|cardiomyopath", re.IGNORECASE)

# Company-form words that vary between registrations of the same sponsor.
_SPONSOR_NOISE = {
    "inc", "incorporated", "ltd", "limited", "llc", "plc", "ag", "as", "sa", "nv", "bv",
    "gmbh", "corp", "corporation", "co", "company", "pharmaceuticals", "pharmaceutical",
    "pharma", "the", "kg", "spa", "ab", "oy", "kk",
}  # fmt: skip

# Interventions that say nothing about which drug is being tested.
_GENERIC_INTERVENTION = re.compile(
    r"placebo|standard (of )?care|usual care|sham|matching|background therapy|control",
    re.IGNORECASE,
)
_DOSE = re.compile(
    r"\b\d+([.,]\d+)?\s*(mg|mcg|µg|ug|g|ml|iu|units?)(\s*/\s*(kg|day|ml|h|hr))?\b", re.IGNORECASE
)


def is_target_indication(conditions: list[str]) -> bool:
    """True if heart failure (or cardiomyopathy) is a *named condition* of the trial.

    The registry's condition search also returns trials that merely mention heart
    failure, e.g. an atrial-fibrillation trial in patients with a history of it.
    """
    return any(TARGET_CONDITION.search(condition) for condition in conditions)


def normalise_sponsor(name: str | None) -> str:
    words = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower().replace("a/s", "as")).split()
    return " ".join(word for word in words if word not in _SPONSOR_NOISE)


def normalise_intervention(name: str) -> str:
    name = _DOSE.sub(" ", name.lower())
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", name).split())


def family_id(record: StudyRecord) -> str:
    """Sponsor + main intervention, hashed. Falls back to the trial's own ID.

    Known limits (families in the test set are checked by hand in week 2): sponsor
    spelling still varies, and combination or comparator arms can hide the main drug.
    """
    sponsor = normalise_sponsor(record.sponsor)
    names = sorted(
        {
            normalise_intervention(item.name)
            for item in record.interventions
            if not _GENERIC_INTERVENTION.search(item.name)
        }
        - {""}
    )
    if not sponsor or not names:
        return record.nct_id
    return "fam_" + sha256_hex(f"{sponsor}|{names[0]}".encode())[:12]
