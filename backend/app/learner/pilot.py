"""Pure-stdlib statistical analysis and simulation helpers for the PADAM pilot kit.

Maintains app/learner pure-library discipline: standard library only (no SQLAlchemy,
no FastAPI, no third-party scientific packages).
"""

from collections import defaultdict
from dataclasses import dataclass
import math
import random
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from app.learner.events import AnswerObs
from app.learner.synthetic import generate_matching_students


@dataclass(frozen=True)
class PilotAnswerRow:
    student_id: str
    subject_id: str
    concept_id: Optional[str]
    concept_key: str
    timestamp: float
    day_key: str
    score: float
    is_correct: bool
    hints_used: int = 0
    confidence: Optional[int] = None
    source: str = "QUIZ"


@dataclass(frozen=True)
class PilotRecItem:
    concept_id: Optional[str]
    concept_key: str


@dataclass(frozen=True)
class PilotRecommendationRow:
    rec_id: str
    student_id: str
    subject_id: str
    generated_at: float
    arm: str
    policy_name: str
    items: Tuple[PilotRecItem, ...]


@dataclass(frozen=True)
class PilotAssignmentRow:
    student_id: str
    experiment: str
    arm: str
    assigned_at: float


@dataclass(frozen=True)
class DelayedTestRow:
    student_id: str
    item_id: str
    correct: float


@dataclass(frozen=True)
class FollowThroughArmSummary:
    arm: str
    n_recommendations: int
    n_concepts_recommended: int
    n_concepts_practised: int
    mean_rate: Optional[float]
    ci_low: Optional[float]
    ci_high: Optional[float]


@dataclass(frozen=True)
class EngagementArmSummary:
    arm: str
    enrolled_students: int
    active_students: int
    total_answers: int
    mean_active_days: Optional[float]
    mean_answers_per_student: Optional[float]
    hint_usage_rate: Optional[float]
    confidence_rating_rate: Optional[float]
    mean_confidence: Optional[float]


@dataclass(frozen=True)
class AttritionArmSummary:
    arm: str
    assigned_n: int
    completed_n: int
    attrition_n: int
    attrition_rate: Optional[float]


@dataclass(frozen=True)
class PrimaryOutcomeResult:
    status: str  # "ok" | "missing_delayed_test" | "insufficient_arms"
    note: str
    treatment_arm: str
    control_arm: str
    attrition: Dict[str, AttritionArmSummary]
    complete_case_diff: Optional[float]
    complete_case_p_value: Optional[float]
    complete_case_ci_low: Optional[float]
    complete_case_ci_high: Optional[float]
    itt_policy: str
    itt_diff: Optional[float]
    itt_p_value: Optional[float]
    itt_ci_low: Optional[float]
    itt_ci_high: Optional[float]
    ancova_adjusted_diff: Optional[float]


@dataclass(frozen=True)
class MdeRow:
    n_per_arm: int
    assumed_sd: float
    mde_absolute: float
    cohens_d: float
    alpha: float
    power: float
    method: str


def _mean(xs: Sequence[float]) -> Optional[float]:
    if not xs:
        return None
    return sum(xs) / float(len(xs))


def bootstrap_mean_ci(
    values: Sequence[float],
    *,
    n_boot: int = 2000,
    alpha: float = 0.05,
    seed: int = 42,
) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """Return (mean, ci_low, ci_high) via nonparametric percentile bootstrap."""
    n = len(values)
    if n == 0:
        return None, None, None
    obs_mean = sum(values) / float(n)
    if n == 1:
        return obs_mean, obs_mean, obs_mean

    rng = random.Random(seed)
    boots: List[float] = []
    for _ in range(max(1, n_boot)):
        total = 0.0
        for _i in range(n):
            total += values[rng.randrange(n)]
        boots.append(total / float(n))
    boots.sort()
    lo_idx = max(0, min(len(boots) - 1, int(math.floor((alpha / 2.0) * len(boots)))))
    hi_idx = max(0, min(len(boots) - 1, int(math.ceil((1.0 - alpha / 2.0) * len(boots))) - 1))
    return obs_mean, boots[lo_idx], boots[hi_idx]


