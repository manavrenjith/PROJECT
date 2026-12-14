"""Pure-Python exam-aware greedy study scheduler built on M1."""

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from app.learner.models.bkt_forget import (
    DEFAULT_PARAMS,
    DEFAULT_S_MIN,
    SECONDS_PER_DAY,
    BktForgetParams,
    m1_branch_split,
    m1_predict_entry,
)

ConceptState = Optional[Tuple[float, float, float]]

DEFAULT_HORIZON_DAYS: float = 21.0
DEFAULT_MAX_ITEMS_PER_CONCEPT: int = 2
DEFAULT_MIN_VALUE_DENSITY: float = 1e-6


@dataclass(frozen=True)
class ConceptInfo:
    """Target concept metadata and expected exam marks per paper."""

    concept_id: str
    module: Optional[str]
    weight: float

    def __post_init__(self) -> None:
        if self.weight < 0.0:
            raise ValueError(f"Concept weight must be >= 0, got {self.weight}")


@dataclass(frozen=True)
class ActivityType:
    """Configurable practice activity template with duration and question count (k <= 4)."""

    name: str
    minutes: float
    n_questions: int

    def __post_init__(self) -> None:
        if self.minutes <= 0.0:
            raise ValueError(f"Activity minutes must be > 0, got {self.minutes}")
        if not (1 <= self.n_questions <= 4):
            raise ValueError(
                f"Activity n_questions must be in [1, 4] for exact branch enumeration, got {self.n_questions}"
            )


DEFAULT_ACTIVITY_CATALOGUE: Tuple[ActivityType, ...] = (
    ActivityType(name="QUICK_REVIEW_2", minutes=4.0, n_questions=2),
    ActivityType(name="QUIZ_3", minutes=6.0, n_questions=3),
    ActivityType(name="QUIZ_4", minutes=8.0, n_questions=4),
)


@dataclass(frozen=True)
class PlannedItem:
    """Single scheduled practice item with full explanation fields for UI rendering."""

    concept_id: str
    module: Optional[str]
    activity_name: str
    minutes: float
    n_questions: int
    expected_marks_gained: float
    value_density: float
    p_exam_before: float
    p_exam_after: float
    predicted_recall_now: float
    days_since_last_practice: Optional[float]
    weight: float


@dataclass(frozen=True)
class DayPlan:
    """Output of a single day's greedy exam-aware scheduling run."""

    items: Tuple[PlannedItem, ...]
    minutes_used: float
    minutes_remaining: float
    total_expected_marks_gained: float
    assumed_exam_date: bool
    used_fallback_weights: bool
    reason: Optional[str] = None


@dataclass(frozen=True)
class HorizonPlan:
    """Multi-day study plan rolled forward with expected post-activity states."""

    days: Tuple[DayPlan, ...]
    total_minutes_used: float
    total_expected_marks_gained: float
    assumed_exam_date: bool
    used_fallback_weights: bool
    final_states: Dict[str, Tuple[float, float, float]]


def p_exam(
    state: ConceptState,
    t_now: float,
    t_exam: float,
    *,
    params: BktForgetParams = DEFAULT_PARAMS,
    s_min: float = DEFAULT_S_MIN,
) -> float:
    """Predicted probability of answering correctly on exam day with no further practice."""
    _ = t_now  # M1 prediction depends on elapsed time since t_last (or prior if unseen)
    return m1_predict_entry(state, t_exam, params, s_min)


def exact_activity_branches(
    state: ConceptState,
    activity: ActivityType,
    t_now: float,
    *,
    params: BktForgetParams = DEFAULT_PARAMS,
    s_min: float = DEFAULT_S_MIN,
) -> List[Tuple[float, Tuple[float, float, float]]]:
    """Enumerate all 2^k outcome branches for an activity (planned practice uses hints_used=0)."""
    k = activity.n_questions
    dt_q_sec = (activity.minutes * 60.0) / float(k)

    branches: List[Tuple[float, ConceptState]] = [(1.0, state)]
    for j in range(k):
        t_j = float(t_now) + float(j + 1) * dt_q_sec
        next_branches: List[Tuple[float, ConceptState]] = []
        for prob, st in branches:
            p_j, st_1, st_0 = m1_branch_split(st, t_j, params, s_min)
            next_branches.append((prob * p_j, st_1))
            next_branches.append((prob * (1.0 - p_j), st_0))
        branches = next_branches

    return branches  # type: ignore[return-value]


