"""Offline prequential replay harness with student-level CV, temporal split, and bootstrap CIs."""

from collections import defaultdict
from dataclasses import asdict, dataclass, field
import json
import math
from pathlib import Path
import random
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from app.learner.events import AnswerObs
from app.learner.metrics import auc as compute_auc
from app.learner.metrics import brier as compute_brier
from app.learner.metrics import compute_metrics
from app.learner.metrics import ece as compute_ece
from app.learner.metrics import log_loss as compute_log_loss
from app.learner.models.base import Predictor
from app.learner.models.baselines import (
    CurrentPadamPredictor,
    EmaPredictor,
    GlobalMeanPredictor,
)
from app.learner.models.bkt_forget import BktForgetPredictor

MIN_SUFFICIENT_STUDENTS: int = 20
MIN_SUFFICIENT_EVENTS: int = 500
BASELINE_KEY: str = "B1_padam_current"
METRIC_NAMES: Tuple[str, ...] = ("log_loss", "auc", "brier", "ece", "accuracy")


@dataclass(frozen=True)
class DataSufficiencyStatus:
    """Data-sufficiency check result for offline replay."""

    is_sufficient: bool
    n_students: int
    n_events: int
    min_students: int = MIN_SUFFICIENT_STUDENTS
    min_events: int = MIN_SUFFICIENT_EVENTS
    warning: Optional[str] = None


@dataclass(frozen=True)
class MetricEstimate:
    """Point estimate and 95% student-bootstrap confidence interval."""

    value: Optional[float]
    ci_low: Optional[float]
    ci_high: Optional[float]


@dataclass(frozen=True)
class ModelSegmentReport:
    """Metrics and paired differences vs B1 for one model in one segment."""

    model_name: str
    n_events: int
    n_students: int
    metrics: Dict[str, MetricEstimate]
    paired_diff_vs_b1: Dict[str, MetricEstimate] = field(default_factory=dict)


@dataclass
class ReplayReport:
    """Complete structured output of an offline replay evaluation run."""

    dataset_name: str
    split_mode: str
    seed: int
    n_folds: int
    temporal_frac: Optional[float]
    n_bootstrap: int
    sufficiency: DataSufficiencyStatus
    segments: Dict[str, Dict[str, ModelSegmentReport]]
    fitted_m1_params: List[Dict[str, Any]]
    folds: List[List[str]]

    def to_dict(self) -> Dict[str, Any]:
        def _est(m: MetricEstimate) -> Dict[str, Optional[float]]:
            def _clean(x: Optional[float]) -> Optional[float]:
                if x is None or math.isnan(x) or math.isinf(x):
                    return None
                return round(x, 6)

            return {
                "value": _clean(m.value),
                "ci_low": _clean(m.ci_low),
                "ci_high": _clean(m.ci_high),
            }

        seg_out: Dict[str, Dict[str, Any]] = {}
        for seg_name, models_map in self.segments.items():
            seg_out[seg_name] = {}
            for m_name, m_rep in models_map.items():
                seg_out[seg_name][m_name] = {
                    "model_name": m_rep.model_name,
                    "n_events": m_rep.n_events,
                    "n_students": m_rep.n_students,
                    "metrics": {k: _est(v) for k, v in m_rep.metrics.items()},
                    "paired_diff_vs_b1": {
                        k: _est(v) for k, v in m_rep.paired_diff_vs_b1.items()
                    },
                }

        return {
            "dataset_name": self.dataset_name,
            "split_mode": self.split_mode,
            "seed": self.seed,
            "n_folds": self.n_folds,
            "temporal_frac": self.temporal_frac,
            "n_bootstrap": self.n_bootstrap,
            "sufficiency": asdict(self.sufficiency),
            "segments": seg_out,
            "fitted_m1_params": self.fitted_m1_params,
            "fold_sizes": [len(f) for f in self.folds],
        }


def check_data_sufficiency(
    students: Dict[str, List[AnswerObs]],
    min_students: int = MIN_SUFFICIENT_STUDENTS,
    min_events: int = MIN_SUFFICIENT_EVENTS,
) -> DataSufficiencyStatus:
    """Check whether dataset meets minimum student and event counts."""
    n_students = len(students)
    n_events = sum(len(v) for v in students.values())
    ok = n_students >= min_students and n_events >= min_events
    warning = None
    if not ok:
        warning = (
            f"WARNING: INSUFFICIENT DATA FOR MEANINGFUL EVALUATION "
            f"(found {n_students} students, {n_events} events; "
            f"require >= {min_students} students and >= {min_events} events). "
            f"Metrics and confidence intervals are unreliable."
        )
    return DataSufficiencyStatus(
        is_sufficient=ok,
        n_students=n_students,
        n_events=n_events,
        min_students=min_students,
        min_events=min_events,
        warning=warning,
    )


