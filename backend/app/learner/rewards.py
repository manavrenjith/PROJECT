"""Pure-Python mastery-based gamification primitives built on M1 and the exam scheduler.

This module uses the Python standard library and sibling ``app.learner`` modules only;
it never imports SQLAlchemy or database models.
"""

from dataclasses import dataclass
from datetime import date, datetime, timezone
import random
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

from app.learner.events import AnswerObs
from app.learner.models.bkt_forget import (
    DEFAULT_PARAMS,
    DEFAULT_S_MIN,
    SECONDS_PER_DAY,
    BktForgetParams,
    m1_predict_entry,
    m1_step_entry,
)
from app.learner.scheduler import (
    DEFAULT_ACTIVITY_CATALOGUE,
    DEFAULT_HORIZON_DAYS,
    ConceptInfo,
    ConceptState,
    p_exam,
    plan_day,
)


@dataclass(frozen=True)
class RewardThresholds:
    """Centralized, documented thresholds for mastery XP, streaks, calibration, and badges.

    Attributes:
        mastery_xp_scale: Multiplier converting expected exam marks gained
            (``weight * delta_p_exam``) into integer XP. Default ``10.0`` maps a
            +0.5 mark gain on a high-weight concept to 5 XP.
        daily_xp_cap: Maximum mastery XP a student can earn in one UTC day (``100``).
        review_recall_threshold: A day counts as a review day if at least one
            answered question targeted a concept whose predicted recall at the
            moment of answering was strictly below this threshold (``0.8``).
        streak_freeze_interval_days: Number of earned review days required to
            mint one streak freeze (``7``).
        streak_freeze_cap: Maximum banked streak freezes held at once (``2``).
        calibration_min_ratings: Minimum number of confidence-rated answers
            required before reporting a Brier-based calibration score (``20``).
        calibrated_score_threshold: Minimum ``1 - Brier`` calibration score
            over the last ``N`` rated answers to earn ``CALIBRATED`` (``0.80``).
        concept_mastered_m: Minimum M1 mastery probability ``m`` for
            ``CONCEPT_MASTERED`` (``0.90``).
        concept_mastered_recall: Minimum predicted recall at ``t_now`` for
            ``CONCEPT_MASTERED`` (``0.80``).
        concept_mastered_min_events: Minimum logged answers on the concept for
            ``CONCEPT_MASTERED`` (``5``).
        comeback_low_recall: Concept recall must have fallen strictly below this
            value (after prior practice) to qualify for ``COMEBACK`` (``0.50``).
        comeback_high_recall: Concept recall must later reach at least this value
            to complete a ``COMEBACK`` (``0.80``).
        module_ready_share: Minimum ratio ``projected_marks / available_marks``
            in a module to earn ``MODULE_READY`` (``0.70``).
    """

    mastery_xp_scale: float = 10.0
    daily_xp_cap: int = 100
    review_recall_threshold: float = 0.8
    streak_freeze_interval_days: int = 7
    streak_freeze_cap: int = 2
    calibration_min_ratings: int = 20
    calibrated_score_threshold: float = 0.80
    concept_mastered_m: float = 0.90
    concept_mastered_recall: float = 0.80
    concept_mastered_min_events: int = 5
    comeback_low_recall: float = 0.50
    comeback_high_recall: float = 0.80
    module_ready_share: float = 0.70


DEFAULT_THRESHOLDS = RewardThresholds()

BADGE_CONCEPT_MASTERED = "CONCEPT_MASTERED"
BADGE_COMEBACK = "COMEBACK"
BADGE_CALIBRATED = "CALIBRATED"
BADGE_MODULE_READY = "MODULE_READY"

WeightInput = Union[
    Sequence[ConceptInfo],
    Mapping[str, float],
    Mapping[str, Tuple[Optional[str], float]],
]


@dataclass(frozen=True)
class ModuleScoreBreakdown:
    """Projected exam score summary for one syllabus module."""

    module: str
    projected_marks: float
    available_marks: float
    share: float
    concept_count: int


@dataclass(frozen=True)
class StreakStatus:
    """Review-day streak and earned streak-freeze status."""

    current_streak: int
    freezes_available: int
    freezes_earned: int
    freezes_used: int
    total_review_days: int


@dataclass(frozen=True)
class RatedAnswer:
    """Minimal confidence-rated answer record for pure calibration scoring."""

    confidence: Optional[float]
    is_correct: bool
    t: float = 0.0