def bootstrap_diff_ci(
    treatment_vals: Sequence[float],
    control_vals: Sequence[float],
    *,
    n_boot: int = 2000,
    alpha: float = 0.05,
    seed: int = 42,
) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """Return (mean(T)-mean(C), ci_low, ci_high) via stratified bootstrap."""
    nt = len(treatment_vals)
    nc = len(control_vals)
    if nt == 0 or nc == 0:
        return None, None, None

    obs_diff = (sum(treatment_vals) / float(nt)) - (sum(control_vals) / float(nc))
    if nt == 1 and nc == 1:
        return obs_diff, obs_diff, obs_diff

    rng = random.Random(seed)
    diffs: List[float] = []
    for _ in range(max(1, n_boot)):
        t_mean = sum(treatment_vals[rng.randrange(nt)] for _i in range(nt)) / float(nt)
        c_mean = sum(control_vals[rng.randrange(nc)] for _i in range(nc)) / float(nc)
        diffs.append(t_mean - c_mean)
    diffs.sort()
    lo_idx = max(0, min(len(diffs) - 1, int(math.floor((alpha / 2.0) * len(diffs)))))
    hi_idx = max(0, min(len(diffs) - 1, int(math.ceil((1.0 - alpha / 2.0) * len(diffs))) - 1))
    return obs_diff, diffs[lo_idx], diffs[hi_idx]


def permutation_test_diff(
    treatment_vals: Sequence[float],
    control_vals: Sequence[float],
    *,
    n_perm: int = 5000,
    seed: int = 42,
) -> Tuple[Optional[float], Optional[float]]:
    """Two-sided permutation test on mean(treatment) - mean(control)."""
    nt = len(treatment_vals)
    nc = len(control_vals)
    if nt == 0 or nc == 0:
        return None, None

    t_list = [float(x) for x in treatment_vals]
    c_list = [float(x) for x in control_vals]
    obs_diff = (sum(t_list) / float(nt)) - (sum(c_list) / float(nc))
    pooled = t_list + c_list
    total_sum = sum(pooled)
    n_tot = nt + nc

    rng = random.Random(seed)
    extreme = 0
    obs_abs = abs(obs_diff)
    eps = 1e-12
    for _ in range(max(1, n_perm)):
        chosen_t = rng.sample(pooled, nt)
        t_sum = sum(chosen_t)
        c_sum = total_sum - t_sum
        diff = (t_sum / float(nt)) - (c_sum / float(nc))
        if abs(diff) >= obs_abs - eps:
            extreme += 1
    p_val = float(extreme + 1) / float(max(1, n_perm) + 1)
    return obs_diff, min(1.0, p_val)


def ancova_adjusted_effect(
    outcomes: Sequence[float],
    treatments: Sequence[int],
    covariates: Sequence[float],
) -> Optional[float]:
    """Fit OLS y ~ b0 + b1*treat + b2*cov_centered in pure stdlib and return b1."""
    n = len(outcomes)
    if n < 4 or len(treatments) != n or len(covariates) != n:
        return None
    if len(set(treatments)) < 2:
        return None

    cov_mean = sum(covariates) / float(n)
    # Build 3x3 normal matrix X^T X and RHS X^T y
    xtx = [[0.0, 0.0, 0.0] for _ in range(3)]
    xty = [0.0, 0.0, 0.0]
    for y, tr, cov in zip(outcomes, treatments, covariates):
        row = (1.0, float(tr), float(cov) - cov_mean)
        for i in range(3):
            xty[i] += row[i] * float(y)
            for j in range(3):
                xtx[i][j] += row[i] * row[j]

    # Solve 3x3 via Gaussian elimination with partial pivoting
    aug = [xtx[i][:] + [xty[i]] for i in range(3)]
    for col in range(3):
        piv = max(range(col, 3), key=lambda r: abs(aug[r][col]))
        if abs(aug[piv][col]) < 1e-12:
            return None
        aug[col], aug[piv] = aug[piv], aug[col]
        denom = aug[col][col]
        for j in range(col, 4):
            aug[col][j] /= denom
        for r in range(3):
            if r != col and abs(aug[r][col]) > 1e-12:
                factor = aug[r][col]
                for j in range(col, 4):
                    aug[r][j] -= factor * aug[col][j]
    return aug[1][3]