def sort_student_events(events: Sequence[AnswerObs]) -> List[AnswerObs]:
    """Chronologically sort observations for a single student, preserving tie order."""
    return [
        obs
        for _, obs in sorted(enumerate(events), key=lambda pair: (pair[1].t, pair[0]))
    ]


def make_student_folds(
    student_ids: Sequence[str],
    n_folds: int = 5,
    seed: int = 42,
) -> List[List[str]]:
    """Partition student IDs into ``n_folds`` strictly disjoint deterministic folds."""
    if n_folds < 2:
        raise ValueError(f"n_folds must be >= 2, got {n_folds}")
    unique_ids = sorted(set(student_ids))
    if len(unique_ids) < n_folds:
        raise ValueError(
            f"Need at least n_folds={n_folds} distinct students, got {len(unique_ids)}"
        )
    rng = random.Random(seed)
    shuffled = list(unique_ids)
    rng.shuffle(shuffled)
    folds: List[List[str]] = [[] for _ in range(n_folds)]
    for idx, sid in enumerate(shuffled):
        folds[idx % n_folds].append(sid)
    return folds


def default_model_factories(seed: int = 42) -> List[Tuple[str, Callable[[], Predictor]]]:
    """Return ordered list of (model_key, factory) for B0, B1, B2, and M1."""
    return [
        ("B0_global_mean", lambda: GlobalMeanPredictor()),
        ("B1_padam_current", lambda: CurrentPadamPredictor()),
        ("B2_ema", lambda: EmaPredictor()),
        ("M1_bkt_forget", lambda s=seed: BktForgetPredictor(seed=s)),
    ]