def _normalize_weights(weights: WeightInput) -> List[ConceptInfo]:
    """Normalize accepted weight representations into a list of ``ConceptInfo``."""
    if isinstance(weights, Mapping):
        items: List[ConceptInfo] = []
        for cid, val in weights.items():
            if isinstance(val, tuple):
                mod, w = val
            else:
                mod, w = None, val
            items.append(ConceptInfo(concept_id=str(cid), module=mod, weight=float(w)))
        return items
    return list(weights)


def projected_score(
    states: Mapping[str, ConceptState],
    weights: WeightInput,
    t_now: float,
    t_exam: float,
    *,
    params: BktForgetParams = DEFAULT_PARAMS,
    s_min: float = DEFAULT_S_MIN,
) -> Tuple[float, Dict[str, ModuleScoreBreakdown]]:
    """Compute projected exam score ``sum(weight * p_exam)`` and per-module breakdown."""
    concept_infos = _normalize_weights(weights)
    total_projected = 0.0
    mod_acc: Dict[str, List[float]] = {}

    for ci in concept_infos:
        st = states.get(ci.concept_id)
        prob = p_exam(st, float(t_now), float(t_exam), params=params, s_min=s_min)
        proj = float(ci.weight) * prob
        total_projected += proj

        mod_label = ci.module if ci.module else "Unassigned"
        if mod_label not in mod_acc:
            mod_acc[mod_label] = [0.0, 0.0, 0.0]
        mod_acc[mod_label][0] += proj
        mod_acc[mod_label][1] += float(ci.weight)
        mod_acc[mod_label][2] += 1.0

    breakdown: Dict[str, ModuleScoreBreakdown] = {}
    for mod_label, (proj_m, avail_m, cnt) in mod_acc.items():
        share = (proj_m / avail_m) if avail_m > 0.0 else 0.0
        breakdown[mod_label] = ModuleScoreBreakdown(
            module=mod_label,
            projected_marks=proj_m,
            available_marks=avail_m,
            share=share,
            concept_count=int(cnt),
        )

    return total_projected, breakdown


def mastery_xp(
    before_state: ConceptState,
    after_state: ConceptState,
    weight: float,
    hints_used: int,
    t_now: float,
    t_exam: float,
    *,
    is_correct: Optional[bool] = None,
    params: BktForgetParams = DEFAULT_PARAMS,
    s_min: float = DEFAULT_S_MIN,
    scale: float = DEFAULT_THRESHOLDS.mastery_xp_scale,
) -> int:
    """Compute non-negative mastery XP from the weight-aware p_exam gain of an answer.

    Uses ``p_exam`` from ``app.learner.scheduler`` and damps credit via M1's own
    hint weighting ``params.w_h`` when ``hints_used > 0``. Wrong answers or
    non-positive exam probability gains always yield ``0``.
    """
    if weight <= 0.0 or is_correct is False:
        return 0

    p_bef = p_exam(before_state, float(t_now), float(t_exam), params=params, s_min=s_min)
    p_aft = p_exam(after_state, float(t_now), float(t_exam), params=params, s_min=s_min)
    delta_p = max(0.0, p_aft - p_bef)
    if delta_p <= 0.0:
        return 0

    n_hints = max(0, int(hints_used))
    hint_factor = (params.w_h ** n_hints) if n_hints > 0 else 1.0
    raw_xp = float(weight) * delta_p * float(scale) * hint_factor
    return max(0, int(round(raw_xp)))


def apply_daily_xp_cap(
    candidate_xp: int,
    awarded_today_xp: int,
    daily_cap: int = DEFAULT_THRESHOLDS.daily_xp_cap,
) -> int:
    """Cap candidate XP against a configurable daily maximum."""
    if candidate_xp <= 0 or daily_cap <= 0:
        return 0
    remaining = max(0, int(daily_cap) - max(0, int(awarded_today_xp)))
    return min(int(candidate_xp), remaining)