def compute_follow_through(
    recommendations: Sequence[PilotRecommendationRow],
    events: Sequence[PilotAnswerRow],
    *,
    window_hours: float = 48.0,
    n_boot: int = 2000,
    seed: int = 42,
) -> Dict[str, FollowThroughArmSummary]:
    """Measure share of recommended concepts practised within `window_hours` per arm.

    Note: Attribution is by matching (student_id, concept_id/concept_key) within
    (generated_at, generated_at + window_hours*3600] and is observational only;
    it cannot by itself establish causal recommendation effect.
    """
    window_sec = max(0.0, float(window_hours)) * 3600.0
    events_by_student: Dict[str, List[PilotAnswerRow]] = defaultdict(list)
    for ev in events:
        events_by_student[ev.student_id].append(ev)

    rates_by_arm: Dict[str, List[float]] = defaultdict(list)
    counts_by_arm: Dict[str, Tuple[int, int]] = defaultdict(lambda: (0, 0))

    for rec in recommendations:
        if not rec.items:
            continue
        stud_evs = events_by_student.get(rec.student_id, [])
        t_start = rec.generated_at
        t_end = t_start + window_sec
        window_evs = [e for e in stud_evs if t_start < e.timestamp <= t_end]
        practised_ids = {e.concept_id for e in window_evs if e.concept_id}
        practised_keys = {e.concept_key.lower() for e in window_evs if e.concept_key}

        matched = 0
        for item in rec.items:
            id_match = bool(item.concept_id and item.concept_id in practised_ids)
            key_match = bool(item.concept_key and item.concept_key.lower() in practised_keys)
            if id_match or key_match:
                matched += 1

        rate = float(matched) / float(len(rec.items))
        rates_by_arm[rec.arm].append(rate)
        prev_rec, prev_mat = counts_by_arm[rec.arm]
        counts_by_arm[rec.arm] = (prev_rec + len(rec.items), prev_mat + matched)

    out: Dict[str, FollowThroughArmSummary] = {}
    for arm, rates in sorted(rates_by_arm.items()):
        mean_r, lo, hi = bootstrap_mean_ci(rates, n_boot=n_boot, seed=seed)
        tot_rec, tot_mat = counts_by_arm[arm]
        out[arm] = FollowThroughArmSummary(
            arm=arm,
            n_recommendations=len(rates),
            n_concepts_recommended=tot_rec,
            n_concepts_practised=tot_mat,
            mean_rate=mean_r,
            ci_low=lo,
            ci_high=hi,
        )
    return out


def compute_engagement_by_arm(
    assignments: Sequence[PilotAssignmentRow],
    events: Sequence[PilotAnswerRow],
) -> Dict[str, EngagementArmSummary]:
    """Compute active days, answers per student, hint use, and confidence rating rate per arm."""
    arm_students: Dict[str, set[str]] = defaultdict(set)
    student_arm: Dict[str, str] = {}
    for a in assignments:
        arm_students[a.arm].add(a.student_id)
        student_arm[a.student_id] = a.arm

    evs_by_student: Dict[str, List[PilotAnswerRow]] = defaultdict(list)
    for ev in events:
        evs_by_student[ev.student_id].append(ev)

    out: Dict[str, EngagementArmSummary] = {}
    for arm, sids in sorted(arm_students.items()):
        enrolled = len(sids)
        active = 0
        total_ans = 0
        active_days_list: List[float] = []
        ans_counts: List[float] = []
        hints_positive = 0
        conf_rated: List[int] = []

        for sid in sorted(sids):
            sevs = evs_by_student.get(sid, [])
            if sevs:
                active += 1
            total_ans += len(sevs)
            ans_counts.append(float(len(sevs)))
            days = {e.day_key for e in sevs if e.day_key}
            active_days_list.append(float(len(days)))
            for e in sevs:
                if e.hints_used > 0:
                    hints_positive += 1
                if e.confidence is not None:
                    conf_rated.append(int(e.confidence))

        out[arm] = EngagementArmSummary(
            arm=arm,
            enrolled_students=enrolled,
            active_students=active,
            total_answers=total_ans,
            mean_active_days=_mean(active_days_list),
            mean_answers_per_student=_mean(ans_counts),
            hint_usage_rate=(float(hints_positive) / float(total_ans)) if total_ans > 0 else None,
            confidence_rating_rate=(float(len(conf_rated)) / float(total_ans)) if total_ans > 0 else None,
            mean_confidence=(sum(conf_rated) / float(len(conf_rated))) if conf_rated else None,
        )
    return out


