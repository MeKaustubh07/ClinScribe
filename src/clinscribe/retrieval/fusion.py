"""Reciprocal Rank Fusion: merge several ranked lists using rank positions only.

    score(passage) = sum over lists of  1 / (k + rank in that list)

Rank starts at 1. A passage missing from a list adds nothing for that list. Scores
from different search methods are on different scales and cannot be added, but
ranks can: a passage that both methods place fairly high beats one that a single
method places first. `k` (60 by convention) damps the advantage of the very top ranks.
"""

from collections import defaultdict


def reciprocal_rank_fusion(
    rankings: dict[str, list[str]], k: int = 60
) -> list[tuple[str, float, dict[str, int]]]:
    """Fuse named ranked lists of IDs.

    Returns (id, fused score, {list name: rank}) sorted best first. Ties are broken
    by ID so the result is always the same for the same input.
    """
    scores: dict[str, float] = defaultdict(float)
    ranks: dict[str, dict[str, int]] = defaultdict(dict)
    for name, ranked_ids in rankings.items():
        for rank, item_id in enumerate(ranked_ids, start=1):
            if name in ranks[item_id]:
                continue  # a duplicate within one list counts once, at its best rank
            scores[item_id] += 1.0 / (k + rank)
            ranks[item_id][name] = rank
    ordered = sorted(scores, key=lambda item_id: (-scores[item_id], item_id))
    return [(item_id, scores[item_id], ranks[item_id]) for item_id in ordered]