def review_day(
    events_in_day: Sequence[AnswerObs],
    states: Mapping[str, ConceptState],
    *,
    recall_threshold: float = DEFAULT_THRESHOLDS.review_recall_threshold,
    params: BktForgetParams = DEFAULT_PARAMS,
    s_min: float = DEFAULT_S_MIN,
) -> bool:
    """Return True if at least one event in the day occurred when recall < threshold."""
    if not events_in_day:
        return False

    ordered = sorted(events_in_day, key=lambda o: (o.t, o.concept))
    cur_states: Dict[str, ConceptState] = dict(states)
    qualifies = False

    for obs in ordered:
        st = cur_states.get(obs.concept)
        rec = m1_predict_entry(st, obs.t, params, s_min)
        if rec < recall_threshold:
            qualifies = True
        cur_states[obs.concept] = m1_step_entry(
            st, obs.t, obs.score, obs.hints_used, params, s_min
        )

    return qualifies


def compute_review_streak(
    review_days: Iterable[date],
    *,
    as_of_date: Optional[date] = None,
    freeze_interval: int = DEFAULT_THRESHOLDS.streak_freeze_interval_days,
    max_freezes: int = DEFAULT_THRESHOLDS.streak_freeze_cap,
) -> StreakStatus:
    """Compute consecutive review-day streak and earned/spent streak freezes.

    A streak freeze is earned every ``freeze_interval`` (default 7) review days,
    capped at ``max_freezes`` (default 2), and automatically bridges missed days.
    """
    unique_days = sorted(set(review_days))
    if not unique_days:
        return StreakStatus(
            current_streak=0,
            freezes_available=0,
            freezes_earned=0,
            freezes_used=0,
            total_review_days=0,
        )

    streak = 0
    review_count = 0
    freezes = 0
    freezes_earned = 0
    freezes_used = 0
    prev_day: Optional[date] = None

    for day in unique_days:
        if prev_day is None:
            streak = 1
        else:
            gap = (day - prev_day).days - 1
            if gap == 0:
                streak += 1
            elif gap > 0 and gap <= freezes:
                freezes -= gap
                freezes_used += gap
                streak += 1
            else:
                streak = 1

        review_count += 1
        if freeze_interval > 0 and review_count % freeze_interval == 0:
            if freezes < max_freezes:
                freezes += 1
                freezes_earned += 1

        prev_day = day

    if as_of_date is not None and prev_day is not None and as_of_date > prev_day:
        missed_before_today = (as_of_date - prev_day).days - 1
        if missed_before_today > 0:
            if missed_before_today <= freezes:
                freezes -= missed_before_today
                freezes_used += missed_before_today
            else:
                streak = 0

    return StreakStatus(
        current_streak=streak,
        freezes_available=freezes,
        freezes_earned=freezes_earned,
        freezes_used=freezes_used,
        total_review_days=review_count,
    )


def compute_review_streak_from_events(
    events: Sequence[AnswerObs],
    *,
    as_of_date: Optional[date] = None,
    recall_threshold: float = DEFAULT_THRESHOLDS.review_recall_threshold,
    freeze_interval: int = DEFAULT_THRESHOLDS.streak_freeze_interval_days,
    max_freezes: int = DEFAULT_THRESHOLDS.streak_freeze_cap,
    params: BktForgetParams = DEFAULT_PARAMS,
    s_min: float = DEFAULT_S_MIN,
) -> StreakStatus:
    """Replay chronological ``AnswerObs`` to identify qualifying review days and streak."""
    if not events:
        return compute_review_streak(
            [],
            as_of_date=as_of_date,
            freeze_interval=freeze_interval,
            max_freezes=max_freezes,
        )

    ordered = sorted(events, key=lambda o: (o.t, o.concept))
    by_day: Dict[date, List[AnswerObs]] = {}
    for obs in ordered:
        d = datetime.fromtimestamp(obs.t, tz=timezone.utc).date()
        by_day.setdefault(d, []).append(obs)

    states: Dict[str, ConceptState] = {}
    qualifying_days: List[date] = []
    for d in sorted(by_day):
        day_evts = by_day[d]
        if review_day(
            day_evts,
            states,
            recall_threshold=recall_threshold,
            params=params,
            s_min=s_min,
        ):
            qualifying_days.append(d)
        for obs in day_evts:
            states[obs.concept] = m1_step_entry(
                states.get(obs.concept), obs.t, obs.score, obs.hints_used, params, s_min
            )

    return compute_review_streak(
        qualifying_days,
        as_of_date=as_of_date,
        freeze_interval=freeze_interval,
        max_freezes=max_freezes,
    )