def analyze_primary_outcome(
    assignments: Sequence[PilotAssignmentRow],
    events: Sequence[PilotAnswerRow],
    delayed_test_rows: Optional[Sequence[DelayedTestRow]],
    *,
    treatment_arm: str = "treatment",
    control_arm: str = "control",
    dropout_itt_score: float = 0.0,
    n_perm: int = 5000,
    n_boot: int = 2000,
    seed: int = 42,
) -> PrimaryOutcomeResult:
    """Analyze held-out delayed test primary outcome with ITT, complete-case, ANCOVA, and attrition."""
    assigned_by_arm: Dict[str, List[str]] = defaultdict(list)
    seen_sids: set[str] = set()
    for a in assignments:
        if a.student_id not in seen_sids:
            seen_sids.add(a.student_id)
            assigned_by_arm[a.arm].append(a.student_id)

    baseline_counts: Dict[str, float] = defaultdict(float)
    for ev in events:
        baseline_counts[ev.student_id] += 1.0

    # Aggregate held-out test score per student
    student_scores: Dict[str, float] = {}
    if delayed_test_rows is not None:
        raw_scores: Dict[str, List[float]] = defaultdict(list)
        for row in delayed_test_rows:
            raw_scores[row.student_id].append(max(0.0, min(1.0, float(row.correct))))
        for sid, vals in raw_scores.items():
            if vals:
                student_scores[sid] = sum(vals) / float(len(vals))

    attrition: Dict[str, AttritionArmSummary] = {}
    for arm, sids in sorted(assigned_by_arm.items()):
        assigned_n = len(sids)
        completed_n = sum(1 for sid in sids if sid in student_scores) if delayed_test_rows is not None else 0
        attrition_n = assigned_n - completed_n
        attrition[arm] = AttritionArmSummary(
            arm=arm,
            assigned_n=assigned_n,
            completed_n=completed_n,
            attrition_n=attrition_n,
            attrition_rate=(float(attrition_n) / float(assigned_n)) if assigned_n > 0 else None,
        )

    if delayed_test_rows is None:
        return PrimaryOutcomeResult(
            status="missing_delayed_test",
            note="Delayed-test CSV was not supplied or missing; primary outcome diff, p-value, CI, and ITT effect cannot be computed.",
            treatment_arm=treatment_arm,
            control_arm=control_arm,
            attrition=attrition,
            complete_case_diff=None,
            complete_case_p_value=None,
            complete_case_ci_low=None,
            complete_case_ci_high=None,
            itt_policy="zero_score_for_missing_dropouts",
            itt_diff=None,
            itt_p_value=None,
            itt_ci_low=None,
            itt_ci_high=None,
            ancova_adjusted_diff=None,
        )

    t_sids = assigned_by_arm.get(treatment_arm, [])
    c_sids = assigned_by_arm.get(control_arm, [])
    if not t_sids or not c_sids:
        return PrimaryOutcomeResult(
            status="insufficient_arms",
            note=f"Need non-empty '{treatment_arm}' and '{control_arm}' arms in assignments.",
            treatment_arm=treatment_arm,
            control_arm=control_arm,
            attrition=attrition,
            complete_case_diff=None,
            complete_case_p_value=None,
            complete_case_ci_low=None,
            complete_case_ci_high=None,
            itt_policy="zero_score_for_missing_dropouts",
            itt_diff=None,
            itt_p_value=None,
            itt_ci_low=None,
            itt_ci_high=None,
            ancova_adjusted_diff=None,
        )

    cc_t = [student_scores[s] for s in t_sids if s in student_scores]
    cc_c = [student_scores[s] for s in c_sids if s in student_scores]
    cc_diff, cc_p = permutation_test_diff(cc_t, cc_c, n_perm=n_perm, seed=seed)
    _, cc_lo, cc_hi = bootstrap_diff_ci(cc_t, cc_c, n_boot=n_boot, seed=seed)

    # Strict ITT across ALL assigned students (missing dropouts scored dropout_itt_score)
    itt_t = [student_scores.get(s, float(dropout_itt_score)) for s in t_sids]
    itt_c = [student_scores.get(s, float(dropout_itt_score)) for s in c_sids]
    itt_diff, itt_p = permutation_test_diff(itt_t, itt_c, n_perm=n_perm, seed=seed)
    _, itt_lo, itt_hi = bootstrap_diff_ci(itt_t, itt_c, n_boot=n_boot, seed=seed)

    # Secondary ANCOVA adjusted by baseline event count across complete cases
    ancova_y: List[float] = []
    ancova_tr: List[int] = []
    ancova_cov: List[float] = []
    for s in t_sids:
        if s in student_scores:
            ancova_y.append(student_scores[s])
            ancova_tr.append(1)
            ancova_cov.append(baseline_counts.get(s, 0.0))
    for s in c_sids:
        if s in student_scores:
            ancova_y.append(student_scores[s])
            ancova_tr.append(0)
            ancova_cov.append(baseline_counts.get(s, 0.0))
    adj_diff = ancova_adjusted_effect(ancova_y, ancova_tr, ancova_cov)

    return PrimaryOutcomeResult(
        status="ok",
        note="Computed complete-case, conservative-ITT (missing dropouts=0.0), and baseline-event ANCOVA.",
        treatment_arm=treatment_arm,
        control_arm=control_arm,
        attrition=attrition,
        complete_case_diff=cc_diff,
        complete_case_p_value=cc_p,
        complete_case_ci_low=cc_lo,
        complete_case_ci_high=cc_hi,
        itt_policy="zero_score_for_missing_dropouts",
        itt_diff=itt_diff,
        itt_p_value=itt_p,
        itt_ci_low=itt_lo,
        itt_ci_high=itt_hi,
        ancova_adjusted_diff=adj_diff,
    )


