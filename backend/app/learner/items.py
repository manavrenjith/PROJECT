"""Pure standard-library item statistics for the question bank.

Descriptive analytics only: attempts, observed correct rate, 95% Wilson
confidence interval, empirical-Bayes shrinkage toward the concept mean, and
a low-sample flag. Zero third-party or database dependencies.
"""

from collections import defaultdict
from dataclasses import dataclass
import math
from typing import Dict, List, Optional, Sequence, Tuple

DEFAULT_Z_95: float = 1.959963984540054


@dataclass(frozen=True)
class ItemOutcome:
    """Single anonymised student response linked to a bank item and concept."""

    item_id: str
    concept_id: str
    correct: bool
    concept_label: Optional[str] = None


@dataclass(frozen=True)
class ItemStat:
    """Descriptive statistics for one question bank item."""

    item_id: str
    concept_id: str
    concept_label: Optional[str]
    attempts: int
    correct_count: int
    correct_rate: float
    wilson_low: float
    wilson_high: float
    concept_mean: float
    eb_shrunk_rate: float
    low_sample: bool


def wilson_interval(
    successes: int,
    attempts: int,
    z: float = DEFAULT_Z_95,
) -> Tuple[float, float]:
    """Compute the two-sided Wilson score interval for a binomial proportion."""
    n = int(attempts)
    if n <= 0:
        return (0.0, 0.0)
    k = max(0, min(n, int(successes)))
    p_hat = float(k) / float(n)
    z2 = float(z) * float(z)
    n_f = float(n)
    denom = 1.0 + z2 / n_f
    center = (p_hat + z2 / (2.0 * n_f)) / denom
    margin = (float(z) * math.sqrt((p_hat * (1.0 - p_hat) + z2 / (4.0 * n_f)) / n_f)) / denom
    lo = max(0.0, center - margin)
    hi = min(1.0, center + margin)
    return (lo, hi)


def empirical_bayes_rate(
    successes: int,
    attempts: int,
    prior_mean: float,
    prior_strength: float = 10.0,
) -> float:
    """Shrink item correct rate toward concept prior_mean with pseudo-count prior_strength."""
    n = max(0, int(attempts))
    m = max(0.0, float(prior_strength))
    p0 = max(0.0, min(1.0, float(prior_mean)))
    denom = float(n) + m
    if denom <= 0.0:
        return p0
    k = max(0, min(n, int(successes)))
    return max(0.0, min(1.0, (float(k) + m * p0) / denom))


def compute_item_stats(
    outcomes: Sequence[ItemOutcome],
    *,
    min_attempts: int = 10,
    prior_strength: float = 10.0,
    z: float = DEFAULT_Z_95,
) -> List[ItemStat]:
    """Aggregate ItemOutcome rows into per-item Wilson 95% CI and concept-shrunk EB stats."""
    if not outcomes:
        return []

    concept_counts: Dict[str, List[int]] = defaultdict(lambda: [0, 0])  # [correct, total]
    item_counts: Dict[Tuple[str, str], List[int]] = defaultdict(lambda: [0, 0])
    concept_labels: Dict[str, Optional[str]] = {}

    for obs in outcomes:
        c_key = obs.concept_id or "__unassigned__"
        key = (obs.item_id, c_key)
        c_entry = concept_counts[c_key]
        i_entry = item_counts[key]
        c_entry[1] += 1
        i_entry[1] += 1
        if obs.correct:
            c_entry[0] += 1
            i_entry[0] += 1
        if obs.concept_label and c_key not in concept_labels:
            concept_labels[c_key] = obs.concept_label

    concept_means: Dict[str, float] = {
        c_key: (float(corr) / float(tot) if tot > 0 else 0.0)
        for c_key, (corr, tot) in concept_counts.items()
    }

    n_thresh = max(1, int(min_attempts))
    results: List[ItemStat] = []
    for (item_id, c_key), (corr, tot) in sorted(item_counts.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        obs_rate = float(corr) / float(tot) if tot > 0 else 0.0
        w_lo, w_hi = wilson_interval(corr, tot, z=z)
        c_mean = concept_means.get(c_key, obs_rate)
        eb_rate = empirical_bayes_rate(corr, tot, c_mean, prior_strength=prior_strength)
        results.append(
            ItemStat(
                item_id=item_id,
                concept_id=c_key,
                concept_label=concept_labels.get(c_key),
                attempts=tot,
                correct_count=corr,
                correct_rate=obs_rate,
                wilson_low=w_lo,
                wilson_high=w_hi,
                concept_mean=c_mean,
                eb_shrunk_rate=eb_rate,
                low_sample=(tot < n_thresh),
            )
        )
    return results