def confidence_to_probability(
    confidence: float,
    *,
    confidence_scale: str = "1_to_5",
) -> float:
    """Map a confidence rating (1..5 Likert or 0..1 probability) into ``[0.0, 1.0]``."""
    val = float(confidence)
    if confidence_scale == "0_to_1":
        return max(0.0, min(1.0, val))
    # Default 1..5 Likert scale: 1 -> 0.0, 3 -> 0.5, 5 -> 1.0
    return max(0.0, min(1.0, (val - 1.0) / 4.0))


def calibration(
    events_with_confidence: Sequence[Any],
    *,
    n: int = DEFAULT_THRESHOLDS.calibration_min_ratings,
    confidence_scale: str = "1_to_5",
) -> Optional[float]:
    """Compute ``1 - Brier`` calibration score over the last ``N`` rated answers.

    Returns ``None`` if fewer than ``N`` answers have a non-null confidence rating.
    Accepts ``RatedAnswer`` instances, ``(confidence, is_correct)`` tuples, or
    dicts/objects exposing ``confidence`` and ``is_correct``.
    """
    required_n = max(1, int(n))
    extracted: List[Tuple[int, float, float, bool]] = []

    for idx, item in enumerate(events_with_confidence):
        if isinstance(item, tuple):
            conf_raw, corr_raw = item[0], item[1]
            ts_val = float(item[2]) if len(item) > 2 else float(idx)
        elif isinstance(item, Mapping):
            conf_raw = item.get("confidence")
            corr_raw = item.get("is_correct")
            ts_val = float(item.get("t", idx))
        else:
            conf_raw = getattr(item, "confidence", None)
            corr_raw = getattr(item, "is_correct", None)
            t_attr = getattr(item, "t", None)
            ts_val = float(t_attr) if t_attr is not None else float(idx)

        if conf_raw is None or corr_raw is None:
            continue
        extracted.append((idx, ts_val, float(conf_raw), bool(corr_raw)))

    if len(extracted) < required_n:
        return None

    # Sort stably by timestamp and take the last N rated answers
    extracted.sort(key=lambda row: (row[1], row[0]))
    window = extracted[-required_n:]

    brier_sum = 0.0
    for _, _, conf_val, is_corr in window:
        p_conf = confidence_to_probability(conf_val, confidence_scale=confidence_scale)
        y = 1.0 if is_corr else 0.0
        brier_sum += (p_conf - y) ** 2

    brier_score = brier_sum / float(len(window))
    return max(0.0, min(1.0, 1.0 - brier_score))


def is_concept_mastered(
    m: float,
    predicted_recall: float,
    n_events: int,
    *,
    thresholds: RewardThresholds = DEFAULT_THRESHOLDS,
) -> bool:
    """Return True if a concept satisfies all mastery thresholds."""
    return (
        float(m) >= thresholds.concept_mastered_m
        and float(predicted_recall) >= thresholds.concept_mastered_recall
        and int(n_events) >= thresholds.concept_mastered_min_events
    )


def count_mastered_concepts(
    states: Mapping[str, Tuple[float, float, float]],
    event_counts: Mapping[str, int],
    t_now: float,
    *,
    params: BktForgetParams = DEFAULT_PARAMS,
    s_min: float = DEFAULT_S_MIN,
    thresholds: RewardThresholds = DEFAULT_THRESHOLDS,
) -> int:
    """Count concepts satisfying ``CONCEPT_MASTERED`` at ``t_now``."""
    count = 0
    for ckey, st in states.items():
        n_ev = int(event_counts.get(ckey, 0))
        rec = m1_predict_entry(st, float(t_now), params, s_min)
        if is_concept_mastered(st[0], rec, n_ev, thresholds=thresholds):
            count += 1
    return count