def compute_mde(
    n_per_arm: int,
    assumed_sd: float,
    *,
    alpha: float = 0.05,
    power: float = 0.80,
) -> MdeRow:
    """Two-sample normal approximation MDE at two-sided alpha=0.05 and 80% power."""
    if n_per_arm <= 0 or assumed_sd <= 0.0:
        raise ValueError("n_per_arm and assumed_sd must be positive")
    if abs(alpha - 0.05) > 1e-9 or abs(power - 0.80) > 1e-9:
        raise ValueError("compute_mde uses fixed standard constants for alpha=0.05 (two-sided), power=0.80")
    z_sum = 1.959963984540054 + 0.8416212335729143
    mde_abs = z_sum * float(assumed_sd) * math.sqrt(2.0 / float(n_per_arm))
    d = mde_abs / float(assumed_sd)
    return MdeRow(
        n_per_arm=n_per_arm,
        assumed_sd=float(assumed_sd),
        mde_absolute=mde_abs,
        cohens_d=d,
        alpha=alpha,
        power=power,
        method="two_sample_normal_approximation",
    )


def mde_table(
    n_values: Sequence[int] = (10, 20, 40),
    sd_values: Sequence[float] = (0.12, 0.18, 0.25),
) -> List[MdeRow]:
    """Generate MDE table across sample sizes per arm and assumed outcome SDs."""
    return [compute_mde(n, sd) for n in n_values for sd in sd_values]


