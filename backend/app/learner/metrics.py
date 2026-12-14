"""Pure-Python binary probabilistic classification and calibration metrics."""

import math
from typing import Dict, List, Sequence, Tuple


def _validate_inputs(
    y_true: Sequence[int | bool],
    y_pred: Sequence[float],
) -> Tuple[List[int], List[float]]:
    if len(y_true) != len(y_pred):
        raise ValueError(
            f"y_true and y_pred must have equal length, got {len(y_true)} and {len(y_pred)}"
        )
    if len(y_true) == 0:
        raise ValueError("Cannot compute metrics on empty sequences.")
    ys = [1 if bool(y) else 0 for y in y_true]
    ps = [float(p) for p in y_pred]
    return ys, ps


def log_loss(
    y_true: Sequence[int | bool],
    y_pred: Sequence[float],
    eps: float = 1e-15,
) -> float:
    """Compute mean binary cross-entropy (log-loss) in nats."""
    ys, ps = _validate_inputs(y_true, y_pred)
    total = 0.0
    hi = 1.0 - eps
    for y, p in zip(ys, ps):
        pc = eps if p < eps else (hi if p > hi else p)
        if y == 1:
            total -= math.log(pc)
        else:
            total -= math.log(1.0 - pc)
    return total / float(len(ys))


def brier(
    y_true: Sequence[int | bool],
    y_pred: Sequence[float],
) -> float:
    """Compute mean Brier score: mean((p - y)^2)."""
    ys, ps = _validate_inputs(y_true, y_pred)
    total = 0.0
    for y, p in zip(ys, ps):
        diff = p - float(y)
        total += diff * diff
    return total / float(len(ys))


def accuracy(
    y_true: Sequence[int | bool],
    y_pred: Sequence[float],
    threshold: float = 0.5,
) -> float:
    """Compute classification accuracy at threshold (default 0.5)."""
    ys, ps = _validate_inputs(y_true, y_pred)
    correct = 0
    for y, p in zip(ys, ps):
        pred = 1 if p >= threshold else 0
        if pred == y:
            correct += 1
    return float(correct) / float(len(ys))


def ece(
    y_true: Sequence[int | bool],
    y_pred: Sequence[float],
    n_bins: int = 10,
) -> float:
    """Compute Expected Calibration Error (ECE) over equal-width bins in [0, 1]."""
    if n_bins <= 0:
        raise ValueError(f"n_bins must be positive, got {n_bins}")
    ys, ps = _validate_inputs(y_true, y_pred)
    n = len(ys)

    counts = [0] * n_bins
    sum_y = [0.0] * n_bins
    sum_p = [0.0] * n_bins

    for y, p in zip(ys, ps):
        pc = 0.0 if p < 0.0 else (1.0 if p > 1.0 else p)
        idx = min(n_bins - 1, int(pc * n_bins))
        counts[idx] += 1
        sum_y[idx] += float(y)
        sum_p[idx] += pc

    total_ece = 0.0
    for idx in range(n_bins):
        c = counts[idx]
        if c > 0:
            avg_acc = sum_y[idx] / float(c)
            avg_conf = sum_p[idx] / float(c)
            total_ece += (float(c) / float(n)) * abs(avg_acc - avg_conf)
    return total_ece


def auc(
    y_true: Sequence[int | bool],
    y_pred: Sequence[float],
) -> float:
    """Compute ROC-AUC via Mann-Whitney U with exact average-rank tie handling.

    Returns ``float('nan')`` when ``y_true`` contains only positives or only negatives.
    """
    ys, ps = _validate_inputs(y_true, y_pred)
    n_pos = sum(ys)
    n_neg = len(ys) - n_pos
    if n_pos == 0 or n_neg == 0:
        return float("nan")

    pairs = sorted(zip(ps, ys), key=lambda item: item[0])
    n = len(pairs)
    rank_sum_pos = 0.0
    i = 0
    while i < n:
        j = i + 1
        p_val = pairs[i][0]
        while j < n and pairs[j][0] == p_val:
            j += 1
        # 1-based ranks are (i + 1) .. j; average rank is (i + 1 + j) / 2.0
        avg_rank = 0.5 * float(i + 1 + j)
        pos_in_tie = sum(pairs[k][1] for k in range(i, j))
        rank_sum_pos += float(pos_in_tie) * avg_rank
        i = j

    u_stat = rank_sum_pos - float(n_pos * (n_pos + 1)) / 2.0
    return u_stat / float(n_pos * n_neg)


def compute_metrics(
    y_true: Sequence[int | bool],
    y_pred: Sequence[float],
) -> Dict[str, float]:
    """Compute all standard evaluation metrics for binary probability predictions."""
    return {
        "auc": auc(y_true, y_pred),
        "log_loss": log_loss(y_true, y_pred),
        "brier": brier(y_true, y_pred),
        "ece": ece(y_true, y_pred, n_bins=10),
        "accuracy": accuracy(y_true, y_pred, threshold=0.5),
        "n_events": float(len(y_true)),
    }


def reliability_table(
    y_true: Sequence[int | bool],
    y_pred: Sequence[float],
    n_bins: int = 10,
) -> List[Dict[str, float | int | str | None]]:
    """Compute equal-width calibration reliability table over [0, 1]."""
    if n_bins <= 0:
        raise ValueError(f"n_bins must be positive, got {n_bins}")
    ys, ps = _validate_inputs(y_true, y_pred)

    counts = [0] * n_bins
    sum_y = [0.0] * n_bins
    sum_p = [0.0] * n_bins
    for y, p in zip(ys, ps):
        pc = 0.0 if p < 0.0 else (1.0 if p > 1.0 else p)
        idx = min(n_bins - 1, int(pc * n_bins))
        counts[idx] += 1
        sum_y[idx] += float(y)
        sum_p[idx] += pc

    rows: List[Dict[str, float | int | str | None]] = []
    width = 1.0 / float(n_bins)
    for idx in range(n_bins):
        lo = idx * width
        hi = (idx + 1) * width
        bracket = "]" if idx == n_bins - 1 else ")"
        c = counts[idx]
        rows.append(
            {
                "bin_index": idx,
                "bin": f"[{lo:.1f}, {hi:.1f}{bracket}",
                "lower": round(lo, 4),
                "upper": round(hi, 4),
                "count": c,
                "mean_pred": round(sum_p[idx] / float(c), 6) if c > 0 else None,
                "observed_rate": round(sum_y[idx] / float(c), 6) if c > 0 else None,
            }
        )
    return rows