def has_comeback(
    events_by_concept: Mapping[str, Sequence[AnswerObs]],
    *,
    t_now: Optional[float] = None,
    params: BktForgetParams = DEFAULT_PARAMS,
    s_min: float = DEFAULT_S_MIN,
    thresholds: RewardThresholds = DEFAULT_THRESHOLDS,
) -> bool:
    """Return True if any concept fell below ``0.5`` recall (post-practice) and recovered >= ``0.8``."""
    for _, evts in events_by_concept.items():
        if len(evts) < 2:
            continue
        ordered = sorted(evts, key=lambda o: o.t)
        st: ConceptState = None
        dipped = False
        recovered = False

        for idx, obs in enumerate(ordered):
            if idx > 0:
                rec_before = m1_predict_entry(st, obs.t, params, s_min)
                if rec_before < thresholds.comeback_low_recall:
                    dipped = True
                elif dipped and rec_before >= thresholds.comeback_high_recall:
                    recovered = True

            st = m1_step_entry(st, obs.t, obs.score, obs.hints_used, params, s_min)
            rec_after = m1_predict_entry(st, obs.t, params, s_min)
            if rec_after < thresholds.comeback_low_recall:
                dipped = True
            elif dipped and rec_after >= thresholds.comeback_high_recall:
                recovered = True

        if dipped and t_now is not None and st is not None and float(t_now) >= st[2]:
            rec_now = m1_predict_entry(st, float(t_now), params, s_min)
            if rec_now >= thresholds.comeback_high_recall:
                recovered = True

        if recovered:
            return True

    return False


def is_calibrated(
    rated_events: Sequence[Any],
    *,
    thresholds: RewardThresholds = DEFAULT_THRESHOLDS,
    confidence_scale: str = "1_to_5",
) -> bool:
    """Return True if Brier calibration over last N ratings meets threshold."""
    score = calibration(
        rated_events,
        n=thresholds.calibration_min_ratings,
        confidence_scale=confidence_scale,
    )
    return score is not None and score >= thresholds.calibrated_score_threshold


def has_module_ready(
    module_breakdown: Mapping[str, ModuleScoreBreakdown],
    *,
    thresholds: RewardThresholds = DEFAULT_THRESHOLDS,
) -> bool:
    """Return True if any module's projected share of available marks is >= threshold."""
    for mod in module_breakdown.values():
        if mod.available_marks > 0.0 and mod.share >= thresholds.module_ready_share:
            return True
    return False


def evaluate_mastery_badges(
    *,
    states: Mapping[str, Tuple[float, float, float]],
    event_counts: Mapping[str, int],
    events_by_concept: Mapping[str, Sequence[AnswerObs]],
    module_breakdown: Mapping[str, ModuleScoreBreakdown],
    rated_events: Sequence[Any],
    t_now: float,
    params: BktForgetParams = DEFAULT_PARAMS,
    s_min: float = DEFAULT_S_MIN,
    thresholds: RewardThresholds = DEFAULT_THRESHOLDS,
    confidence_scale: str = "1_to_5",
) -> List[str]:
    """Evaluate all pure evidence-based mastery badge rules and return earned badge IDs."""
    earned: List[str] = []

    if count_mastered_concepts(
        states, event_counts, t_now, params=params, s_min=s_min, thresholds=thresholds
    ) >= 1:
        earned.append(BADGE_CONCEPT_MASTERED)

    if has_comeback(
        events_by_concept, t_now=t_now, params=params, s_min=s_min, thresholds=thresholds
    ):
        earned.append(BADGE_COMEBACK)

    if is_calibrated(
        rated_events, thresholds=thresholds, confidence_scale=confidence_scale
    ):
        earned.append(BADGE_CALIBRATED)

    if has_module_ready(module_breakdown, thresholds=thresholds):
        earned.append(BADGE_MODULE_READY)

    return earned


@dataclass(frozen=True)
class AntiFarmingArmResult:
    """Simulation outcome for one study behavior under capped and uncapped XP."""

    strategy: str
    total_answers: int
    correct_answers: int
    xp_uncapped: int
    xp_capped: int
    projected_score_start: float
    projected_score_end: float
    projected_score_gain: float


