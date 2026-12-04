"""Small statistics helpers, written out so each can be explained."""

import random
from collections.abc import Sequence


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else float("nan")


def percentile(values: Sequence[float], q: float) -> float:
    """The value below which a fraction q of the data falls (q = 0.5 is the median)."""
    if not values:
        return float("nan")
    ordered = sorted(values)
    position = q * (len(ordered) - 1)
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def bootstrap_ci(
    values: Sequence[float], *, resamples: int = 2000, confidence: float = 0.95, seed: int = 0
) -> tuple[float, float]:
    """A confidence interval for the mean, by resampling.

    `values` holds one number per trial. Draw as many trials as we have, WITH
    replacement, take their mean, and repeat many times. The middle 95% of those
    means is the interval. It shows how much the result would move with a different
    sample of trials. Resampling is by trial because criteria inside one trial are
    not independent of each other.
    """
    if len(values) < 2:
        return (float("nan"), float("nan"))
    rng = random.Random(seed)  # a fixed seed makes the interval reproducible
    count = len(values)
    means = sorted(
        mean([values[rng.randrange(count)] for _ in range(count)]) for _ in range(resamples)
    )
    tail = (1 - confidence) / 2
    return (percentile(means, tail), percentile(means, 1 - tail))
