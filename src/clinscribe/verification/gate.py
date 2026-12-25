"""The three-way gate: every claim leaves with a verdict and the reasons for it.

    supported     every check passed, and the second model agrees the citation says so
    uncertain     nothing is proven wrong, but something needs a person
                  (including a threshold whose direction is the opposite of its
                  source's: it stays uncertain until a person has decided, and no
                  check can lift it to supported)
    unsupported   code found a definite error; removed from the draft, kept on record

Only code can remove a claim. The second model can withhold "supported" and say why,
but its "contradicts" sends the claim to a person; it does not delete it. When its
removals were compared with human labels, every one was a claim the reviewer called
partly supported (a softened or added detail), not a contradiction (ADR 0010).

Order matters for cost and for trust. Code runs first. If code already proves the
claim wrong, the model is never asked: the answer would change nothing.
"""

from dataclasses import dataclass, field
from typing import Literal

from clinscribe.core.llm import Budget, BudgetExceeded, LLMProvider, ModelConfig
from clinscribe.verification.checks import (
    CheckResult,
    Cited,
    Status,
    check_citation,
    check_facts,
    check_numbers_present,
    check_polarity,
)
from clinscribe.verification.entailment import Label, judge
from clinscribe.verification.safety import addressed_to_a_model

Verdict = Literal["supported", "uncertain", "unsupported"]
_ENTAILMENT_STATUS: dict[str, Status] = {
    "entails": "pass",
    "partial": "flag",
    "neutral": "flag",
    "contradicts": "fail",
}


@dataclass(frozen=True)
class Verification:
    verdict: Verdict
    checks: list[CheckResult]
    entailment: Label | None = None
    reasons: list[str] = field(default_factory=list)  # why it is not simply "supported"


def decide(checks: list[CheckResult], entailment: Label | None, adapted: bool) -> Verdict:
    """The verdict table, as code. Pure, so it can be tested row by row."""
    status = {check.name: check.status for check in checks}
    if status.get("citation") == "fail":
        return "unsupported"
    if adapted:
        # The drafter said it changed something on purpose. Whether that change suits
        # this trial is a judgement, so it always goes to a person, whatever the
        # checks say; a declared change is not an error to delete.
        return "uncertain"
    if status.get("facts") == "fail":
        return "unsupported"
    clean = all(s in ("pass", "not_applicable") for s in status.values())
    return "supported" if clean and entailment == "entails" else "uncertain"


@dataclass
class Verifier:
    provider: LLMProvider | None  # None = code checks only
    model: ModelConfig | None = None

    def verify(
        self,
        *,
        kind: str,
        text: str,
        cited_ids: list[str],
        adapted: bool,
        available: dict[str, Cited],
        budget: Budget | None = None,
    ) -> Verification:
        checks = [check_citation(cited_ids, available)]
        cited = [available[pid] for pid in cited_ids if pid in available]
        entailment: Label | None = None
        reasons: list[str] = []
        if checks[0].status == "pass":
            facts = check_facts(text, cited)
            checks += [
                check_polarity(kind, cited),
                facts,
                check_numbers_present(text, cited, facts_passed=facts.status == "pass"),
            ]
            steering = [p.passage_id for p in cited if addressed_to_a_model(p.text)]
            if steering:
                checks.append(
                    CheckResult(
                        "source_safety", "flag",
                        f"the source contains text addressed to a language model: {steering}",
                    )
                )  # fmt: skip
            definite = any(c.status == "fail" for c in checks) and not adapted
            if self.provider is not None and self.model is not None and not definite:
                try:
                    if budget is not None:
                        budget.check()
                    judgement, result = judge(self.provider, self.model, kind, text, cited)
                    if budget is not None:
                        budget.add(result)
                    entailment = judgement.label
                    checks.append(
                        CheckResult("entailment", _ENTAILMENT_STATUS[entailment], judgement.reason)
                    )
                except BudgetExceeded as error:
                    checks.append(CheckResult("entailment", "not_checked", str(error)))
                except Exception as error:  # a failed check must not lose the claim
                    checks.append(
                        CheckResult(
                            "entailment", "not_checked", f"{type(error).__name__}: {error!s:.150}"
                        )
                    )
        verdict = decide(checks, entailment, adapted)
        if verdict != "supported":
            if adapted:
                reasons.append("the drafter changed something from the source (adapted)")
            reasons += [
                f"{c.name}: {c.detail}"
                for c in checks
                if c.status in ("fail", "flag", "not_checked")
            ]
            if not reasons and entailment is None:
                reasons.append("not judged by the second model")
        return Verification(verdict, checks, entailment, reasons)
