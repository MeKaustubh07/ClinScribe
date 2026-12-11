"""The shapes that pass through the drafting workflow.

`FacetDraft` is what the model must return. The same class produces the JSON
Schema sent to the model and validates what comes back.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Kind = Literal["inclusion", "exclusion"]
SECTIONS: dict[str, str] = {"inclusion": "5.2", "exclusion": "5.3"}  # ICH M11 numbering
SECTION_TITLES = {"5.2": "Inclusion Criteria", "5.3": "Exclusion Criteria"}


class Synopsis(BaseModel):
    """What the user supplies: a short description of the planned trial."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    indication: str = Field(min_length=3, max_length=200)
    phase: Literal["PHASE2", "PHASE3"]
    intervention: str = Field(min_length=2, max_length=200)
    intervention_type: str | None = Field(default=None, max_length=40)  # e.g. "DRUG"
    population: str = Field(min_length=10, max_length=1500)
    primary_endpoint: str = Field(min_length=5, max_length=500)


class DraftedCriterion(BaseModel):
    """One criterion as the model writes it."""

    kind: Kind
    text: str = Field(min_length=5, max_length=600)
    cited_passage_ids: list[str] = Field(
        min_length=1, description="IDs of the passages this criterion is taken from"
    )
    adapted: bool = Field(
        description="true if any number, unit or condition differs from the cited passages"
    )
    adaptation_note: str | None = Field(
        default=None, description="what was changed and why; required when adapted is true"
    )


class FacetDraft(BaseModel):
    """The model's answer for one topic. An empty list means: no suitable precedent."""

    criteria: list[DraftedCriterion] = Field(max_length=4)


class Claim(BaseModel):
    """A criterion that passed the citation check and is in the draft."""

    number: int
    section: str
    facet: str
    kind: Kind
    text: str
    cited_passage_ids: list[str]
    adapted: bool
    adaptation_note: str | None = None
    verdict: Literal["supported", "uncertain", "unsupported"] | None = None  # None = not verified
    reasons: list[str] = []  # why it is not simply "supported"
    checks: list[dict[str, str]] = []
    entailment: str | None = None
    # thresholds whose direction is the opposite of the source's; both versions kept
    mismatches: list[dict[str, str]] = []


class RejectedClaim(BaseModel):
    facet: str
    text: str
    reason: str


class Evidence(BaseModel):
    """A passage the model was shown, kept so every citation can be displayed."""

    passage_id: str
    nct_id: str
    kind: Kind
    text: str
    support_count: int
    rerank_score: float | None = None


class DraftResult(BaseModel):
    status: Literal["drafted", "refused"]
    synopsis: Synopsis | None
    claims: list[Claim] = []
    refusals: list[str] = []  # reasons, in plain words
    rejected: list[RejectedClaim] = []
    unsupported: list[Claim] = []  # failed the gate: out of the draft, kept on record
    evidence: dict[str, list[Evidence]] = {}  # facet -> passages shown to the model
    config_hash: str = ""
    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    model_calls: int = 0
    cached_calls: int = 0
    latency_ms: float = 0.0
    draft_id: int | None = None

    def markdown(self) -> str:
        if self.status == "refused":
            return "**Draft refused.**\n\n" + "\n".join(f"- {r}" for r in self.refusals)
        lines = ["## 5 Trial Population", ""]
        for section, title in SECTION_TITLES.items():
            lines += [f"### {section} {title}", ""]
            for claim in (c for c in self.claims if c.section == section):
                mark = " **(check)**" if claim.verdict == "uncertain" else ""
                cites = ", ".join(claim.cited_passage_ids)
                source = f" [{cites}]" if cites else ""  # the model-alone setup cites nothing
                lines.append(f"{claim.number}. {claim.text}{mark}{source}")
                lines += [f"    - check: {reason}" for reason in claim.reasons]
                for m in claim.mismatches:
                    lines += [
                        f"    - draft says: {m['generated']}",
                        f"    - source says: {m['source']} [{m['source_passage_id']}] "
                        f'"{" ".join(m["source_text"].split())}"',
                        "    - not decided: needs a reviewer (source error or drafting error?)",
                    ]
            lines.append("")
        if self.refusals:
            lines += ["### Not drafted", ""] + [f"- {r}" for r in self.refusals] + [""]
        lines.append("*Draft for human review. Not for clinical use.*")
        return "\n".join(lines)
