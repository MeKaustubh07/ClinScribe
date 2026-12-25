"""Compare the free quality measurements with the accepted ones. Exit code 1 if worse.

python scripts/quality_gate.py            check
python scripts/quality_gate.py --accept   write today's figures as the accepted ones; say
                                          why in the commit. Prompts are not accepted this
                                          way: they have to be measured first.
"""

import json
import sys

from clinscribe.evaluation.quality import BASELINE, compare, fingerprints, load, measure

found = measure()
baseline = load()
for name, figure in found.items():
    was = baseline["figures"].get(name, {}).get("count", "-")
    print(f"{name:<32} {figure['count']:>4} of {figure['of']:<4} accepted {was}")
if "--accept" in sys.argv:
    BASELINE.write_text(json.dumps({**baseline, "figures": found}, indent=2) + "\n")
    print("accepted")
    baseline = load()
problems = compare(found, fingerprints(), baseline)
for problem in problems:
    print(f"WORSE  {problem}")
sys.exit(1 if problems else 0)