def expected_after_and_collapsed_state(
    state: ConceptState,
    activity: ActivityType,
    t_now: float,
    t_exam: float,
    *,
    params: BktForgetParams = DEFAULT_PARAMS,
    s_min: float = DEFAULT_S_MIN,
) -> Tuple[float, Tuple[float, float, float]]:
    """Compute exact expected exam recall after ``activity`` plus collapsed mean (m, S, t_end)."""
    branches = exact_activity_branches(state, activity, t_now, params=params, s_min=s_min)
    exp_p = 0.0
    mean_m = 0.0
    mean_s = 0.0
    t_end = float(t_now) + activity.minutes * 60.0

    for prob, st in branches:
        exp_p += prob * m1_predict_entry(st, t_exam, params, s_min)
        mean_m += prob * st[0]
        mean_s += prob * st[1]

    return exp_p, (mean_m, mean_s, t_end)


def expected_after(
    state: ConceptState,
    activity: ActivityType,
    t_now: float,
    t_exam: float,
    *,
    params: BktForgetParams = DEFAULT_PARAMS,
    s_min: float = DEFAULT_S_MIN,
) -> float:
    """Expected exam-day recall probability after completing ``activity`` (hints_used=0)."""
    exp_p, _ = expected_after_and_collapsed_state(
        state, activity, t_now, t_exam, params=params, s_min=s_min
    )
    return exp_p


