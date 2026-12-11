"""Compare the second-model check with the reviewed calibration labels.

uv run python scripts/score_judge.py            run the current prompt over all 100 pairs
uv run python scripts/score_judge.py --show     also print every disagreement

Answers are cached in the database, so a repeat with an unchanged prompt costs nothing.
The 67 real pairs have been used to write this prompt, so their score is a fit to
tuning data; the 33 altered pairs have known answers by construction.
"""

import collections
import csv
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from clinscribe.core.db import make_session_factory
from clinscribe.core.llm import BedrockProvider, CachingProvider, ModelConfig
from clinscribe.core.settings import get_settings
from clinscribe.verification.checks import Cited
from clinscribe.verification.entailment import PROMPT_HASH, judge

ROOT = Path(__file__).resolve().parent.parent
TO_LABEL = {"entails": "supported", "partial": "partially_supported", "neutral": "unsupported",
            "contradicts": "contradicted"}  # fmt: skip
ORDER = ["supported", "partially_supported", "unsupported", "contradicted"]


def kappa(pairs: list[tuple[str, str]]) -> tuple[float, float]:
    n = len(pairs)
    observed = sum(a == b for a, b in pairs) / n
    mine = collections.Counter(a for a, _ in pairs)
    theirs = collections.Counter(b for _, b in pairs)
    chance = sum(mine[k] * theirs[k] for k in set(mine) | set(theirs)) / n / n
    # with one label only, agreement by chance is certain and kappa is undefined
    return observed, (observed - chance) / (1 - chance) if chance < 1 else float("nan")


def main() -> None:
    settings = get_settings()
    provider = CachingProvider(
        BedrockProvider(settings.aws_region, settings.bedrock_api_key), make_session_factory()
    )
    model = ModelConfig("haiku", settings.haiku_model_id, *settings.haiku_prices, max_tokens=500)
    with open(ROOT / "eval/calibration/v1/support_pairs.csv", newline="") as handle:
        rows = list(csv.DictReader(handle))

    def one(row: dict[str, str]) -> tuple[str, str, float]:
        cited = []
        for pid, body in zip(row["cited_passage_ids"].split(), row["cited_passages"].split(" || "),
                             strict=True):  # fmt: skip
            kind, text = body[1:].split(") ", 1)
            cited.append(Cited(pid, kind, text))
        judgement, result = judge(provider, model, row["claim_kind"], row["claim"], cited)
        return TO_LABEL[judgement.label], judgement.differences, result.cost_usd

    with ThreadPoolExecutor(max_workers=4) as pool:
        answers = list(pool.map(one, rows))
    print(f"prompt {PROMPT_HASH[:12]}  cost ${sum(a[2] for a in answers):.4f}")
    for name, keep in (("all 100", lambda r: True), ("67 real", lambda r: r["source"] == "draft"),
                       ("33 altered", lambda r: r["source"] == "synthetic")):  # fmt: skip
        pairs = [(a[0], r["label"]) for a, r in zip(answers, rows, strict=True) if keep(r)]
        exact, k4 = kappa(pairs)
        binary = [(a == "supported", b == "supported") for a, b in pairs]
        agree, k2 = kappa([(str(a), str(b)) for a, b in binary])
        print(f"\n{name}: four labels {exact:.1%} (kappa {k4:.2f}); "
              f"supported-or-not {agree:.1%} (kappa {k2:.2f})")  # fmt: skip
        table = collections.Counter(pairs)
        print("  judge \\ reviewer   " + "  ".join(f"{label[:9]:>9}" for label in ORDER))
        for mine in ORDER:
            print(f"  {mine[:18]:<18} " + "  ".join(f"{table[(mine, t)]:>9}" for t in ORDER))
    if "--show" in sys.argv:
        for (label, differences, _), row in zip(answers, rows, strict=True):
            if label != row["label"]:
                where = f"[{row['source']} {row['alteration']}]"
                print(f"\n{row['pair_id']} judge={label} reviewer={row['label']} {where}"
                      f"\n  claim: {row['claim'][:150]}"
                      f"\n  judge saw: {differences[:200]}"
                      f"\n  note: {row['note'][:160]}")  # fmt: skip


if __name__ == "__main__":
    main()
