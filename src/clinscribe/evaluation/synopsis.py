"""A trial description built from a registry record, for evaluation.

To test the drafter on a real trial we need what a protocol author would have had
before writing the eligibility section: the disease, the phase, the treatment, a
description of the study and its main outcome. The registry record holds all of
those in public fields. The eligibility text itself is never used here: it is the
answer the draft will be compared with.

One known weakness, stated in the report: a registry "brief summary" sometimes
restates part of the eligibility ("in patients with LVEF below 40%"). A real synopsis
would say as much, but it does give the drafter a head start on those criteria.
"""

from typing import Any

from clinscribe.generation.schemas import Synopsis


def _dig(data: dict[str, Any], *path: str) -> Any:
    current: Any = data
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0] + "…"


def synopsis_from_record(payload: dict[str, Any]) -> Synopsis:
    """Raises pydantic.ValidationError if the record lacks what a synopsis needs."""
    ps = payload.get("protocolSection") or {}
    conditions = _dig(ps, "conditionsModule", "conditions") or []
    phases = _dig(ps, "designModule", "phases") or []
    interventions = _dig(ps, "armsInterventionsModule", "interventions") or []
    outcomes = _dig(ps, "outcomesModule", "primaryOutcomes") or []
    summary = _dig(ps, "descriptionModule", "briefSummary") or ""
    title = _dig(ps, "identificationModule", "officialTitle") or _dig(
        ps, "identificationModule", "briefTitle"
    )
    names = [item["name"] for item in interventions if item.get("name")]
    return Synopsis(
        indication=_clip("; ".join(conditions), 200),
        phase="PHASE3" if "PHASE3" in phases else "PHASE2",
        intervention=_clip("; ".join(names) or (title or ""), 200),
        intervention_type=next((i["type"] for i in interventions if i.get("type")), None),
        population=_clip(summary or (title or ""), 1500),
        primary_endpoint=_clip(
            (outcomes[0].get("measure") if outcomes else "") or "Not stated", 500
        ),
    )
