"""Score the rule-based topic guesser against the reviewed pilot labels.

python scripts/score_facets.py            accuracy, and the rules it still gets wrong
"""

import csv
from pathlib import Path

from clinscribe.evaluation.facets import propose_facet

ROOT = Path(__file__).resolve().parent.parent
with open(ROOT / "eval/gold/v1/pilot_sections.csv", newline="") as handle:
    rows = list(csv.DictReader(handle))
wrong = [(r["passage_id"], r["facet"], propose_facet(r["text"]), r["text"][:90]) for r in rows]
wrong = [w for w in wrong if w[1] != w[2]]
right = len(rows) - len(wrong)
print(f"{right} of {len(rows)} correct ({100 * right / len(rows):.1f}%)")
for passage_id, label, guess, text in wrong:
    print(f"  {passage_id}  label={label}  guess={guess}  | {text}")
