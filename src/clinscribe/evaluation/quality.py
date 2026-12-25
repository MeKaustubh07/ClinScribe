"""The quality gate: has a change made the system measurably worse?

Tests say the code does what its author expected. They do not notice an extractor that
quietly reads three criteria fewer. This measures the parts that need no database, no
network and no model, on the reviewed files in eval/, and compares them with accepted
figures in eval/baselines/quality.json. The measurements are exact and repeatable, so
there is no tolerance: any drop fails.

What it cannot measure for free is the effect of a prompt. So each prompt's fingerprint is
stored next to the figures measured with it, and a changed prompt fails the gate until
someone has measured it again and recorded the result.
"""

import csv
import json
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from clinscribe.evaluation.facets import propose_facet
from clinscribe.evaluation.perturb import Case, build_cases, code_checks, outcome
from clinscribe.generation.prompts import PROMPT_HASH as DRAFTING
from clinscribe.ingestion.facts import extract_facts
from clinscribe.verification.checks import Cited
from clinscribe.verification.entailment import PROMPT_HASH as SECOND_MODEL

ROOT = Path(__file__).resolve().parents[3]
BASELINE = ROOT / "eval/baselines/quality.json"
# Each figure is a count, so a baseline reads as "148 of 150". Lower is better for these:
LOWER_IS_BETTER = {"false_alarms", "good_claims_removed"}


def _read(path: str) -> list[dict[str, str]]:
    with open(ROOT / path, newline="") as handle:
        return list(csv.DictReader(handle))


def _cited(row: dict[str, str]) -> list[Cited]:
    """Undo the calibration sheet's "(kind) text || (kind) text"."""
    found = []
    for passage_id, body in zip(
        row["cited_passage_ids"].split(), row["cited_passages"].split(" || "), strict=True
    ):
        kind, _, words = body.partition(") ")
        found.append(Cited(passage_id, kind.removeprefix("("), words))
    return found


def measure() -> dict[str, dict[str, int]]:
    """Every figure as {"count": n, "of": total}."""
    criteria = _read("eval/gold/v1/pilot_sections.csv") + _read("eval/gold/v1/batch2_sections.csv")
    with_facts = [r for r in criteria if extract_facts(r["text"])]
    cases = build_cases(
        [SimpleNamespace(id=r["passage_id"], kind=r["kind"], text=r["text"]) for r in with_facts]
    )
    total: Counter[str] = Counter(c.kind for c in cases)
    noticed: Counter[str] = Counter(c.kind for c in cases if outcome(code_checks(c)) != "passed")
    figures = {
        "criteria_with_a_threshold_read": (len(with_facts), len(criteria)),
        "false_alarms": (noticed["untouched"], total["untouched"]),
        **{
            f"caught_wrong_{kind}": (noticed[kind], total[kind])
            for kind in ("number", "operator", "unit", "polarity", "citation")
        },
    }

    unseen = _read("eval/gold/v1/batch2_sections.csv")
    figures["topic_right"] = (
        sum(propose_facet(r["text"]) == r["facet"] for r in unseen), len(unseen),
    )  # fmt: skip

    def verdict(row: dict[str, str]) -> str:
        """The code checks alone, over every passage the claim cites."""
        cited = _cited(row)
        together = " ; ".join(c.text for c in cited)
        source = Cited(cited[0].passage_id, cited[0].kind, together)
        return outcome(code_checks(Case("", row["claim_kind"], row["claim"], source)))

    pairs = _read("eval/calibration/v1/support_pairs.csv")
    altered = [r for r in pairs if r["source"] == "synthetic" and r["label"] == "contradicted"]
    good = [r for r in pairs if r["source"] == "draft" and r["label"] == "supported"]
    figures["altered_claims_noticed"] = (sum(verdict(r) != "passed" for r in altered), len(altered))
    figures["good_claims_removed"] = (sum(verdict(r) == "rejected" for r in good), len(good))
    return {name: {"count": count, "of": of} for name, (count, of) in figures.items()}


def fingerprints() -> dict[str, str]:
    return {"drafting": DRAFTING, "second_model": SECOND_MODEL}


def compare(
    found: dict[str, dict[str, int]], prompts: dict[str, str], baseline: dict[str, Any]
) -> list[str]:
    """What got worse, in words. An empty list means the gate is open."""
    problems = []
    accepted = baseline["figures"]
    for name in sorted(set(accepted) | set(found)):
        if name not in found or name not in accepted:
            where = "no longer measured" if name not in found else "has no accepted figure"
            problems.append(f"{name}: {where}")
            continue
        now, before = found[name], accepted[name]
        if now["of"] != before["of"]:
            problems.append(
                f"{name}: measured on {now['of']} cases, accepted on {before['of']}; "
                "not comparable, so accept a new figure on purpose"
            )
            continue
        change = now["count"] - before["count"]
        if (change > 0) if name in LOWER_IS_BETTER else (change < 0):
            problems.append(f"{name}: {now['count']} of {now['of']}, was {before['count']}")
    for name, fingerprint in prompts.items():
        if baseline["prompts"].get(name, {}).get("hash") != fingerprint:
            problems.append(
                f"the {name} prompt changed since it was last measured; measure it again and "
                "record the result in eval/baselines/quality.json"
            )
    return problems


def load() -> dict[str, Any]:
    return json.loads(BASELINE.read_text())
