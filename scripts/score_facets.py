"""Score the rule-based topic guesser against reviewed labels.

python scripts/score_facets.py            the pilot sheet (the rules were tuned on this one)
python scripts/score_facets.py batch2     the second batch (trials the rules never saw)
"""

import csv
import sys
from pathlib import Path

from clinscribe.evaluation.facets import propose_facet

ROOT = Path(__file__).resolve().parent.parent
SHEETS = {"pilot": "pilot_sections.csv", "batch2": "batch2_sections.csv"}
name = sys.argv[1] if len(sys.argv) > 1 else "pilot"
with open(ROOT / "eval/gold/v1" / SHEETS[name], newline="") as handle:
    rows = list(csv.DictReader(handle))
wrong = [(r["passage_id"], r["facet"], propose_facet(r["text"]), r["text"][:90]) for r in rows]
wrong = [w for w in wrong if w[1] != w[2]]
right = len(rows) - len(wrong)
print(f"{name}: {right} of {len(rows)} correct ({100 * right / len(rows):.1f}%)")
for passage_id, label, guess, text in wrong:
    print(f"  {passage_id}  label={label}  guess={guess}  | {text}")