def plan_day(
    states: Dict[str, Tuple[float, float, float]],
    concepts: Sequence[ConceptInfo],
    activities: Optional[Sequence[ActivityType]] = None,
    t_now: float = 0.0,
    t_exam: Optional[float] = None,
    minutes_budget: float = 45.0,
    *,
    params: Optional[BktForgetParams] = None,
    s_min: float = DEFAULT_S_MIN,
    max_items_per_concept: int = DEFAULT_MAX_ITEMS_PER_CONCEPT,
    min_value_density: float = DEFAULT_MIN_VALUE_DENSITY,
    default_horizon_days: float = DEFAULT_HORIZON_DAYS,
    out_states: Optional[Dict[str, Tuple[float, float, float]]] = None,
) -> DayPlan:
    """Greedily schedule practice items maximizing expected exam marks per minute."""
    cfg_params = params or DEFAULT_PARAMS
    act_list = tuple(activities) if activities is not None else DEFAULT_ACTIVITY_CATALOGUE

    assumed_exam = t_exam is None
    eff_t_exam = (
        float(t_now) + float(default_horizon_days) * SECONDS_PER_DAY
        if t_exam is None
        else float(t_exam)
    )
    rem_minutes = max(0.0, float(minutes_budget))

    # Resolve weights (fall back to equal small weights if all zero)
    total_raw_weight = sum(c.weight for c in concepts)
    used_fallback = False
    if concepts and total_raw_weight <= 0.0:
        used_fallback = True
        fallback_w = 1.0 / float(len(concepts))
        eff_weights = {c.concept_id: fallback_w for c in concepts}
    else:
        eff_weights = {c.concept_id: float(c.weight) for c in concepts}

    if not concepts:
        return DayPlan(
            items=(),
            minutes_used=0.0,
            minutes_remaining=rem_minutes,
            total_expected_marks_gained=0.0,
            assumed_exam_date=assumed_exam,
            used_fallback_weights=used_fallback,
            reason="No concepts available to schedule.",
        )

    if not act_list:
        return DayPlan(
            items=(),
            minutes_used=0.0,
            minutes_remaining=rem_minutes,
            total_expected_marks_gained=0.0,
            assumed_exam_date=assumed_exam,
            used_fallback_weights=used_fallback,
            reason="No activities configured.",
        )

    if eff_t_exam <= float(t_now):
        return DayPlan(
            items=(),
            minutes_used=0.0,
            minutes_remaining=rem_minutes,
            total_expected_marks_gained=0.0,
            assumed_exam_date=assumed_exam,
            used_fallback_weights=used_fallback,
            reason="Exam date has already passed.",
        )

    shortest_minutes = min(a.minutes for a in act_list)
    if rem_minutes <= 0.0 or rem_minutes < shortest_minutes:
        return DayPlan(
            items=(),
            minutes_used=0.0,
            minutes_remaining=rem_minutes,
            total_expected_marks_gained=0.0,
            assumed_exam_date=assumed_exam,
            used_fallback_weights=used_fallback,
            reason="Remaining budget is zero or smaller than the shortest activity.",
        )

    work_states: Dict[str, Tuple[float, float, float]] = dict(states)
    concept_map: Dict[str, ConceptInfo] = {c.concept_id: c for c in concepts}
    counts: Dict[str, int] = {c.concept_id: 0 for c in concepts}

    # Precompute candidate evaluations per concept; recompute only the picked concept each step
    # Candidate tuple: (activity, p_before, p_after, gain, density, collapsed_state, recall_now, days_since)
    cached_cands: Dict[
        str,
        List[Tuple[ActivityType, float, float, float, float, float, Tuple[float, float, float], float, Optional[float]]],
    ] = {}
    act_eval_memo: Dict[
        Tuple[ConceptState, str],
        Tuple[float, float, Tuple[float, float, float], float, Optional[float]],
    ] = {}

    def _compute_concept_cands(cid: str, cur_t: float) -> None:
        w = eff_weights[cid]
        if w <= 0.0 or counts[cid] >= max_items_per_concept:
            cached_cands[cid] = []
            return
        st = work_states.get(cid)
        rows = []
        for act in act_list:
            mkey = (st, act.name)
            cached_eval = act_eval_memo.get(mkey)
            if cached_eval is None:
                p_bef = m1_predict_entry(st, eff_t_exam, cfg_params, s_min)
                rec_now = m1_predict_entry(st, cur_t, cfg_params, s_min)
                days_since = (
                    max(0.0, (cur_t - st[2]) / SECONDS_PER_DAY) if st is not None else None
                )
                p_aft, collapsed = expected_after_and_collapsed_state(
                    st, act, cur_t, eff_t_exam, params=cfg_params, s_min=s_min
                )
                cached_eval = (p_bef, p_aft, collapsed, rec_now, days_since)
                act_eval_memo[mkey] = cached_eval
            else:
                p_bef, p_aft, collapsed, rec_now, days_since = cached_eval
            gain = w * (p_aft - p_bef)
            dens = gain / act.minutes
            key_dens = -round(dens, 12)
            rows.append((act, p_bef, p_aft, gain, dens, key_dens, collapsed, rec_now, days_since))
        cached_cands[cid] = rows

    cur_t = float(t_now)
    for c in concepts:
        _compute_concept_cands(c.concept_id, cur_t)

    chosen_items: List[PlannedItem] = []
    minutes_used = 0.0
    total_gain = 0.0
    stop_reason: Optional[str] = None

    while rem_minutes >= shortest_minutes:
        best_key = None
        best_payload = None

        for cid, rows in cached_cands.items():
            if not rows:
                continue
            for row in rows:
                act, p_bef, p_aft, gain, dens, key_dens, collapsed, rec_now, days_since = row
                if act.minutes > rem_minutes + 1e-12:
                    continue
                if dens <= min_value_density:
                    continue
                # Deterministic tie-breaking: highest rounded density, then concept_id, then activity
                key = (key_dens, cid, act.minutes, act.name)
                if best_key is None or key < best_key:
                    best_key = key
                    best_payload = (
                        cid,
                        act,
                        p_bef,
                        p_aft,
                        gain,
                        dens,
                        collapsed,
                        rec_now,
                        days_since,
                    )

        if best_payload is None:
            stop_reason = "No feasible activity exceeds minimum value density."
            break

        cid, act, p_bef, p_aft, gain, dens, collapsed, rec_now, days_since = best_payload
        c_info = concept_map[cid]
        chosen_items.append(
            PlannedItem(
                concept_id=cid,
                module=c_info.module,
                activity_name=act.name,
                minutes=act.minutes,
                n_questions=act.n_questions,
                expected_marks_gained=gain,
                value_density=dens,
                p_exam_before=p_bef,
                p_exam_after=p_aft,
                predicted_recall_now=rec_now,
                days_since_last_practice=days_since,
                weight=eff_weights[cid],
            )
        )
        rem_minutes -= act.minutes
        minutes_used += act.minutes
        total_gain += gain
        counts[cid] += 1
        work_states[cid] = collapsed
        _compute_concept_cands(cid, cur_t)

    if out_states is not None:
        out_states.clear()
        out_states.update(work_states)

    return DayPlan(
        items=tuple(chosen_items),
        minutes_used=round(minutes_used, 6),
        minutes_remaining=round(max(0.0, rem_minutes), 6),
        total_expected_marks_gained=total_gain,
        assumed_exam_date=assumed_exam,
        used_fallback_weights=used_fallback,
        reason=stop_reason,
    )