def _percentile(sorted_vals: List[float], q: float) -> float:
    if not sorted_vals:
        return float("nan")
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = q * float(len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    frac = pos - float(lo)
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _safe_float(val: float) -> Optional[float]:
    if math.isnan(val) or math.isinf(val):
        return None
    return val


def _precompute_student_stats(
    ys: List[int],
    ps: List[float],
    eps: float = 1e-15,
    n_bins: int = 10,
) -> Dict[str, Any]:
    """Precompute per-student sufficient statistics for fast bootstrap resampling."""
    hi = 1.0 - eps
    sum_ll = 0.0
    sum_brier = 0.0
    sum_acc = 0
    bin_counts = [0] * n_bins
    bin_sum_y = [0.0] * n_bins
    bin_sum_p = [0.0] * n_bins
    pairs: List[Tuple[float, int]] = []

    for y, p in zip(ys, ps):
        pc = eps if p < eps else (hi if p > hi else p)
        sum_ll -= math.log(pc) if y == 1 else math.log(1.0 - pc)
        diff = p - float(y)
        sum_brier += diff * diff
        if (1 if p >= 0.5 else 0) == y:
            sum_acc += 1
        p_clip = 0.0 if p < 0.0 else (1.0 if p > 1.0 else p)
        b_idx = min(n_bins - 1, int(p_clip * n_bins))
        bin_counts[b_idx] += 1
        bin_sum_y[b_idx] += float(y)
        bin_sum_p[b_idx] += p_clip
        pairs.append((p, y))

    return {
        "n": len(ys),
        "sum_ll": sum_ll,
        "sum_brier": sum_brier,
        "sum_acc": sum_acc,
        "bin_counts": bin_counts,
        "bin_sum_y": bin_sum_y,
        "bin_sum_p": bin_sum_p,
        "pairs": pairs,
    }


def _auc_from_pairs(all_pairs: List[Tuple[float, int]]) -> float:
    n = len(all_pairs)
    if n == 0:
        return float("nan")
    n_pos = sum(item[1] for item in all_pairs)
    n_neg = n - n_pos
    if n_pos == 0 or n_neg == 0:
        return float("nan")
    all_pairs.sort(key=lambda item: item[0])
    rank_sum_pos = 0.0
    i = 0
    while i < n:
        j = i + 1
        p_val = all_pairs[i][0]
        while j < n and all_pairs[j][0] == p_val:
            j += 1
        avg_rank = 0.5 * float(i + 1 + j)
        pos_in_tie = sum(all_pairs[k][1] for k in range(i, j))
        rank_sum_pos += float(pos_in_tie) * avg_rank
        i = j
    u_stat = rank_sum_pos - float(n_pos * (n_pos + 1)) / 2.0
    return u_stat / float(n_pos * n_neg)


def _metrics_from_student_stats(
    stats_list: List[Dict[str, Any]],
    n_bins: int = 10,
) -> Dict[str, float]:
    total_n = 0
    sum_ll = 0.0
    sum_brier = 0.0
    sum_acc = 0
    bin_counts = [0] * n_bins
    bin_sum_y = [0.0] * n_bins
    bin_sum_p = [0.0] * n_bins
    all_pairs: List[Tuple[float, int]] = []

    for st in stats_list:
        total_n += st["n"]
        sum_ll += st["sum_ll"]
        sum_brier += st["sum_brier"]
        sum_acc += st["sum_acc"]
        for b in range(n_bins):
            bin_counts[b] += st["bin_counts"][b]
            bin_sum_y[b] += st["bin_sum_y"][b]
            bin_sum_p[b] += st["bin_sum_p"][b]
        all_pairs.extend(st["pairs"])

    if total_n == 0:
        return {k: float("nan") for k in METRIC_NAMES}

    ece_val = 0.0
    for b in range(n_bins):
        c = bin_counts[b]
        if c > 0:
            ece_val += (float(c) / float(total_n)) * abs(
                (bin_sum_y[b] / float(c)) - (bin_sum_p[b] / float(c))
            )

    return {
        "log_loss": sum_ll / float(total_n),
        "auc": _auc_from_pairs(all_pairs),
        "brier": sum_brier / float(total_n),
        "ece": ece_val,
        "accuracy": float(sum_acc) / float(total_n),
    }


def _evaluate_segment_with_bootstrap(
    model_names: Sequence[str],
    per_student_records: Dict[str, Dict[str, Tuple[List[int], List[float]]]],
    n_bootstrap: int,
    seed: int,
) -> Dict[str, ModelSegmentReport]:
    """Compute point estimates and student-level paired bootstrap 95% CIs for one segment."""
    # Common set of students present in this segment (identical across all models)
    first_model = model_names[0]
    segment_students = sorted(per_student_records[first_model].keys())
    n_students = len(segment_students)

    if n_students == 0:
        return {
            m: ModelSegmentReport(
                model_name=m,
                n_events=0,
                n_students=0,
                metrics={k: MetricEstimate(None, None, None) for k in METRIC_NAMES},
                paired_diff_vs_b1={
                    "log_loss": MetricEstimate(None, None, None),
                    "auc": MetricEstimate(None, None, None),
                },
            )
            for m in model_names
        }

    # Precompute point estimates directly via metrics.py + per-student stats for bootstrap
    point_metrics: Dict[str, Dict[str, float]] = {}
    student_stats: Dict[str, List[Dict[str, Any]]] = {}
    total_events_seg = 0

    for m in model_names:
        all_y: List[int] = []
        all_p: List[float] = []
        st_list: List[Dict[str, Any]] = []
        for sid in segment_students:
            ys, ps = per_student_records[m][sid]
            all_y.extend(ys)
            all_p.extend(ps)
            st_list.append(_precompute_student_stats(ys, ps))
        total_events_seg = len(all_y)
        point_metrics[m] = compute_metrics(all_y, all_p)
        student_stats[m] = st_list

    # Bootstrap replicates resampling students (paired across all models)
    boot_samples: Dict[str, Dict[str, List[float]]] = {
        m: {k: [] for k in METRIC_NAMES} for m in model_names
    }
    paired_ll_diffs: Dict[str, List[float]] = {m: [] for m in model_names}
    paired_auc_diffs: Dict[str, List[float]] = {m: [] for m in model_names}

    has_b1 = BASELINE_KEY in point_metrics
    rng = random.Random(seed)

    for _ in range(max(0, n_bootstrap)):
        sampled_indices = [rng.randrange(n_students) for _ in range(n_students)]
        rep_metrics: Dict[str, Dict[str, float]] = {}
        for m in model_names:
            st_list = student_stats[m]
            picked = [st_list[idx] for idx in sampled_indices]
            res = _metrics_from_student_stats(picked)
            rep_metrics[m] = res
            for k in METRIC_NAMES:
                val = res[k]
                if not math.isnan(val):
                    boot_samples[m][k].append(val)

        if has_b1:
            b1_ll = rep_metrics[BASELINE_KEY]["log_loss"]
            b1_auc = rep_metrics[BASELINE_KEY]["auc"]
            for m in model_names:
                m_ll = rep_metrics[m]["log_loss"]
                if not math.isnan(m_ll) and not math.isnan(b1_ll):
                    paired_ll_diffs[m].append(m_ll - b1_ll)
                m_auc = rep_metrics[m]["auc"]
                if not math.isnan(m_auc) and not math.isnan(b1_auc):
                    paired_auc_diffs[m].append(m_auc - b1_auc)

    reports: Dict[str, ModelSegmentReport] = {}
    for m in model_names:
        m_estimates: Dict[str, MetricEstimate] = {}
        for k in METRIC_NAMES:
            pt = _safe_float(point_metrics[m][k])
            vals = sorted(boot_samples[m][k])
            if vals:
                lo = _percentile(vals, 0.025)
                hi = _percentile(vals, 0.975)
            else:
                lo, hi = pt, pt
            m_estimates[k] = MetricEstimate(value=pt, ci_low=lo, ci_high=hi)

        paired: Dict[str, MetricEstimate] = {}
        if has_b1:
            for diff_key, diff_list in (
                ("log_loss", paired_ll_diffs[m]),
                ("auc", paired_auc_diffs[m]),
            ):
                if m == BASELINE_KEY:
                    paired[diff_key] = MetricEstimate(0.0, 0.0, 0.0)
                else:
                    pt_m = point_metrics[m][diff_key]
                    pt_b1 = point_metrics[BASELINE_KEY][diff_key]
                    pt_diff = (
                        _safe_float(pt_m - pt_b1)
                        if not (math.isnan(pt_m) or math.isnan(pt_b1))
                        else None
                    )
                    s_diffs = sorted(diff_list)
                    if s_diffs:
                        lo = _percentile(s_diffs, 0.025)
                        hi = _percentile(s_diffs, 0.975)
                    else:
                        lo, hi = pt_diff, pt_diff
                    paired[diff_key] = MetricEstimate(value=pt_diff, ci_low=lo, ci_high=hi)

        reports[m] = ModelSegmentReport(
            model_name=m,
            n_events=total_events_seg,
            n_students=n_students,
            metrics=m_estimates,
            paired_diff_vs_b1=paired,
        )

    return reports


def run_replay(
    students: Dict[str, List[AnswerObs]],
    *,
    dataset_name: str = "dataset",
    model_factories: Optional[Sequence[Tuple[str, Callable[[], Predictor]]]] = None,
    n_folds: int = 5,
    temporal_frac: Optional[float] = None,
    n_bootstrap: int = 1000,
    seed: int = 42,
) -> ReplayReport:
    """Run leakage-free prequential replay evaluation across all models."""
    if not students:
        raise ValueError("Cannot run replay on empty students dictionary.")

    # Normalize & chronologically sort each student's observations
    sorted_students: Dict[str, List[AnswerObs]] = {
        sid: sort_student_events(events)
        for sid, events in sorted(students.items())
        if events
    }
    if not sorted_students:
        raise ValueError("No non-empty student sequences provided.")

    sufficiency = check_data_sufficiency(sorted_students)
    factories = list(model_factories or default_model_factories(seed=seed))
    model_names = [name for name, _ in factories]

    # Segment -> model_name -> student_id -> (y_list, p_list)
    seg_records: Dict[str, Dict[str, Dict[str, Tuple[List[int], List[float]]]]] = {
        "overall": {m: {} for m in model_names},
        "cold": {m: {} for m in model_names},
        "warm": {m: {} for m in model_names},
    }
    fitted_m1_params: List[Dict[str, Any]] = []
    folds: List[List[str]] = []

    def _record_prediction(
        model_name: str,
        sid: str,
        y: int,
        p: float,
        is_cold: bool,
    ) -> None:
        for seg in ("overall", "cold" if is_cold else "warm"):
            stu_map = seg_records[seg][model_name]
            if sid not in stu_map:
                stu_map[sid] = ([], [])
            stu_map[sid][0].append(y)
            stu_map[sid][1].append(p)

    if temporal_frac is not None:
        if not (0.0 < temporal_frac < 1.0):
            raise ValueError(f"temporal_frac must be in (0, 1), got {temporal_frac}")
        split_mode = "temporal"

        # Flatten all events chronologically with deterministic tie-breaker
        flat: List[Tuple[float, str, int, AnswerObs]] = []
        for sid, events in sorted_students.items():
            for idx, obs in enumerate(events):
                flat.append((obs.t, sid, idx, obs))
        flat.sort(key=lambda item: (item[0], item[1], item[2]))

        if len(flat) < 2:
            raise ValueError("Need at least 2 events for temporal split.")
        cut_idx = max(1, min(len(flat) - 1, int(round(len(flat) * temporal_frac))))
        t_cut = flat[cut_idx - 1][0]

        # Prefer clean timestamp cutoff when it produces non-empty train and eval sets
        train_keys: set[Tuple[str, int]] = set()
        if flat[0][0] <= t_cut < flat[-1][0]:
            for t_val, sid, idx, _ in flat:
                if t_val <= t_cut:
                    train_keys.add((sid, idx))
        else:
            for _, sid, idx, _ in flat[:cut_idx]:
                train_keys.add((sid, idx))

        train_students: Dict[str, List[AnswerObs]] = defaultdict(list)
        for sid, events in sorted_students.items():
            for idx, obs in enumerate(events):
                if (sid, idx) in train_keys:
                    train_students[sid].append(obs)

        for model_name, make_model in factories:
            model = make_model()
            model.fit(dict(train_students))
            if isinstance(model, BktForgetPredictor):
                fitted_m1_params.append({"split": "temporal", **model.get_params()})

            for sid, events in sorted_students.items():
                state = model.new_state()
                seen_concepts: set[str] = set()
                for idx, obs in enumerate(events):
                    is_cold = obs.concept not in seen_concepts
                    if (sid, idx) in train_keys:
                        state = model.update(state, obs)
                        seen_concepts.add(obs.concept)
                    else:
                        p = model.predict(state, obs.concept, obs.t)
                        y = 1 if obs.correct else 0
                        _record_prediction(model_name, sid, y, p, is_cold)
                        state = model.update(state, obs)
                        seen_concepts.add(obs.concept)
    else:
        split_mode = "student_kfold"
        if len(sorted_students) < 2:
            raise ValueError("Need at least 2 students for student-level cross-validation.")
        effective_k = min(n_folds, len(sorted_students))
        folds = make_student_folds(list(sorted_students.keys()), n_folds=effective_k, seed=seed)

        for fold_idx, test_sids in enumerate(folds):
            test_set = set(test_sids)
            train_students = {
                sid: evs for sid, evs in sorted_students.items() if sid not in test_set
            }
            test_students = {sid: sorted_students[sid] for sid in test_sids}

            for model_name, make_model in factories:
                model = make_model()
                model.fit(train_students)
                if isinstance(model, BktForgetPredictor):
                    fitted_m1_params.append({"fold": fold_idx, **model.get_params()})

                for sid, events in test_students.items():
                    state = model.new_state()
                    seen_concepts: set[str] = set()
                    for obs in events:
                        is_cold = obs.concept not in seen_concepts
                        p = model.predict(state, obs.concept, obs.t)
                        y = 1 if obs.correct else 0
                        _record_prediction(model_name, sid, y, p, is_cold)
                        state = model.update(state, obs)
                        seen_concepts.add(obs.concept)

    segments: Dict[str, Dict[str, ModelSegmentReport]] = {}
    for seg_idx, seg_name in enumerate(("overall", "cold", "warm")):
        segments[seg_name] = _evaluate_segment_with_bootstrap(
            model_names=model_names,
            per_student_records=seg_records[seg_name],
            n_bootstrap=n_bootstrap,
            seed=seed + 1000 * (seg_idx + 1),
        )

    return ReplayReport(
        dataset_name=dataset_name,
        split_mode=split_mode,
        seed=seed,
        n_folds=len(folds) if folds else 1,
        temporal_frac=temporal_frac,
        n_bootstrap=n_bootstrap,
        sufficiency=sufficiency,
        segments=segments,
        fitted_m1_params=fitted_m1_params,
        folds=folds,
    )


def _fmt_est(est: MetricEstimate, signed: bool = False) -> str:
    if est.value is None:
        return "N/A"
    fmt = "{:+.4f}" if signed else "{:.4f}"
    val_s = fmt.format(est.value)
    if est.ci_low is None or est.ci_high is None:
        return val_s
    return f"{val_s} [{fmt.format(est.ci_low)}, {fmt.format(est.ci_high)}]"


def format_markdown_report(report: ReplayReport) -> str:
    """Render a ReplayReport as human-readable Markdown tables."""
    lines: List[str] = []
    lines.append(f"# Offline Learner Replay Report: `{report.dataset_name}`")
    lines.append("")
    split_desc = (
        f"Temporal (train earliest {report.temporal_frac:.0%})"
        if report.temporal_frac is not None
        else f"Student {report.n_folds}-fold CV"
    )
    lines.append(
        f"- **Split**: {split_desc} | **Seed**: `{report.seed}` | "
        f"**Bootstrap**: `{report.n_bootstrap}` student resamples (95% CI)"
    )
    lines.append(
        f"- **Dataset size**: `{report.sufficiency.n_students}` students, "
        f"`{report.sufficiency.n_events}` events"
    )
    if not report.sufficiency.is_sufficient and report.sufficiency.warning:
        lines.append("")
        lines.append(f"> **WARNING**: {report.sufficiency.warning}")

    for seg_name, title in (
        ("overall", "Overall"),
        ("cold", "Cold-Start (First Attempt on Concept)"),
        ("warm", "Warm (2nd+ Attempt on Concept)"),
    ):
        seg_map = report.segments.get(seg_name, {})
        lines.append("")
        lines.append(f"## {title}")
        if not seg_map:
            lines.append("_No events in this segment._")
            continue
        any_rep = next(iter(seg_map.values()))
        lines.append(
            f"_Evaluated events: {any_rep.n_events} across {any_rep.n_students} students._"
        )
        lines.append("")
        lines.append(
            "| Model | Log-Loss (95% CI) | AUC (95% CI) | Brier (95% CI) | ECE (95% CI) | Acc@0.5 (95% CI) | ΔLog-Loss vs B1 | ΔAUC vs B1 |"
        )
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
        for m_name, rep in seg_map.items():
            ll_s = _fmt_est(rep.metrics["log_loss"])
            auc_s = _fmt_est(rep.metrics["auc"])
            br_s = _fmt_est(rep.metrics["brier"])
            ece_s = _fmt_est(rep.metrics["ece"])
            acc_s = _fmt_est(rep.metrics["accuracy"])
            dll_s = _fmt_est(rep.paired_diff_vs_b1["log_loss"], signed=True) if "log_loss" in rep.paired_diff_vs_b1 else "N/A"
            dauc_s = _fmt_est(rep.paired_diff_vs_b1["auc"], signed=True) if "auc" in rep.paired_diff_vs_b1 else "N/A"
            lines.append(
                f"| `{m_name}` | {ll_s} | {auc_s} | {br_s} | {ece_s} | {acc_s} | {dll_s} | {dauc_s} |"
            )

    if report.fitted_m1_params:
        lines.append("")
        lines.append("## Fitted M1 Parameters")
        lines.append("")
        param_keys = ("p_init", "p_learn", "s", "g", "w_h", "S0", "a", "f")
        split_col = "fold" if "fold" in report.fitted_m1_params[0] else "split"
        lines.append("| Split | " + " | ".join(param_keys) + " |")
        lines.append("|---|" + "|".join(["---:"] * len(param_keys)) + "|")
        for row in report.fitted_m1_params:
            vals = " | ".join(f"{float(row[k]):.4f}" for k in param_keys)
            lines.append(f"| {row[split_col]} | {vals} |")

    lines.append("")
    return "\n".join(lines)


def write_replay_outputs(
    report: ReplayReport,
    output_dir: Path,
    stem: Optional[str] = None,
) -> Tuple[Path, Path]:
    """Write Markdown and JSON replay outputs to ``output_dir``."""
    output_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = stem or report.dataset_name.replace(" ", "_").lower()
    md_path = output_dir / f"{safe_stem}.md"
    json_path = output_dir / f"{safe_stem}.json"

    md_path.write_text(format_markdown_report(report), encoding="utf-8")
    json_path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return md_path, json_path