def simulate_pilot(
    *,
    n_per_arm: int = 30,
    true_arm_effect: float = 0.12,
    dropout_rate: float = 0.0,
    seed: int = 101,
) -> Tuple[
    List[PilotAssignmentRow],
    List[PilotAnswerRow],
    List[PilotRecommendationRow],
    List[DelayedTestRow],
]:
    """Generate a clearly synthetic SIMULATED pilot built from generate_matching_students."""
    rng = random.Random(seed)
    n_total = max(2, n_per_arm * 2)
    histories = generate_matching_students(
        n_students=n_total,
        n_concepts=6,
        events_per_student=25,
        seed=seed,
    )
    student_ids = sorted(histories.keys())

    assignments: List[PilotAssignmentRow] = []
    events: List[PilotAnswerRow] = []
    recs: List[PilotRecommendationRow] = []
    delayed: List[DelayedTestRow] = []

    for idx, sid in enumerate(student_ids):
        arm = "treatment" if idx < n_per_arm else "control"
        obs_list: List[AnswerObs] = histories[sid]
        t0 = obs_list[0].t - 3600.0 if obs_list else 1700000000.0
        assignments.append(
            PilotAssignmentRow(
                student_id=sid,
                experiment="adaptive_study_plan_v1",
                arm=arm,
                assigned_at=t0,
            )
        )

        # Simulated recommendations + optional follow-through
        rec_t = obs_list[min(4, len(obs_list) - 1)].t - 100.0
        rec_concept = obs_list[min(5, len(obs_list) - 1)].concept
        recs.append(
            PilotRecommendationRow(
                rec_id=f"sim_rec_{idx:03d}",
                student_id=sid,
                subject_id="sim_subj_01",
                generated_at=rec_t,
                arm=arm,
                policy_name="scheduler" if arm == "treatment" else "fallback",
                items=(PilotRecItem(concept_id=None, concept_key=rec_concept),),
            )
        )

        # Ensure treatment follows recommended concept slightly more often in positive-effect simulation
        follow_prob = 0.75 if (arm == "treatment" and true_arm_effect > 0.0) else 0.45
        if rng.random() < follow_prob:
            events.append(
                PilotAnswerRow(
                    student_id=sid,
                    subject_id="sim_subj_01",
                    concept_id=None,
                    concept_key=rec_concept,
                    timestamp=rec_t + 7200.0,
                    day_key="day_sim_follow",
                    score=1.0,
                    is_correct=True,
                    hints_used=0,
                    confidence=4,
                    source="EXAM_PRACTICE",
                )
            )

        for o in obs_list:
            day_idx = int((o.t - t0) // 86400.0)
            events.append(
                PilotAnswerRow(
                    student_id=sid,
                    subject_id="sim_subj_01",
                    concept_id=None,
                    concept_key=o.concept,
                    timestamp=o.t,
                    day_key=f"day_{day_idx:02d}",
                    score=o.score,
                    is_correct=o.correct,
                    hints_used=o.hints_used,
                    confidence=4 if o.correct else 2,
                    source=o.source,
                )
            )

        if rng.random() < dropout_rate:
            continue

        # Held-out 10-item delayed test outcome centered on 0.55 + true_arm_effect*(arm=='treatment')
        base_prob = 0.55 + (float(true_arm_effect) if arm == "treatment" else 0.0)
        p_item = max(0.05, min(0.95, base_prob + rng.gauss(0.0, 0.06)))
        for item_i in range(10):
            corr = 1.0 if rng.random() < p_item else 0.0
            delayed.append(
                DelayedTestRow(student_id=sid, item_id=f"heldout_{item_i:02d}", correct=corr)
            )

    return assignments, events, recs, delayed


def run_null_fpr_benchmark(
    *,
    n_trials: int = 200,
    n_per_arm: int = 25,
    n_perm: int = 400,
    alpha: float = 0.05,
    base_seed: int = 7000,
) -> float:
    """Measure empirical two-sided false-positive rate under true_arm_effect=0.0."""
    rejections = 0
    for i in range(max(1, n_trials)):
        assn, evs, _recs, delayed = simulate_pilot(
            n_per_arm=n_per_arm,
            true_arm_effect=0.0,
            seed=base_seed + i,
        )
        res = analyze_primary_outcome(
            assn,
            evs,
            delayed,
            n_perm=n_perm,
            n_boot=200,
            seed=base_seed + i,
        )
        if res.complete_case_p_value is not None and res.complete_case_p_value < alpha:
            rejections += 1
    return float(rejections) / float(max(1, n_trials))