def plan_horizon(
    states: Dict[str, Tuple[float, float, float]],
    concepts: Sequence[ConceptInfo],
    n_days: int,
    daily_minutes_budget: float,
    activities: Optional[Sequence[ActivityType]] = None,
    t_now: float = 0.0,
    t_exam: Optional[float] = None,
    *,
    params: Optional[BktForgetParams] = None,
    s_min: float = DEFAULT_S_MIN,
    max_items_per_concept: int = DEFAULT_MAX_ITEMS_PER_CONCEPT,
    min_value_density: float = DEFAULT_MIN_VALUE_DENSITY,
    default_horizon_days: float = DEFAULT_HORIZON_DAYS,
) -> HorizonPlan:
    """Roll ``plan_day`` forward for ``n_days`` using collapsed expected post-activity states."""
    if n_days < 0:
        raise ValueError(f"n_days must be >= 0, got {n_days}")

    assumed_exam = t_exam is None
    eff_t_exam = (
        float(t_now) + float(default_horizon_days) * SECONDS_PER_DAY
        if t_exam is None
        else float(t_exam)
    )

    cur_states: Dict[str, Tuple[float, float, float]] = dict(states)
    day_plans: List[DayPlan] = []
    total_minutes = 0.0
    total_gain = 0.0
    used_fallback = False

    for d in range(n_days):
        t_day = float(t_now) + float(d) * SECONDS_PER_DAY
        next_states: Dict[str, Tuple[float, float, float]] = {}
        dp = plan_day(
            cur_states,
            concepts,
            activities=activities,
            t_now=t_day,
            t_exam=eff_t_exam,
            minutes_budget=daily_minutes_budget,
            params=params,
            s_min=s_min,
            max_items_per_concept=max_items_per_concept,
            min_value_density=min_value_density,
            default_horizon_days=default_horizon_days,
            out_states=next_states,
        )
        day_plans.append(
            DayPlan(
                items=dp.items,
                minutes_used=dp.minutes_used,
                minutes_remaining=dp.minutes_remaining,
                total_expected_marks_gained=dp.total_expected_marks_gained,
                assumed_exam_date=assumed_exam,
                used_fallback_weights=dp.used_fallback_weights,
                reason=dp.reason,
            )
        )
        total_minutes += dp.minutes_used
        total_gain += dp.total_expected_marks_gained
        used_fallback = used_fallback or dp.used_fallback_weights
        if next_states:
            cur_states = next_states

    return HorizonPlan(
        days=tuple(day_plans),
        total_minutes_used=round(total_minutes, 6),
        total_expected_marks_gained=total_gain,
        assumed_exam_date=assumed_exam,
        used_fallback_weights=used_fallback,
        final_states=cur_states,
    )


DEFAULT_EB_K_MAX: float = 64.0


def shrink_weights(
    counts: Sequence[float],
    k: float,
    total_marks: Optional[float] = None,
) -> List[float]:
    """Shrink raw concept counts toward uniform (1/n) and scale to total_marks.

    Formula:
        w_c = (count_c + k * (1 / n)) / (total + k)
    then scaled so sum(w_c) == total_marks (or sum(counts) when total_marks is None).
    """
    n = len(counts)
    if n == 0:
        return []
    k_val = float(k)
    if k_val < 0.0:
        raise ValueError(f"Shrinkage pseudo-count k must be >= 0, got {k}")
    raw = [max(0.0, float(c)) for c in counts]
    total = sum(raw)
    target_marks = total if total_marks is None else max(0.0, float(total_marks))
    denom = total + k_val
    if denom <= 0.0:
        if target_marks > 0.0:
            return [target_marks / float(n)] * n
        return [0.0] * n
    prior_each = k_val / float(n)
    return [target_marks * ((c + prior_each) / denom) for c in raw]


def estimate_empirical_bayes_k(
    counts: Sequence[float],
    k_min: float = 0.0,
    k_max: float = DEFAULT_EB_K_MAX,
) -> float:
    """Estimate Dirichlet-multinomial shrinkage strength k from observed paper counts.

    Compares observed Pearson chi-squared dispersion against uniform multinomial
    sampling noise (expected chi2 = n - 1):
        d = chi2 / (n - 1),   k_hat = clip((T - d) / (d - 1), k_min, k_max)
    When d <= 1 (counts look like pure uniform sampling noise), returns k_max.
    """
    n = len(counts)
    if n <= 1:
        return float(k_min)
    raw = [max(0.0, float(c)) for c in counts]
    total = sum(raw)
    if total <= 0.0:
        return float(k_max)
    expected = total / float(n)
    chi2 = sum(((c - expected) ** 2) / expected for c in raw)
    d = chi2 / float(n - 1)
    if d <= 1.0 + 1e-12:
        return float(k_max)
    k_hat = (total - d) / (d - 1.0)
    if k_hat < k_min:
        return float(k_min)
    if k_hat > k_max:
        return float(k_max)
    return float(k_hat)