def simulate_anti_farming(
    *,
    n_concepts: int = 12,
    n_days: int = 5,
    answers_per_day: int = 10,
    max_hints: int = 3,
    daily_cap: int = DEFAULT_THRESHOLDS.daily_xp_cap,
    seed: int = 123,
    params: BktForgetParams = DEFAULT_PARAMS,
    s_min: float = DEFAULT_S_MIN,
) -> Dict[str, AntiFarmingArmResult]:
    """Pure library simulation comparing XP and projected score gain across 3 behaviors.

    Compares the same total number of answers (``n_days * answers_per_day``) and the
    same initial M1 learner state across:
      1. ``scheduler_due``: spread across due/high-value concepts selected by ``plan_day``.
      2. ``repeat_easy``: repeatedly answering the same already-strong easy concept.
      3. ``max_hints``: answering scheduled concepts with ``hints_used = max_hints`` every time.
    """
    t0 = 1700000000.0
    t_exam = t0 + DEFAULT_HORIZON_DAYS * SECONDS_PER_DAY
    total_answers = n_days * answers_per_day

    # Heterogeneous weights summing to 100.0 marks across concepts
    raw_weights = [float((i % 4) + 1) * 2.5 for i in range(n_concepts)]
    scale_w = 100.0 / sum(raw_weights)
    concept_infos = [
        ConceptInfo(
            concept_id=f"c_{i:02d}",
            module=f"Module {(i // 3) + 1}",
            weight=raw_weights[i] * scale_w,
        )
        for i in range(n_concepts)
    ]
    weight_map = {ci.concept_id: ci.weight for ci in concept_infos}

    # Initial states: c_00 is an already-easy concept practiced recently; others vary from due to unseen
    base_states: Dict[str, Tuple[float, float, float]] = {
        "c_00": (0.90, 14.0, t0 - 0.5 * SECONDS_PER_DAY),
    }
    for i in range(1, n_concepts):
        if i % 3 == 0:
            base_states[f"c_{i:02d}"] = (0.55, 2.0, t0 - 6.0 * SECONDS_PER_DAY)
        elif i % 3 == 1:
            base_states[f"c_{i:02d}"] = (0.40, 1.5, t0 - 4.0 * SECONDS_PER_DAY)
        # Remaining concepts start unseen (not in base_states -> prior p_init)

    start_proj, _ = projected_score(base_states, concept_infos, t0, t_exam, params=params, s_min=s_min)
    results: Dict[str, AntiFarmingArmResult] = {}

    for strategy in ("scheduler_due", "repeat_easy", "max_hints"):
        rng = random.Random(seed)
        states: Dict[str, Tuple[float, float, float]] = dict(base_states)
        xp_uncapped = 0
        xp_capped = 0
        correct_count = 0

        for day_idx in range(n_days):
            t_day = t0 + float(day_idx) * SECONDS_PER_DAY
            xp_today = 0

            if strategy in ("scheduler_due", "max_hints"):
                day_plan = plan_day(
                    states,
                    concept_infos,
                    activities=DEFAULT_ACTIVITY_CATALOGUE,
                    t_now=t_day,
                    t_exam=t_exam,
                    minutes_budget=180.0,
                    max_items_per_concept=2,
                    params=params,
                    s_min=s_min,
                )
                picks: List[str] = []
                for item in day_plan.items:
                    n_q = max(1, int(round(item.minutes / 2.0)))
                    picks.extend([item.concept_id] * n_q)
                    if len(picks) >= answers_per_day:
                        break
                while len(picks) < answers_per_day:
                    picks.append(concept_infos[len(picks) % n_concepts].concept_id)
                picks = picks[:answers_per_day]
            else:
                picks = ["c_00"] * answers_per_day

            for q_idx, cid in enumerate(picks):
                t_q = t_day + float(q_idx + 1) * 120.0
                before_st = states.get(cid)
                p_true = m1_predict_entry(before_st, t_q, params, s_min)
                hints = max_hints if strategy == "max_hints" else 0
                is_corr = rng.random() < p_true
                if is_corr:
                    correct_count += 1
                score = 1.0 if is_corr else 0.0
                after_st = m1_step_entry(before_st, t_q, score, hints, params, s_min)
                states[cid] = after_st

                ev_xp = mastery_xp(
                    before_st,
                    after_st,
                    weight_map[cid],
                    hints,
                    t_q,
                    t_exam,
                    is_correct=is_corr,
                    params=params,
                    s_min=s_min,
                )
                xp_uncapped += ev_xp
                capped_ev = apply_daily_xp_cap(ev_xp, xp_today, daily_cap=daily_cap)
                xp_today += capped_ev
                xp_capped += capped_ev

        t_end = t0 + float(n_days) * SECONDS_PER_DAY
        end_proj, _ = projected_score(states, concept_infos, t_end, t_exam, params=params, s_min=s_min)
        results[strategy] = AntiFarmingArmResult(
            strategy=strategy,
            total_answers=total_answers,
            correct_answers=correct_count,
            xp_uncapped=xp_uncapped,
            xp_capped=xp_capped,
            projected_score_start=round(start_proj, 4),
            projected_score_end=round(end_proj, 4),
            projected_score_gain=round(end_proj - start_proj, 4),
        )

    return results
