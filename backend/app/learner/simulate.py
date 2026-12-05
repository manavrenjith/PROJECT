"""Simulator and policy comparison harness for the exam-aware scheduler.

Enforces strict information separation: all non-oracle policies (P0..P5) implement
``SchedulingPolicy`` and receive only noisy 3-paper estimated weights and sampled
binary ``AnswerObs`` outcomes, never true parameters or true latent states.
"""

from abc import ABC, abstractmethod
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
import math
import random
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from app.learner.events import AnswerObs, clamp_prob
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
    DEFAULT_EB_K_MAX,
    DEFAULT_MAX_ITEMS_PER_CONCEPT,
    ActivityType,
    ConceptInfo,
    estimate_empirical_bayes_k,
    expected_after_and_collapsed_state,
    plan_day,
    shrink_weights,
)

BASE_T: float = 1700000000.0
POLICY_NAMES: Tuple[str, ...] = (
    "P0_random",
    "P1_round_robin",
    "P2_lowest_mastery",
    "P3_spaced_only",
    "P4_weight_only",
    "P5_exam_aware",
    "P6_oracle_exam_aware",
)
AMENDED_POLICY_NAMES: Tuple[str, ...] = (
    "P0_random",
    "P1_round_robin",
    "P2_lowest_mastery",
    "P3_spaced_only",
    "P4_weight_only",
    "P5_exam_aware",
    "P5s_exam_aware",
    "P6_oracle_exam_aware",
)
BASELINE_POLICY_NAMES: Tuple[str, ...] = (
    "P0_random",
    "P1_round_robin",
    "P2_lowest_mastery",
    "P3_spaced_only",
    "P4_weight_only",
)


@dataclass(frozen=True)
class SimCellConfig:
    """One cell of the scheduler simulation experiment grid."""

    days_left: int
    budget: float
    n_concepts: int
    weight_shape: str  # "flat" | "peaked"
    misspecification: str  # "none" | "moderate" | "severe"


@dataclass(frozen=True)
class TrueStudentSpec:
    """Ground-truth student dynamics (never exposed to P0..P5)."""

    true_params_by_concept: Dict[str, BktForgetParams]
    initial_states: Dict[str, Tuple[float, float, float]]
    true_weights: Dict[str, float]
    estimated_weights: Tuple[ConceptInfo, ...]
    daily_budgets: Tuple[float, ...]
    t_start: float
    t_exam: float


class SchedulingPolicy(ABC):
    """Strict interface for non-oracle scheduling policies (no access to true state)."""

    name: str = "base"

    @abstractmethod
    def plan(
        self,
        concepts: Sequence[ConceptInfo],
        activities: Sequence[ActivityType],
        t_now: float,
        t_exam: float,
        minutes_budget: float,
        rng: random.Random,
    ) -> List[Tuple[str, ActivityType]]:
        """Choose an ordered list of (concept_id, activity) items within minutes_budget."""

    @abstractmethod
    def observe(self, obs: AnswerObs) -> None:
        """Update internal policy state from a sampled observation."""


def _pick_default_activity(
    activities: Sequence[ActivityType],
    rem_minutes: float,
    preferred_name: str = "QUIZ_3",
) -> Optional[ActivityType]:
    fitting = [a for a in activities if a.minutes <= rem_minutes + 1e-12]
    if not fitting:
        return None
    for a in fitting:
        if a.name == preferred_name:
            return a
    fitting.sort(key=lambda a: (-a.minutes, a.name))
    return fitting[0]


class P0RandomPolicy(SchedulingPolicy):
    """P0: Randomly picks feasible concepts and activities within budget."""

    name: str = "P0_random"

    def __init__(self, max_items_per_concept: int = DEFAULT_MAX_ITEMS_PER_CONCEPT) -> None:
        self.max_items_per_concept = max_items_per_concept

    def plan(
        self,
        concepts: Sequence[ConceptInfo],
        activities: Sequence[ActivityType],
        t_now: float,
        t_exam: float,
        minutes_budget: float,
        rng: random.Random,
    ) -> List[Tuple[str, ActivityType]]:
        if not concepts or not activities or t_exam <= t_now:
            return []
        shortest = min(a.minutes for a in activities)
        rem = float(minutes_budget)
        counts: Dict[str, int] = {c.concept_id: 0 for c in concepts}
        chosen: List[Tuple[str, ActivityType]] = []

        while rem >= shortest - 1e-12:
            avail_c = [c for c in concepts if counts[c.concept_id] < self.max_items_per_concept]
            avail_a = [a for a in activities if a.minutes <= rem + 1e-12]
            if not avail_c or not avail_a:
                break
            c = rng.choice(avail_c)
            a = rng.choice(avail_a)
            chosen.append((c.concept_id, a))
            counts[c.concept_id] += 1
            rem -= a.minutes
        return chosen

    def observe(self, obs: AnswerObs) -> None:
        return None


class P1RoundRobinPolicy(SchedulingPolicy):
    """P1: Cycles deterministically through concepts across days."""

    name: str = "P1_round_robin"

    def __init__(self, max_items_per_concept: int = DEFAULT_MAX_ITEMS_PER_CONCEPT) -> None:
        self.max_items_per_concept = max_items_per_concept
        self._cursor: int = 0

    def plan(
        self,
        concepts: Sequence[ConceptInfo],
        activities: Sequence[ActivityType],
        t_now: float,
        t_exam: float,
        minutes_budget: float,
        rng: random.Random,
    ) -> List[Tuple[str, ActivityType]]:
        if not concepts or not activities or t_exam <= t_now:
            return []
        shortest = min(a.minutes for a in activities)
        rem = float(minutes_budget)
        counts: Dict[str, int] = {c.concept_id: 0 for c in concepts}
        chosen: List[Tuple[str, ActivityType]] = []
        n_c = len(concepts)

        while rem >= shortest - 1e-12:
            act = _pick_default_activity(activities, rem)
            if act is None:
                break
            picked_cid: Optional[str] = None
            for offset in range(n_c):
                idx = (self._cursor + offset) % n_c
                cid = concepts[idx].concept_id
                if counts[cid] < self.max_items_per_concept:
                    picked_cid = cid
                    self._cursor = (idx + 1) % n_c
                    break
            if picked_cid is None:
                break
            chosen.append((picked_cid, act))
            counts[picked_cid] += 1
            rem -= act.minutes
        return chosen

    def observe(self, obs: AnswerObs) -> None:
        return None


class P2LowestMasteryPolicy(SchedulingPolicy):
    """P2: Current PADAM weak-topics rule (lowest mean(score)*min(1, n/2) first)."""

    name: str = "P2_lowest_mastery"

    def __init__(self, max_items_per_concept: int = DEFAULT_MAX_ITEMS_PER_CONCEPT) -> None:
        self.max_items_per_concept = max_items_per_concept
        self._history: Dict[str, Tuple[float, int]] = {}

    def _est_mastery(self, cid: str) -> float:
        entry = self._history.get(cid)
        if entry is None:
            return 0.0
        s_sum, n = entry
        if n <= 0:
            return 0.0
        return (s_sum / float(n)) * min(1.0, float(n) / 2.0)

    def plan(
        self,
        concepts: Sequence[ConceptInfo],
        activities: Sequence[ActivityType],
        t_now: float,
        t_exam: float,
        minutes_budget: float,
        rng: random.Random,
    ) -> List[Tuple[str, ActivityType]]:
        if not concepts or not activities or t_exam <= t_now:
            return []
        shortest = min(a.minutes for a in activities)
        rem = float(minutes_budget)
        counts: Dict[str, int] = {c.concept_id: 0 for c in concepts}
        chosen: List[Tuple[str, ActivityType]] = []

        while rem >= shortest - 1e-12:
            act = _pick_default_activity(activities, rem)
            if act is None:
                break
            avail = [c for c in concepts if counts[c.concept_id] < self.max_items_per_concept]
            if not avail:
                break
            # Prefer lowest mastery, then unseen/fewest attempts today, then concept_id
            picked = min(
                avail,
                key=lambda c: (round(self._est_mastery(c.concept_id), 12), counts[c.concept_id], c.concept_id),
            )
            chosen.append((picked.concept_id, act))
            counts[picked.concept_id] += 1
            rem -= act.minutes
        return chosen

    def observe(self, obs: AnswerObs) -> None:
        s_sum, n = self._history.get(obs.concept, (0.0, 0))
        self._history[obs.concept] = (s_sum + float(obs.score), n + 1)


class P3SpacedOnlyPolicy(SchedulingPolicy):
    """P3: Lowest predicted recall now under M1, ignoring exam weights."""

    name: str = "P3_spaced_only"

    def __init__(
        self,
        params: BktForgetParams = DEFAULT_PARAMS,
        s_min: float = DEFAULT_S_MIN,
        max_items_per_concept: int = DEFAULT_MAX_ITEMS_PER_CONCEPT,
    ) -> None:
        self.params = params
        self.s_min = s_min
        self.max_items_per_concept = max_items_per_concept
        self._states: Dict[str, Tuple[float, float, float]] = {}

    def plan(
        self,
        concepts: Sequence[ConceptInfo],
        activities: Sequence[ActivityType],
        t_now: float,
        t_exam: float,
        minutes_budget: float,
        rng: random.Random,
    ) -> List[Tuple[str, ActivityType]]:
        if not concepts or not activities or t_exam <= t_now:
            return []
        shortest = min(a.minutes for a in activities)
        rem = float(minutes_budget)
        counts: Dict[str, int] = {c.concept_id: 0 for c in concepts}
        work_states: Dict[str, Tuple[float, float, float]] = dict(self._states)
        chosen: List[Tuple[str, ActivityType]] = []

        while rem >= shortest - 1e-12:
            act = _pick_default_activity(activities, rem)
            if act is None:
                break
            avail = [c for c in concepts if counts[c.concept_id] < self.max_items_per_concept]
            if not avail:
                break
            picked = min(
                avail,
                key=lambda c: (
                    round(m1_predict_entry(work_states.get(c.concept_id), t_now, self.params, self.s_min), 12),
                    counts[c.concept_id],
                    c.concept_id,
                ),
            )
            chosen.append((picked.concept_id, act))
            counts[picked.concept_id] += 1
            _, collapsed = expected_after_and_collapsed_state(
                work_states.get(picked.concept_id),
                act,
                t_now,
                t_exam,
                params=self.params,
                s_min=self.s_min,
            )
            work_states[picked.concept_id] = collapsed
            rem -= act.minutes
        return chosen

    def observe(self, obs: AnswerObs) -> None:
        self._states[obs.concept] = m1_step_entry(
            self._states.get(obs.concept),
            obs.t,
            obs.score,
            obs.hints_used,
            self.params,
            self.s_min,
        )


class P4WeightOnlyPolicy(SchedulingPolicy):
    """P4: Highest estimated exam weight first, ignoring learner state."""

    name: str = "P4_weight_only"

    def __init__(self, max_items_per_concept: int = DEFAULT_MAX_ITEMS_PER_CONCEPT) -> None:
        self.max_items_per_concept = max_items_per_concept

    def plan(
        self,
        concepts: Sequence[ConceptInfo],
        activities: Sequence[ActivityType],
        t_now: float,
        t_exam: float,
        minutes_budget: float,
        rng: random.Random,
    ) -> List[Tuple[str, ActivityType]]:
        if not concepts or not activities or t_exam <= t_now:
            return []
        shortest = min(a.minutes for a in activities)
        rem = float(minutes_budget)
        counts: Dict[str, int] = {c.concept_id: 0 for c in concepts}
        chosen: List[Tuple[str, ActivityType]] = []

        while rem >= shortest - 1e-12:
            act = _pick_default_activity(activities, rem)
            if act is None:
                break
            avail = [c for c in concepts if counts[c.concept_id] < self.max_items_per_concept]
            if not avail:
                break
            picked = min(
                avail,
                key=lambda c: (-round(c.weight, 12), counts[c.concept_id], c.concept_id),
            )
            chosen.append((picked.concept_id, act))
            counts[picked.concept_id] += 1
            rem -= act.minutes
        return chosen

    def observe(self, obs: AnswerObs) -> None:
        return None


class P5ExamAwarePolicy(SchedulingPolicy):
    """P5: Exam-aware greedy scheduler operating strictly on observed outcomes & noisy weights."""

    name: str = "P5_exam_aware"

    def __init__(
        self,
        params: BktForgetParams = DEFAULT_PARAMS,
        s_min: float = DEFAULT_S_MIN,
        max_items_per_concept: int = DEFAULT_MAX_ITEMS_PER_CONCEPT,
    ) -> None:
        self.params = params
        self.s_min = s_min
        self.max_items_per_concept = max_items_per_concept
        self._states: Dict[str, Tuple[float, float, float]] = {}

    def plan(
        self,
        concepts: Sequence[ConceptInfo],
        activities: Sequence[ActivityType],
        t_now: float,
        t_exam: float,
        minutes_budget: float,
        rng: random.Random,
    ) -> List[Tuple[str, ActivityType]]:
        act_by_name = {a.name: a for a in activities}
        dp = plan_day(
            self._states,
            concepts,
            activities=activities,
            t_now=t_now,
            t_exam=t_exam,
            minutes_budget=minutes_budget,
            params=self.params,
            s_min=self.s_min,
            max_items_per_concept=self.max_items_per_concept,
        )
        return [(item.concept_id, act_by_name[item.activity_name]) for item in dp.items]

    def observe(self, obs: AnswerObs) -> None:
        self._states[obs.concept] = m1_step_entry(
            self._states.get(obs.concept),
            obs.t,
            obs.score,
            obs.hints_used,
            self.params,
            self.s_min,
        )


class P5sExamAwarePolicy(SchedulingPolicy):
    """P5s: Exam-aware greedy scheduler with 3-paper weights shrunk toward uniform."""

    name: str = "P5s_exam_aware"

    def __init__(
        self,
        k: float = 0.0,
        marks_per_item: float = 5.0 / 3.0,
        params: BktForgetParams = DEFAULT_PARAMS,
        s_min: float = DEFAULT_S_MIN,
        max_items_per_concept: int = DEFAULT_MAX_ITEMS_PER_CONCEPT,
    ) -> None:
        self.k = float(k)
        self.marks_per_item = float(marks_per_item)
        self.params = params
        self.s_min = s_min
        self.max_items_per_concept = max_items_per_concept
        self._states: Dict[str, Tuple[float, float, float]] = {}

    def smoothed_concepts(self, concepts: Sequence[ConceptInfo]) -> Tuple[ConceptInfo, ...]:
        if self.k == 0.0 or not concepts:
            return tuple(concepts)
        counts = [c.weight / self.marks_per_item for c in concepts]
        total_marks = sum(c.weight for c in concepts)
        smoothed = shrink_weights(counts, self.k, total_marks=total_marks)
        return tuple(
            ConceptInfo(concept_id=c.concept_id, module=c.module, weight=w)
            for c, w in zip(concepts, smoothed)
        )

    def plan(
        self,
        concepts: Sequence[ConceptInfo],
        activities: Sequence[ActivityType],
        t_now: float,
        t_exam: float,
        minutes_budget: float,
        rng: random.Random,
    ) -> List[Tuple[str, ActivityType]]:
        act_by_name = {a.name: a for a in activities}
        dp = plan_day(
            self._states,
            self.smoothed_concepts(concepts),
            activities=activities,
            t_now=t_now,
            t_exam=t_exam,
            minutes_budget=minutes_budget,
            params=self.params,
            s_min=self.s_min,
            max_items_per_concept=self.max_items_per_concept,
        )
        return [(item.concept_id, act_by_name[item.activity_name]) for item in dp.items]

    def observe(self, obs: AnswerObs) -> None:
        self._states[obs.concept] = m1_step_entry(
            self._states.get(obs.concept),
            obs.t,
            obs.score,
            obs.hints_used,
            self.params,
            self.s_min,
        )


class P5uExamAwarePolicy(SchedulingPolicy):
    """P5u: Diagnostic exam-aware scheduler with fully uniform concept weights (k -> infinity)."""

    name: str = "P5u_exam_aware"

    def __init__(
        self,
        params: BktForgetParams = DEFAULT_PARAMS,
        s_min: float = DEFAULT_S_MIN,
        max_items_per_concept: int = DEFAULT_MAX_ITEMS_PER_CONCEPT,
    ) -> None:
        self.params = params
        self.s_min = s_min
        self.max_items_per_concept = max_items_per_concept
        self._states: Dict[str, Tuple[float, float, float]] = {}

    @staticmethod
    def uniform_concepts(concepts: Sequence[ConceptInfo]) -> Tuple[ConceptInfo, ...]:
        if not concepts:
            return ()
        total_marks = sum(c.weight for c in concepts)
        w = (total_marks if total_marks > 0.0 else 100.0) / float(len(concepts))
        return tuple(
            ConceptInfo(concept_id=c.concept_id, module=c.module, weight=w)
            for c in concepts
        )

    def plan(
        self,
        concepts: Sequence[ConceptInfo],
        activities: Sequence[ActivityType],
        t_now: float,
        t_exam: float,
        minutes_budget: float,
        rng: random.Random,
    ) -> List[Tuple[str, ActivityType]]:
        act_by_name = {a.name: a for a in activities}
        dp = plan_day(
            self._states,
            self.uniform_concepts(concepts),
            activities=activities,
            t_now=t_now,
            t_exam=t_exam,
            minutes_budget=minutes_budget,
            params=self.params,
            s_min=self.s_min,
            max_items_per_concept=self.max_items_per_concept,
        )
        return [(item.concept_id, act_by_name[item.activity_name]) for item in dp.items]

    def observe(self, obs: AnswerObs) -> None:
        self._states[obs.concept] = m1_step_entry(
            self._states.get(obs.concept),
            obs.t,
            obs.score,
            obs.hints_used,
            self.params,
            self.s_min,
        )


class P5eExamAwarePolicy(SchedulingPolicy):
    """P5e: Exam-aware scheduler with empirical-Bayes shrinkage k estimated from paper counts."""

    name: str = "P5e_exam_aware"

    def __init__(
        self,
        k_min: float = 0.0,
        k_max: float = DEFAULT_EB_K_MAX,
        marks_per_item: float = 5.0 / 3.0,
        params: BktForgetParams = DEFAULT_PARAMS,
        s_min: float = DEFAULT_S_MIN,
        max_items_per_concept: int = DEFAULT_MAX_ITEMS_PER_CONCEPT,
    ) -> None:
        self.k_min = float(k_min)
        self.k_max = float(k_max)
        self.marks_per_item = float(marks_per_item)
        self.params = params
        self.s_min = s_min
        self.max_items_per_concept = max_items_per_concept
        self._states: Dict[str, Tuple[float, float, float]] = {}

    def smoothed_concepts(self, concepts: Sequence[ConceptInfo]) -> Tuple[ConceptInfo, ...]:
        if not concepts:
            return ()
        counts = [c.weight / self.marks_per_item for c in concepts]
        k_hat = estimate_empirical_bayes_k(counts, k_min=self.k_min, k_max=self.k_max)
        total_marks = sum(c.weight for c in concepts)
        smoothed = shrink_weights(counts, k_hat, total_marks=total_marks)
        return tuple(
            ConceptInfo(concept_id=c.concept_id, module=c.module, weight=w)
            for c, w in zip(concepts, smoothed)
        )

    def plan(
        self,
        concepts: Sequence[ConceptInfo],
        activities: Sequence[ActivityType],
        t_now: float,
        t_exam: float,
        minutes_budget: float,
        rng: random.Random,
    ) -> List[Tuple[str, ActivityType]]:
        act_by_name = {a.name: a for a in activities}
        dp = plan_day(
            self._states,
            self.smoothed_concepts(concepts),
            activities=activities,
            t_now=t_now,
            t_exam=t_exam,
            minutes_budget=minutes_budget,
            params=self.params,
            s_min=self.s_min,
            max_items_per_concept=self.max_items_per_concept,
        )
        return [(item.concept_id, act_by_name[item.activity_name]) for item in dp.items]

    def observe(self, obs: AnswerObs) -> None:
        self._states[obs.concept] = m1_step_entry(
            self._states.get(obs.concept),
            obs.t,
            obs.score,
            obs.hints_used,
            self.params,
            self.s_min,
        )


def _clamp_param(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else (hi if val > hi else val)


def _perturb_params(
    base: BktForgetParams,
    misspec: str,
    learn_mult: float,
    forget_mult: float,
    rng: random.Random,
) -> BktForgetParams:
    if misspec == "none":
        factor = 1.0
    elif misspec == "moderate":
        factor = 1.5
    elif misspec == "severe":
        factor = 3.0
    else:
        raise ValueError(f"Unknown misspecification level: {misspec!r}")

    def _m(v: float) -> float:
        if factor == 1.0:
            return v
        return v * factor if rng.random() < 0.5 else v / factor

    p_init = _clamp_param(_m(base.p_init), 0.02, 0.88)
    p_learn = _clamp_param(_m(base.p_learn) * learn_mult, 0.01, 0.70)
    s_val = _clamp_param(_m(base.s), 0.01, 0.38)
    g_val = _clamp_param(_m(base.g), 0.01, 0.38)
    if s_val + g_val >= 0.85:
        scale = 0.80 / (s_val + g_val)
        s_val *= scale
        g_val *= scale
    s0_val = _clamp_param(_m(base.S0) / forget_mult, 0.5, 60.0)
    a_val = _clamp_param(_m(base.a) / forget_mult, 0.05, 10.0)
    f_val = _clamp_param(_m(base.f), 0.10, 0.95)

    return BktForgetParams(
        p_init=p_init,
        p_learn=p_learn,
        s=s_val,
        g=g_val,
        w_h=base.w_h,
        S0=s0_val,
        a=a_val,
        f=f_val,
    )


def generate_true_student_spec(
    cell: SimCellConfig,
    seed: int,
    assumed_params: BktForgetParams = DEFAULT_PARAMS,
) -> TrueStudentSpec:
    """Create a simulated student's ground-truth parameters, initial states, weights, and budgets."""
    rng = random.Random(seed)
    cids = [f"c_{i:02d}" for i in range(cell.n_concepts)]

    # 1. True weights summing to 100.0 marks
    if cell.weight_shape == "flat":
        raw_w = [1.0] * cell.n_concepts
    elif cell.weight_shape == "peaked":
        raw_w = [max(1e-4, rng.gammavariate(0.3, 1.0)) for _ in range(cell.n_concepts)]
    else:
        raise ValueError(f"Unknown weight_shape: {cell.weight_shape!r}")
    w_sum = sum(raw_w)
    true_weights = {cid: 100.0 * w / w_sum for cid, w in zip(cids, raw_w)}

    # 2. Weights estimated from 3 simulated past papers (20 items * 5 marks = 100 marks/paper)
    probs = [true_weights[cid] / 100.0 for cid in cids]
    counts = [0] * cell.n_concepts
    for _paper in range(3):
        picks = rng.choices(range(cell.n_concepts), weights=probs, k=20)
        for p_idx in picks:
            counts[p_idx] += 1
    est_concepts = tuple(
        ConceptInfo(
            concept_id=cid,
            module=f"Module {(idx % 5) + 1}",
            weight=(float(counts[idx]) * 5.0) / 3.0,
        )
        for idx, cid in enumerate(cids)
    )

    # 3. Student-level lognormal multipliers + per-concept parameter perturbation + random initial knowledge
    learn_mult = math.exp(rng.gauss(0.0, 0.35))
    forget_mult = math.exp(rng.gauss(0.0, 0.35))

    true_params_by_concept: Dict[str, BktForgetParams] = {}
    initial_states: Dict[str, Tuple[float, float, float]] = {}
    for cid in cids:
        tp = _perturb_params(assumed_params, cell.misspecification, learn_mult, forget_mult, rng)
        true_params_by_concept[cid] = tp
        m0 = clamp_prob(tp.p_init + rng.uniform(-0.15, 0.15), eps=0.02)
        initial_states[cid] = (m0, tp.S0, BASE_T)

    # 4. Daily budgets with zero-minute skip days (~15%)
    budgets: List[float] = []
    for _day in range(cell.days_left):
        if rng.random() < 0.15:
            budgets.append(0.0)
        else:
            budgets.append(round(max(4.0, cell.budget * rng.uniform(0.75, 1.25)), 1))

    t_exam = BASE_T + float(cell.days_left) * SECONDS_PER_DAY
    return TrueStudentSpec(
        true_params_by_concept=true_params_by_concept,
        initial_states=initial_states,
        true_weights=true_weights,
        estimated_weights=est_concepts,
        daily_budgets=tuple(budgets),
        t_start=BASE_T,
        t_exam=t_exam,
    )


def _oracle_plan_day(
    true_states: Dict[str, Tuple[float, float, float]],
    true_params_by_concept: Dict[str, BktForgetParams],
    true_weights: Dict[str, float],
    activities: Sequence[ActivityType],
    t_now: float,
    t_exam: float,
    minutes_budget: float,
    s_min: float = DEFAULT_S_MIN,
    max_items_per_concept: int = DEFAULT_MAX_ITEMS_PER_CONCEPT,
) -> List[Tuple[str, ActivityType]]:
    """Upper-bound oracle P6: uses exact per-concept true states, parameters, and weights."""
    if t_exam <= t_now or minutes_budget <= 0.0 or not activities:
        return []
    shortest = min(a.minutes for a in activities)
    if minutes_budget < shortest:
        return []

    work_states = dict(true_states)
    counts: Dict[str, int] = {cid: 0 for cid in true_weights}
    cands: Dict[str, List[Tuple[ActivityType, float, float, Tuple[float, float, float]]]] = {}

    def _refresh(cid: str) -> None:
        if counts[cid] >= max_items_per_concept:
            cands[cid] = []
            return
        st = work_states[cid]
        tp = true_params_by_concept[cid]
        w = true_weights[cid]
        p_bef = m1_predict_entry(st, t_exam, tp, s_min)
        rows = []
        for act in activities:
            p_aft, collapsed = expected_after_and_collapsed_state(
                st, act, t_now, t_exam, params=tp, s_min=s_min
            )
            dens = (w * (p_aft - p_bef)) / act.minutes
            rows.append((act, dens, -round(dens, 12), collapsed))
        cands[cid] = rows

    for cid in true_weights:
        _refresh(cid)

    rem = float(minutes_budget)
    chosen: List[Tuple[str, ActivityType]] = []
    while rem >= shortest - 1e-12:
        best_key = None
        best_pick = None
        for cid, rows in cands.items():
            for act, dens, key_dens, collapsed in rows:
                if act.minutes > rem + 1e-12 or dens <= 1e-6:
                    continue
                k = (key_dens, cid, act.minutes, act.name)
                if best_key is None or k < best_key:
                    best_key = k
                    best_pick = (cid, act, collapsed)
        if best_pick is None:
            break
        cid, act, collapsed = best_pick
        chosen.append((cid, act))
        counts[cid] += 1
        work_states[cid] = collapsed
        rem -= act.minutes
        _refresh(cid)

    return chosen


def _make_policy(
    policy_name: str,
    assumed_params: BktForgetParams,
    p5s_k: float = 0.0,
) -> SchedulingPolicy:
    if policy_name == "P0_random":
        return P0RandomPolicy()
    if policy_name == "P1_round_robin":
        return P1RoundRobinPolicy()
    if policy_name == "P2_lowest_mastery":
        return P2LowestMasteryPolicy()
    if policy_name == "P3_spaced_only":
        return P3SpacedOnlyPolicy(params=assumed_params)
    if policy_name == "P4_weight_only":
        return P4WeightOnlyPolicy()
    if policy_name == "P5_exam_aware":
        return P5ExamAwarePolicy(params=assumed_params)
    if policy_name == "P5s_exam_aware":
        return P5sExamAwarePolicy(k=p5s_k, params=assumed_params)
    if policy_name == "P5u_exam_aware":
        return P5uExamAwarePolicy(params=assumed_params)
    if policy_name == "P5e_exam_aware":
        return P5eExamAwarePolicy(params=assumed_params)
    raise ValueError(f"Unknown SchedulingPolicy name: {policy_name!r}")


def simulate_student_trajectory(
    spec: TrueStudentSpec,
    policy_name: str,
    seed: int,
    activities: Sequence[ActivityType] = DEFAULT_ACTIVITY_CATALOGUE,
    assumed_params: BktForgetParams = DEFAULT_PARAMS,
    s_min: float = DEFAULT_S_MIN,
    policy_factory: Optional[Callable[[], SchedulingPolicy]] = None,
    p5s_k: float = 0.0,
) -> Tuple[float, float]:
    """Simulate one student under a policy and return (expected_exam_score, sampled_exam_score)."""
    rng = random.Random(seed)
    true_states = dict(spec.initial_states)
    is_oracle = policy_name == "P6_oracle_exam_aware"
    policy: Optional[SchedulingPolicy] = None
    if not is_oracle:
        policy = (
            policy_factory()
            if policy_factory is not None
            else _make_policy(policy_name, assumed_params, p5s_k=p5s_k)
        )

    for day_idx, budget_d in enumerate(spec.daily_budgets):
        if budget_d <= 0.0:
            continue
        t_day = spec.t_start + float(day_idx) * SECONDS_PER_DAY
        if is_oracle:
            schedule = _oracle_plan_day(
                true_states,
                spec.true_params_by_concept,
                spec.true_weights,
                activities,
                t_day,
                spec.t_exam,
                budget_d,
                s_min=s_min,
            )
        else:
            assert policy is not None
            schedule = policy.plan(
                spec.estimated_weights,
                activities,
                t_day,
                spec.t_exam,
                budget_d,
                rng,
            )

        cur_t = t_day
        rem = budget_d
        for cid, act in schedule:
            if act.minutes > rem + 1e-12:
                break
            rem -= act.minutes
            tp = spec.true_params_by_concept[cid]
            dt_q_sec = (act.minutes * 60.0) / float(act.n_questions)
            for q_idx in range(act.n_questions):
                t_q = cur_t + float(q_idx + 1) * dt_q_sec
                p_true = m1_predict_entry(true_states[cid], t_q, tp, s_min)
                correct = rng.random() < p_true
                score = 1.0 if correct else 0.0
                true_states[cid] = m1_step_entry(true_states[cid], t_q, score, 0, tp, s_min)
                if policy is not None:
                    policy.observe(
                        AnswerObs(
                            student="sim",
                            concept=cid,
                            t=t_q,
                            score=score,
                            correct=correct,
                            hints_used=0,
                            source="QUIZ",
                            grader="DETERMINISTIC",
                        )
                    )
            cur_t += act.minutes * 60.0

    expected_score = 0.0
    sampled_score = 0.0
    for cid, w_true in spec.true_weights.items():
        tp = spec.true_params_by_concept[cid]
        p_ex = m1_predict_entry(true_states[cid], spec.t_exam, tp, s_min)
        expected_score += w_true * p_ex
        if rng.random() < p_ex:
            sampled_score += w_true

    return expected_score, sampled_score


def _percentile(sorted_vals: List[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = q * float(len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    frac = pos - float(lo)
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def bootstrap_mean_ci(
    values: Sequence[float],
    n_bootstrap: int = 1000,
    seed: int = 42,
) -> Tuple[float, float, float]:
    """Return (mean, 2.5th pct, 97.5th pct) over student values."""
    vals = [float(v) for v in values]
    n = len(vals)
    if n == 0:
        return 0.0, 0.0, 0.0
    mean_v = sum(vals) / float(n)
    if n == 1 or n_bootstrap <= 0:
        return mean_v, mean_v, mean_v

    rng = random.Random(seed)
    means: List[float] = []
    for _ in range(n_bootstrap):
        s = 0.0
        for _j in range(n):
            s += vals[rng.randrange(n)]
        means.append(s / float(n))
    means.sort()
    return mean_v, _percentile(means, 0.025), _percentile(means, 0.975)


def simulate_cell(
    cell: SimCellConfig,
    *,
    n_students: int = 300,
    seed: int = 42,
    strongest_baseline: str = "P3_spaced_only",
    n_bootstrap: int = 1000,
    policies: Sequence[str] = POLICY_NAMES,
    activities: Sequence[ActivityType] = DEFAULT_ACTIVITY_CATALOGUE,
    assumed_params: BktForgetParams = DEFAULT_PARAMS,
    p5s_k: float = 0.0,
) -> Dict[str, Any]:
    """Run paired student simulations for one grid cell and compute CIs + paired diffs."""
    scores_by_policy: Dict[str, List[float]] = {p: [] for p in policies}
    sampled_by_policy: Dict[str, List[float]] = {p: [] for p in policies}

    for s_idx in range(n_students):
        stu_seed = seed + s_idx
        spec = generate_true_student_spec(cell, seed=stu_seed, assumed_params=assumed_params)
        for p_idx, p_name in enumerate(policies):
            exp_s, samp_s = simulate_student_trajectory(
                spec,
                p_name,
                seed=stu_seed * 31 + p_idx + 1,
                activities=activities,
                assumed_params=assumed_params,
                p5s_k=p5s_k,
            )
            scores_by_policy[p_name].append(exp_s)
            sampled_by_policy[p_name].append(samp_s)

    policy_stats: Dict[str, Dict[str, float]] = {}
    paired_vs_strongest: Dict[str, Dict[str, float]] = {}

    ref_vals = scores_by_policy.get(strongest_baseline)
    for p_idx, p_name in enumerate(policies):
        mean_v, lo, hi = bootstrap_mean_ci(
            scores_by_policy[p_name], n_bootstrap=n_bootstrap, seed=seed + 5000 + p_idx
        )
        samp_mean = sum(sampled_by_policy[p_name]) / float(max(1, n_students))
        policy_stats[p_name] = {
            "mean": round(mean_v, 4),
            "ci_low": round(lo, 4),
            "ci_high": round(hi, 4),
            "sampled_mean": round(samp_mean, 4),
        }
        if ref_vals is not None:
            diffs = [a - b for a, b in zip(scores_by_policy[p_name], ref_vals)]
            dm, dlo, dhi = bootstrap_mean_ci(
                diffs, n_bootstrap=n_bootstrap, seed=seed + 9000 + p_idx
            )
            paired_vs_strongest[p_name] = {
                "diff_mean": round(dm, 4),
                "ci_low": round(dlo, 4),
                "ci_high": round(dhi, 4),
            }

    p5_diffs = (
        [a - b for a, b in zip(scores_by_policy["P5_exam_aware"], ref_vals)]
        if ("P5_exam_aware" in scores_by_policy and ref_vals is not None)
        else []
    )

    out: Dict[str, Any] = {
        "cell": asdict(cell),
        "n_students": n_students,
        "strongest_baseline": strongest_baseline,
        "policies": policy_stats,
        "paired_vs_strongest": paired_vs_strongest,
        "p5_student_diffs": p5_diffs,
    }
    if "P5s_exam_aware" in scores_by_policy and ref_vals is not None:
        out["p5s_student_diffs"] = [a - b for a, b in zip(scores_by_policy["P5s_exam_aware"], ref_vals)]
    return out


def calibrate_strongest_baseline(
    calibration_seed: int = 9001,
    n_students_per_cell: int = 60,
    assumed_params: BktForgetParams = DEFAULT_PARAMS,
) -> Tuple[str, Dict[str, float]]:
    """Select strongest baseline among P0..P4 on a separate calibration seed set."""
    cal_cells = [
        SimCellConfig(days_left=d, budget=b, n_concepts=nc, weight_shape=ws, misspecification="moderate")
        for d in (7, 14, 30)
        for b in (20.0, 45.0, 90.0)
        for nc in (20, 40)
        for ws in ("flat", "peaked")
    ]
    totals: Dict[str, float] = {b: 0.0 for b in BASELINE_POLICY_NAMES}
    for idx, cell in enumerate(cal_cells):
        res = simulate_cell(
            cell,
            n_students=n_students_per_cell,
            seed=calibration_seed + 1000 * idx,
            strongest_baseline="P3_spaced_only",
            n_bootstrap=0,
            policies=BASELINE_POLICY_NAMES,
            assumed_params=assumed_params,
        )
        for b in BASELINE_POLICY_NAMES:
            totals[b] += res["policies"][b]["mean"]

    means = {b: round(totals[b] / float(len(cal_cells)), 4) for b in BASELINE_POLICY_NAMES}
    strongest = max(means.keys(), key=lambda b: means[b])
    return strongest, means


def build_experiment_grid() -> List[SimCellConfig]:
    """Return the full 108-cell experiment grid from C3."""
    return [
        SimCellConfig(
            days_left=d,
            budget=b,
            n_concepts=nc,
            weight_shape=ws,
            misspecification=ms,
        )
        for ms in ("none", "moderate", "severe")
        for d in (7, 14, 30)
        for b in (20.0, 45.0, 90.0)
        for nc in (20, 40)
        for ws in ("flat", "peaked")
    ]


def _worker_run_cell(args: Tuple[int, SimCellConfig, int, int, str, int]) -> Dict[str, Any]:
    cell_idx, cell, n_students, base_seed, strongest_baseline, n_bootstrap = args
    return simulate_cell(
        cell,
        n_students=n_students,
        seed=base_seed + 10000 * cell_idx,
        strongest_baseline=strongest_baseline,
        n_bootstrap=n_bootstrap,
    )


def run_experiment_grid(
    *,
    n_students: int = 300,
    eval_seed: int = 42,
    calibration_seed: int = 9001,
    n_bootstrap: int = 1000,
    max_workers: int = 6,
    cells: Optional[Sequence[SimCellConfig]] = None,
) -> Dict[str, Any]:
    """Run calibration + full simulation grid and aggregate factor summaries and criterion."""
    strongest_baseline, calibration_means = calibrate_strongest_baseline(
        calibration_seed=calibration_seed
    )
    target_cells = list(cells) if cells is not None else build_experiment_grid()
    tasks = [
        (idx, cell, n_students, eval_seed, strongest_baseline, n_bootstrap)
        for idx, cell in enumerate(target_cells)
    ]

    if max_workers > 1 and len(tasks) > 1:
        with ProcessPoolExecutor(max_workers=max_workers) as pool:
            cell_results = list(pool.map(_worker_run_cell, tasks))
    else:
        cell_results = [_worker_run_cell(t) for t in tasks]

    # Aggregate moderate-misspecification pooled paired advantage via stratified student bootstrap
    mod_cells = [r for r in cell_results if r["cell"]["misspecification"] == "moderate"]
    mod_rng = random.Random(eval_seed + 77777)
    if mod_cells:
        mod_point = sum(r["paired_vs_strongest"]["P5_exam_aware"]["diff_mean"] for r in mod_cells) / float(len(mod_cells))
        boot_vals: List[float] = []
        n_mod = len(mod_cells)
        for _ in range(n_bootstrap):
            rep_sum = 0.0
            for r in mod_cells:
                diffs = r["p5_student_diffs"]
                n_s = len(diffs)
                s_sum = 0.0
                for _j in range(n_s):
                    s_sum += diffs[mod_rng.randrange(n_s)]
                rep_sum += s_sum / float(n_s)
            boot_vals.append(rep_sum / float(n_mod))
        boot_vals.sort()
        mod_ci_lo = _percentile(boot_vals, 0.025)
        mod_ci_hi = _percentile(boot_vals, 0.975)
    else:
        mod_point, mod_ci_lo, mod_ci_hi = 0.0, 0.0, 0.0

    # Identify every cell where P5 is significantly worse than strongest baseline (95% CI < 0)
    losing_cells = [
        {
            **r["cell"],
            **r["paired_vs_strongest"]["P5_exam_aware"],
        }
        for r in cell_results
        if r["paired_vs_strongest"]["P5_exam_aware"]["ci_high"] < 0.0
    ]

    # Summary by factor level
    factor_summary: Dict[str, Dict[str, Dict[str, float]]] = {}
    for factor in ("days_left", "budget", "n_concepts", "weight_shape", "misspecification"):
        groups: Dict[str, List[float]] = {}
        win_counts: Dict[str, int] = {}
        loss_counts: Dict[str, int] = {}
        for r in cell_results:
            lvl = str(r["cell"][factor])
            d = r["paired_vs_strongest"]["P5_exam_aware"]["diff_mean"]
            ci_lo = r["paired_vs_strongest"]["P5_exam_aware"]["ci_low"]
            ci_hi = r["paired_vs_strongest"]["P5_exam_aware"]["ci_high"]
            groups.setdefault(lvl, []).append(d)
            win_counts[lvl] = win_counts.get(lvl, 0) + (1 if ci_lo > 0.0 else 0)
            loss_counts[lvl] = loss_counts.get(lvl, 0) + (1 if ci_hi < 0.0 else 0)

        factor_summary[factor] = {}
        for lvl, vals in groups.items():
            factor_summary[factor][lvl] = {
                "mean_advantage": round(sum(vals) / float(len(vals)), 4),
                "min_advantage": round(min(vals), 4),
                "max_advantage": round(max(vals), 4),
                "n_cells": len(vals),
                "n_sig_wins": win_counts[lvl],
                "n_sig_losses": loss_counts[lvl],
            }

    loss_share = float(len(losing_cells)) / float(max(1, len(cell_results)))
    criterion_passed = (mod_ci_lo > 0.0) and (loss_share <= 0.25)

    # Strip per-student raw diffs before serialization
    clean_cells = [{k: v for k, v in r.items() if k != "p5_student_diffs"} for r in cell_results]

    return {
        "eval_seed": eval_seed,
        "calibration_seed": calibration_seed,
        "n_students_per_cell": n_students,
        "n_bootstrap": n_bootstrap,
        "n_cells": len(cell_results),
        "strongest_baseline": strongest_baseline,
        "calibration_baseline_means": calibration_means,
        "moderate_pooled_advantage": {
            "mean": round(mod_point, 4),
            "ci_low": round(mod_ci_lo, 4),
            "ci_high": round(mod_ci_hi, 4),
        },
        "n_losing_cells": len(losing_cells),
        "losing_cell_share": round(loss_share, 4),
        "pre_registered_criterion_passed": criterion_passed,
        "factor_summary": factor_summary,
        "losing_cells": losing_cells,
        "cells": clean_cells,
    }


def _worker_calibrate_k_cell(
    args: Tuple[int, SimCellConfig, int, int, str, Tuple[float, ...]],
) -> Dict[float, float]:
    idx, cell, n_students, calibration_seed, strongest_baseline, k_candidates = args
    cell_seed = calibration_seed + 1000 * idx
    ref_sum = 0.0
    p5s_sums: Dict[float, float] = {k: 0.0 for k in k_candidates}
    for s_idx in range(n_students):
        stu_seed = cell_seed + s_idx
        spec = generate_true_student_spec(cell, seed=stu_seed)
        ref_exp, _ = simulate_student_trajectory(
            spec, strongest_baseline, seed=stu_seed * 31 + 1
        )
        ref_sum += ref_exp
        for k_idx, k_val in enumerate(k_candidates):
            exp_s, _ = simulate_student_trajectory(
                spec, "P5s_exam_aware", seed=stu_seed * 31 + 10 + k_idx, p5s_k=k_val
            )
            p5s_sums[k_val] += exp_s
    return {
        k_val: (p5s_sums[k_val] - ref_sum) / float(max(1, n_students))
        for k_val in k_candidates
    }


def calibrate_p5s_k(
    calibration_seed: int = 9001,
    k_candidates: Sequence[float] = (0, 1, 2, 4, 8),
    n_students_per_cell: int = 60,
    strongest_baseline: Optional[str] = None,
    max_workers: int = 6,
) -> Tuple[float, Dict[str, float], str, Dict[str, float]]:
    """Select P5s shrinkage parameter k maximizing moderate-misspecification advantage on calibration_seed ONLY."""
    cal_baseline_means: Dict[str, float] = {}
    if strongest_baseline is None:
        strongest_baseline, cal_baseline_means = calibrate_strongest_baseline(
            calibration_seed=calibration_seed,
            n_students_per_cell=n_students_per_cell,
        )

    cal_cells = [
        SimCellConfig(days_left=d, budget=b, n_concepts=nc, weight_shape=ws, misspecification="moderate")
        for d in (7, 14, 30)
        for b in (20.0, 45.0, 90.0)
        for nc in (20, 40)
        for ws in ("flat", "peaked")
    ]
    k_tuple = tuple(float(k) for k in k_candidates)
    tasks = [
        (idx, cell, n_students_per_cell, calibration_seed, strongest_baseline, k_tuple)
        for idx, cell in enumerate(cal_cells)
    ]

    if max_workers > 1 and len(tasks) > 1:
        with ProcessPoolExecutor(max_workers=max_workers) as pool:
            per_cell_advs = list(pool.map(_worker_calibrate_k_cell, tasks))
    else:
        per_cell_advs = [_worker_calibrate_k_cell(t) for t in tasks]

    adv_by_k: Dict[str, float] = {}
    best_k = k_tuple[0]
    best_adv = -1e18
    for k_val in k_tuple:
        mean_adv = sum(row[k_val] for row in per_cell_advs) / float(len(per_cell_advs))
        k_label = str(int(k_val)) if k_val.is_integer() else str(k_val)
        adv_by_k[k_label] = round(mean_adv, 4)
        if mean_adv > best_adv + 1e-12:
            best_adv = mean_adv
            best_k = k_val

    return best_k, adv_by_k, strongest_baseline, cal_baseline_means


def _worker_run_amended_cell(
    args: Tuple[int, SimCellConfig, int, int, str, int, float],
) -> Dict[str, Any]:
    cell_idx, cell, n_students, base_seed, strongest_baseline, n_bootstrap, p5s_k = args
    return simulate_cell(
        cell,
        n_students=n_students,
        seed=base_seed + 10000 * cell_idx,
        strongest_baseline=strongest_baseline,
        n_bootstrap=n_bootstrap,
        policies=AMENDED_POLICY_NAMES,
        p5s_k=p5s_k,
    )


def _summarize_policy_grid(
    cell_results: Sequence[Dict[str, Any]],
    policy_key: str,
    diffs_field: str,
    eval_seed: int,
    n_bootstrap: int,
) -> Dict[str, Any]:
    mod_cells = [r for r in cell_results if r["cell"]["misspecification"] == "moderate"]
    mod_rng = random.Random(eval_seed + 77777)
    if mod_cells:
        mod_point = sum(
            r["paired_vs_strongest"][policy_key]["diff_mean"] for r in mod_cells
        ) / float(len(mod_cells))
        boot_vals: List[float] = []
        n_mod = len(mod_cells)
        for _ in range(n_bootstrap):
            rep_sum = 0.0
            for r in mod_cells:
                diffs = r[diffs_field]
                n_s = len(diffs)
                s_sum = 0.0
                for _j in range(n_s):
                    s_sum += diffs[mod_rng.randrange(n_s)]
                rep_sum += s_sum / float(n_s)
            boot_vals.append(rep_sum / float(n_mod))
        boot_vals.sort()
        mod_ci_lo = _percentile(boot_vals, 0.025)
        mod_ci_hi = _percentile(boot_vals, 0.975)
    else:
        mod_point, mod_ci_lo, mod_ci_hi = 0.0, 0.0, 0.0

    losing_cells = [
        {
            **r["cell"],
            **r["paired_vs_strongest"][policy_key],
        }
        for r in cell_results
        if r["paired_vs_strongest"][policy_key]["ci_high"] < 0.0
    ]

    factor_summary: Dict[str, Dict[str, Dict[str, float]]] = {}
    for factor in ("days_left", "budget", "n_concepts", "weight_shape", "misspecification"):
        groups: Dict[str, List[float]] = {}
        win_counts: Dict[str, int] = {}
        loss_counts: Dict[str, int] = {}
        for r in cell_results:
            lvl = str(r["cell"][factor])
            d = r["paired_vs_strongest"][policy_key]["diff_mean"]
            ci_lo = r["paired_vs_strongest"][policy_key]["ci_low"]
            ci_hi = r["paired_vs_strongest"][policy_key]["ci_high"]
            groups.setdefault(lvl, []).append(d)
            win_counts[lvl] = win_counts.get(lvl, 0) + (1 if ci_lo > 0.0 else 0)
            loss_counts[lvl] = loss_counts.get(lvl, 0) + (1 if ci_hi < 0.0 else 0)

        factor_summary[factor] = {}
        for lvl, vals in groups.items():
            factor_summary[factor][lvl] = {
                "mean_advantage": round(sum(vals) / float(len(vals)), 4),
                "min_advantage": round(min(vals), 4),
                "max_advantage": round(max(vals), 4),
                "n_cells": len(vals),
                "n_sig_wins": win_counts[lvl],
                "n_sig_losses": loss_counts[lvl],
            }

    loss_share = float(len(losing_cells)) / float(max(1, len(cell_results)))
    criterion_passed = (mod_ci_lo > 0.0) and (loss_share <= 0.25)
    return {
        "moderate_pooled_advantage": {
            "mean": round(mod_point, 4),
            "ci_low": round(mod_ci_lo, 4),
            "ci_high": round(mod_ci_hi, 4),
        },
        "n_losing_cells": len(losing_cells),
        "losing_cell_share": round(loss_share, 4),
        "criterion_passed": criterion_passed,
        "factor_summary": factor_summary,
        "losing_cells": losing_cells,
    }


def run_amended_experiment_grid(
    *,
    n_students: int = 300,
    eval_seed: int = 9003,
    calibration_seed: int = 9001,
    calibration_students_per_cell: int = 60,
    k_candidates: Sequence[float] = (0, 1, 2, 4, 8),
    n_bootstrap: int = 1000,
    max_workers: int = 6,
    cells: Optional[Sequence[SimCellConfig]] = None,
) -> Dict[str, Any]:
    """Run Amendment 1: calibrate k on calibration_seed, then evaluate P5 & P5s on fresh eval_seed."""
    strongest_baseline, calibration_means = calibrate_strongest_baseline(
        calibration_seed=calibration_seed,
        n_students_per_cell=calibration_students_per_cell,
    )
    chosen_k, k_calibration_table, _, _ = calibrate_p5s_k(
        calibration_seed=calibration_seed,
        k_candidates=k_candidates,
        n_students_per_cell=calibration_students_per_cell,
        strongest_baseline=strongest_baseline,
        max_workers=max_workers,
    )

    target_cells = list(cells) if cells is not None else build_experiment_grid()
    tasks = [
        (idx, cell, n_students, eval_seed, strongest_baseline, n_bootstrap, chosen_k)
        for idx, cell in enumerate(target_cells)
    ]

    if max_workers > 1 and len(tasks) > 1:
        with ProcessPoolExecutor(max_workers=max_workers) as pool:
            cell_results = list(pool.map(_worker_run_amended_cell, tasks))
    else:
        cell_results = [_worker_run_amended_cell(t) for t in tasks]

    p5_summary = _summarize_policy_grid(
        cell_results, "P5_exam_aware", "p5_student_diffs", eval_seed, n_bootstrap
    )
    p5s_summary = _summarize_policy_grid(
        cell_results, "P5s_exam_aware", "p5s_student_diffs", eval_seed, n_bootstrap
    )

    clean_cells = [
        {k: v for k, v in r.items() if k not in ("p5_student_diffs", "p5s_student_diffs")}
        for r in cell_results
    ]

    return {
        "eval_seed": eval_seed,
        "calibration_seed": calibration_seed,
        "calibration_students_per_cell": calibration_students_per_cell,
        "n_students_per_cell": n_students,
        "n_bootstrap": n_bootstrap,
        "n_cells": len(cell_results),
        "strongest_baseline": strongest_baseline,
        "calibration_baseline_means": calibration_means,
        "chosen_k": chosen_k,
        "k_calibration_table": k_calibration_table,
        "P5_raw": p5_summary,
        "P5s_smoothed": p5s_summary,
        "cells": clean_cells,
    }


def _count_p3_day_cap_blocked(
    states: Dict[str, Tuple[float, float, float]],
    concepts: Sequence[ConceptInfo],
    activities: Sequence[ActivityType],
    t_day: float,
    t_exam: float,
    minutes_budget: float,
    params: BktForgetParams,
    s_min: float,
    max_items_per_concept: int,
) -> int:
    if not concepts or not activities or t_exam <= t_day or minutes_budget <= 0.0:
        return 0
    shortest = min(a.minutes for a in activities)
    rem = float(minutes_budget)
    counts: Dict[str, int] = {c.concept_id: 0 for c in concepts}
    work_states = dict(states)
    blocked = 0

    while rem >= shortest - 1e-12:
        act = _pick_default_activity(activities, rem)
        if act is None:
            break
        uncapped_pick = min(
            concepts,
            key=lambda c: (
                round(m1_predict_entry(work_states.get(c.concept_id), t_day, params, s_min), 12),
                counts[c.concept_id],
                c.concept_id,
            ),
        )
        avail = [c for c in concepts if counts[c.concept_id] < max_items_per_concept]
        if not avail:
            blocked += 1
            picked = uncapped_pick
        else:
            picked = min(
                avail,
                key=lambda c: (
                    round(m1_predict_entry(work_states.get(c.concept_id), t_day, params, s_min), 12),
                    counts[c.concept_id],
                    c.concept_id,
                ),
            )
            if counts[uncapped_pick.concept_id] >= max_items_per_concept and uncapped_pick.concept_id != picked.concept_id:
                blocked += 1
        counts[picked.concept_id] += 1
        _, collapsed = expected_after_and_collapsed_state(
            work_states.get(picked.concept_id),
            act,
            t_day,
            t_exam,
            params=params,
            s_min=s_min,
        )
        work_states[picked.concept_id] = collapsed
        rem -= act.minutes
    return blocked


def _count_exam_aware_day_cap_blocked(
    states: Dict[str, Tuple[float, float, float]],
    concepts: Sequence[ConceptInfo],
    activities: Sequence[ActivityType],
    t_day: float,
    t_exam: float,
    minutes_budget: float,
    params: BktForgetParams,
    s_min: float,
    max_items_per_concept: int,
    min_value_density: float = 1e-6,
) -> int:
    if not concepts or not activities or t_exam <= t_day or minutes_budget <= 0.0:
        return 0
    shortest = min(a.minutes for a in activities)
    if minutes_budget < shortest:
        return 0
    total_w = sum(c.weight for c in concepts)
    if total_w <= 0.0:
        eff_w = {c.concept_id: 1.0 / float(len(concepts)) for c in concepts}
    else:
        eff_w = {c.concept_id: float(c.weight) for c in concepts}

    work_states = dict(states)
    counts: Dict[str, int] = {c.concept_id: 0 for c in concepts}
    rem = float(minutes_budget)
    blocked = 0

    act_eval_memo: Dict[Tuple[Optional[Tuple[float, float, float]], str], Tuple[float, float, Tuple[float, float, float]]] = {}
    cached_cands: Dict[str, List[Tuple[ActivityType, Tuple[float, str, float, str], Tuple[float, float, float]]]] = {}

    def _refresh(cid: str) -> None:
        w = eff_w[cid]
        if w <= 0.0:
            cached_cands[cid] = []
            return
        st = work_states.get(cid)
        rows = []
        for act in activities:
            mkey = (st, act.name)
            cached = act_eval_memo.get(mkey)
            if cached is None:
                p_bef = m1_predict_entry(st, t_exam, params, s_min)
                p_aft, collapsed = expected_after_and_collapsed_state(
                    st, act, t_day, t_exam, params=params, s_min=s_min
                )
                cached = (p_bef, p_aft, collapsed)
                act_eval_memo[mkey] = cached
            else:
                p_bef, p_aft, collapsed = cached
            dens = (w * (p_aft - p_bef)) / act.minutes
            if dens <= min_value_density:
                continue
            rows.append((act, (-round(dens, 12), cid, act.minutes, act.name), collapsed))
        cached_cands[cid] = rows

    for c in concepts:
        _refresh(c.concept_id)

    while rem >= shortest - 1e-12:
        best_uncapped_key = None
        best_uncapped = None
        best_capped_key = None
        best_capped = None

        for cid, rows in cached_cands.items():
            if not rows:
                continue
            uncapped_allowed = True
            capped_allowed = counts[cid] < max_items_per_concept
            for act, key, collapsed in rows:
                if act.minutes > rem + 1e-12:
                    continue
                if uncapped_allowed and (best_uncapped_key is None or key < best_uncapped_key):
                    best_uncapped_key = key
                    best_uncapped = (cid, act, collapsed)
                if capped_allowed and (best_capped_key is None or key < best_capped_key):
                    best_capped_key = key
                    best_capped = (cid, act, collapsed)

        if best_uncapped is None:
            break
        if best_capped is None:
            blocked += 1
            cid_p, act_p, col_p = best_uncapped
        else:
            if best_uncapped[0] != best_capped[0] and counts[best_uncapped[0]] >= max_items_per_concept:
                blocked += 1
            cid_p, act_p, col_p = best_capped
        counts[cid_p] += 1
        work_states[cid_p] = col_p
        rem -= act_p.minutes
        _refresh(cid_p)

    return blocked


def _worker_budget90_cell(
    args: Tuple[int, SimCellConfig, int, int, float],
) -> Dict[str, Any]:
    cell_idx, cell, n_students, base_seed, p5s_k = args
    cell_seed = base_seed + 10000 * cell_idx
    diag_policies = ("P3_spaced_only", "P5_exam_aware", "P5s_exam_aware")
    cov_sums: Dict[str, float] = {p: 0.0 for p in diag_policies}
    blk_sums: Dict[str, float] = {p: 0.0 for p in diag_policies}

    for s_idx in range(n_students):
        stu_seed = cell_seed + s_idx
        spec = generate_true_student_spec(cell, seed=stu_seed)
        n_c = float(len(spec.true_weights))

        for p_idx, p_name in enumerate(diag_policies):
            # Keep same trajectory RNG offset as AMENDED_POLICY_NAMES for exact comparability
            traj_seed = stu_seed * 31 + AMENDED_POLICY_NAMES.index(p_name) + 1
            rng = random.Random(traj_seed)
            true_states = dict(spec.initial_states)
            policy = _make_policy(p_name, DEFAULT_PARAMS, p5s_k=p5s_k)
            practiced: set[str] = set()
            blocked_total = 0

            for day_idx, budget_d in enumerate(spec.daily_budgets):
                if budget_d <= 0.0:
                    continue
                t_day = spec.t_start + float(day_idx) * SECONDS_PER_DAY
                if p_name == "P3_spaced_only":
                    assert isinstance(policy, P3SpacedOnlyPolicy)
                    blocked_total += _count_p3_day_cap_blocked(
                        policy._states,
                        spec.estimated_weights,
                        DEFAULT_ACTIVITY_CATALOGUE,
                        t_day,
                        spec.t_exam,
                        budget_d,
                        DEFAULT_PARAMS,
                        DEFAULT_S_MIN,
                        DEFAULT_MAX_ITEMS_PER_CONCEPT,
                    )
                elif p_name == "P5_exam_aware":
                    assert isinstance(policy, P5ExamAwarePolicy)
                    blocked_total += _count_exam_aware_day_cap_blocked(
                        policy._states,
                        spec.estimated_weights,
                        DEFAULT_ACTIVITY_CATALOGUE,
                        t_day,
                        spec.t_exam,
                        budget_d,
                        DEFAULT_PARAMS,
                        DEFAULT_S_MIN,
                        DEFAULT_MAX_ITEMS_PER_CONCEPT,
                    )
                else:
                    assert isinstance(policy, P5sExamAwarePolicy)
                    blocked_total += _count_exam_aware_day_cap_blocked(
                        policy._states,
                        policy.smoothed_concepts(spec.estimated_weights),
                        DEFAULT_ACTIVITY_CATALOGUE,
                        t_day,
                        spec.t_exam,
                        budget_d,
                        DEFAULT_PARAMS,
                        DEFAULT_S_MIN,
                        DEFAULT_MAX_ITEMS_PER_CONCEPT,
                    )

                schedule = policy.plan(
                    spec.estimated_weights,
                    DEFAULT_ACTIVITY_CATALOGUE,
                    t_day,
                    spec.t_exam,
                    budget_d,
                    rng,
                )
                cur_t = t_day
                rem = budget_d
                for cid, act in schedule:
                    if act.minutes > rem + 1e-12:
                        break
                    rem -= act.minutes
                    practiced.add(cid)
                    tp = spec.true_params_by_concept[cid]
                    dt_q_sec = (act.minutes * 60.0) / float(act.n_questions)
                    for q_idx in range(act.n_questions):
                        t_q = cur_t + float(q_idx + 1) * dt_q_sec
                        p_true = m1_predict_entry(true_states[cid], t_q, tp, DEFAULT_S_MIN)
                        correct = rng.random() < p_true
                        score = 1.0 if correct else 0.0
                        true_states[cid] = m1_step_entry(true_states[cid], t_q, score, 0, tp, DEFAULT_S_MIN)
                        policy.observe(
                            AnswerObs(
                                student="sim",
                                concept=cid,
                                t=t_q,
                                score=score,
                                correct=correct,
                                hints_used=0,
                                source="QUIZ",
                                grader="DETERMINISTIC",
                            )
                        )
                    cur_t += act.minutes * 60.0

            cov_sums[p_name] += float(len(practiced)) / n_c
            blk_sums[p_name] += float(blocked_total)

    return {
        "cell": asdict(cell),
        "coverage": {p: cov_sums[p] / float(n_students) for p in diag_policies},
        "cap_blocked": {p: blk_sums[p] / float(n_students) for p in diag_policies},
    }


def compute_budget90_diagnostics(
    *,
    p5s_k: float,
    eval_seed: int = 9003,
    n_students: int = 300,
    max_workers: int = 6,
) -> Dict[str, Any]:
    """Compute budget=90 coverage and per-concept cap blocking diagnostics for P3, P5, and P5s."""
    grid = build_experiment_grid()
    tasks = [
        (idx, cell, n_students, eval_seed, p5s_k)
        for idx, cell in enumerate(grid)
        if abs(cell.budget - 90.0) < 1e-9
    ]

    if max_workers > 1 and len(tasks) > 1:
        with ProcessPoolExecutor(max_workers=max_workers) as pool:
            rows = list(pool.map(_worker_budget90_cell, tasks))
    else:
        rows = [_worker_budget90_cell(t) for t in tasks]

    diag_policies = ("P3_spaced_only", "P5_exam_aware", "P5s_exam_aware")
    overall: Dict[str, Dict[str, float]] = {}
    by_shape: Dict[str, Dict[str, Dict[str, float]]] = {}

    for p in diag_policies:
        overall[p] = {
            "mean_concepts_practiced_frac": round(
                sum(r["coverage"][p] for r in rows) / float(len(rows)), 4
            ),
            "mean_cap_blocked_items": round(
                sum(r["cap_blocked"][p] for r in rows) / float(len(rows)), 4
            ),
        }

    for ws in ("flat", "peaked"):
        ws_rows = [r for r in rows if r["cell"]["weight_shape"] == ws]
        by_shape[ws] = {}
        for p in diag_policies:
            by_shape[ws][p] = {
                "mean_concepts_practiced_frac": round(
                    sum(r["coverage"][p] for r in ws_rows) / float(len(ws_rows)), 4
                ),
                "mean_cap_blocked_items": round(
                    sum(r["cap_blocked"][p] for r in ws_rows) / float(len(ws_rows)), 4
                ),
            }

    return {
        "eval_seed": eval_seed,
        "p5s_k": p5s_k,
        "n_budget90_cells": len(rows),
        "n_students_per_cell": n_students,
        "overall": overall,
        "by_weight_shape": by_shape,
    }


P5U_DIAG_POLICIES: Tuple[str, ...] = (
    "P3_spaced_only",
    "P5_exam_aware",
    "P5s_exam_aware",
    "P5u_exam_aware",
)


def _worker_p5u_diag_cell(
    args: Tuple[int, SimCellConfig, int, int, int, float],
) -> Dict[str, Any]:
    cell_idx, cell, n_students, base_seed, n_bootstrap, p5s_k = args
    return simulate_cell(
        cell,
        n_students=n_students,
        seed=base_seed + 10000 * cell_idx,
        strongest_baseline="P3_spaced_only",
        n_bootstrap=n_bootstrap,
        policies=P5U_DIAG_POLICIES,
        p5s_k=p5s_k,
    )


def run_p5u_diagnostic(
    *,
    eval_seed: int = 9003,
    n_students: int = 300,
    n_bootstrap: int = 1000,
    p5s_k: float = 8.0,
    max_workers: int = 6,
) -> Dict[str, Any]:
    """Run A1 diagnostic comparing P3, P5, P5s(k), and P5u on eval_seed split by flat vs peaked."""
    target_cells = build_experiment_grid()
    tasks = [
        (idx, cell, n_students, eval_seed, n_bootstrap, p5s_k)
        for idx, cell in enumerate(target_cells)
    ]
    if max_workers > 1 and len(tasks) > 1:
        with ProcessPoolExecutor(max_workers=max_workers) as pool:
            cell_results = list(pool.map(_worker_p5u_diag_cell, tasks))
    else:
        cell_results = [_worker_p5u_diag_cell(t) for t in tasks]

    by_weight_shape: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for ws in ("flat", "peaked"):
        ws_cells = [r for r in cell_results if r["cell"]["weight_shape"] == ws]
        by_weight_shape[ws] = {}
        for p_name in ("P5_exam_aware", "P5s_exam_aware", "P5u_exam_aware"):
            diffs = [r["paired_vs_strongest"][p_name]["diff_mean"] for r in ws_cells]
            n_wins = sum(1 for r in ws_cells if r["paired_vs_strongest"][p_name]["ci_low"] > 0.0)
            n_losses = sum(1 for r in ws_cells if r["paired_vs_strongest"][p_name]["ci_high"] < 0.0)
            by_weight_shape[ws][p_name] = {
                "n_cells": len(ws_cells),
                "mean_advantage": round(sum(diffs) / float(len(diffs)), 4),
                "n_sig_wins": n_wins,
                "n_sig_losses": n_losses,
            }

    return {
        "eval_seed": eval_seed,
        "n_students_per_cell": n_students,
        "n_bootstrap": n_bootstrap,
        "p5s_k": p5s_k,
        "by_weight_shape": by_weight_shape,
        "cells": [
            {k: v for k, v in r.items() if k not in ("p5_student_diffs", "p5s_student_diffs")}
            for r in cell_results
        ],
    }


P5E_EVAL_POLICIES: Tuple[str, ...] = (
    "P3_spaced_only",
    "P5_exam_aware",
    "P5e_exam_aware",
)


def _worker_p5e_eval_cell(
    args: Tuple[int, SimCellConfig, int, int, str, int],
) -> Dict[str, Any]:
    cell_idx, cell, n_students, base_seed, strongest_baseline, n_bootstrap = args
    scores_by_policy: Dict[str, List[float]] = {p: [] for p in P5E_EVAL_POLICIES}
    k_hats: List[float] = []

    for s_idx in range(n_students):
        stu_seed = base_seed + 10000 * cell_idx + s_idx
        spec = generate_true_student_spec(cell, seed=stu_seed)
        counts = [c.weight / (5.0 / 3.0) for c in spec.estimated_weights]
        k_hats.append(estimate_empirical_bayes_k(counts))
        for p_idx, p_name in enumerate(P5E_EVAL_POLICIES):
            exp_s, _ = simulate_student_trajectory(
                spec, p_name, seed=stu_seed * 31 + p_idx + 1
            )
            scores_by_policy[p_name].append(exp_s)

    ref_vals = scores_by_policy[strongest_baseline]
    policy_stats: Dict[str, Dict[str, float]] = {}
    paired_vs_strongest: Dict[str, Dict[str, float]] = {}
    for p_idx, p_name in enumerate(P5E_EVAL_POLICIES):
        mean_v, lo, hi = bootstrap_mean_ci(
            scores_by_policy[p_name], n_bootstrap=n_bootstrap, seed=base_seed + 10000 * cell_idx + 5000 + p_idx
        )
        policy_stats[p_name] = {"mean": round(mean_v, 4), "ci_low": round(lo, 4), "ci_high": round(hi, 4)}
        diffs = [a - b for a, b in zip(scores_by_policy[p_name], ref_vals)]
        dm, dlo, dhi = bootstrap_mean_ci(
            diffs, n_bootstrap=n_bootstrap, seed=base_seed + 10000 * cell_idx + 9000 + p_idx
        )
        paired_vs_strongest[p_name] = {"diff_mean": round(dm, 4), "ci_low": round(dlo, 4), "ci_high": round(dhi, 4)}

    return {
        "cell": asdict(cell),
        "n_students": n_students,
        "strongest_baseline": strongest_baseline,
        "mean_estimated_k": round(sum(k_hats) / float(len(k_hats)), 4),
        "policies": policy_stats,
        "paired_vs_strongest": paired_vs_strongest,
        "p5_student_diffs": [a - b for a, b in zip(scores_by_policy["P5_exam_aware"], ref_vals)],
        "p5e_student_diffs": [a - b for a, b in zip(scores_by_policy["P5e_exam_aware"], ref_vals)],
    }


def run_p5e_evaluation(
    *,
    eval_seed: int = 9005,
    calibration_seed: int = 9001,
    n_students: int = 300,
    calibration_students_per_cell: int = 60,
    k_candidates: Sequence[float] = (0, 1, 2, 4, 8, 16, 32, 64),
    n_bootstrap: int = 1000,
    max_workers: int = 8,
) -> Dict[str, Any]:
    """Run Amendment 2 A2: extended-k calibration on calibration_seed and fresh P5e eval on eval_seed."""
    strongest_baseline, calibration_means = calibrate_strongest_baseline(
        calibration_seed=calibration_seed,
        n_students_per_cell=calibration_students_per_cell,
    )
    extended_best_k, extended_k_table, _, _ = calibrate_p5s_k(
        calibration_seed=calibration_seed,
        k_candidates=k_candidates,
        n_students_per_cell=calibration_students_per_cell,
        strongest_baseline=strongest_baseline,
        max_workers=max_workers,
    )

    target_cells = build_experiment_grid()
    tasks = [
        (idx, cell, n_students, eval_seed, strongest_baseline, n_bootstrap)
        for idx, cell in enumerate(target_cells)
    ]
    if max_workers > 1 and len(tasks) > 1:
        with ProcessPoolExecutor(max_workers=max_workers) as pool:
            cell_results = list(pool.map(_worker_p5e_eval_cell, tasks))
    else:
        cell_results = [_worker_p5e_eval_cell(t) for t in tasks]

    p5_summary = _summarize_policy_grid(
        cell_results, "P5_exam_aware", "p5_student_diffs", eval_seed, n_bootstrap
    )
    p5e_summary = _summarize_policy_grid(
        cell_results, "P5e_exam_aware", "p5e_student_diffs", eval_seed, n_bootstrap
    )

    mean_k_by_shape: Dict[str, float] = {}
    for ws in ("flat", "peaked"):
        ws_cells = [r for r in cell_results if r["cell"]["weight_shape"] == ws]
        mean_k_by_shape[ws] = round(
            sum(r["mean_estimated_k"] for r in ws_cells) / float(len(ws_cells)), 4
        )

    clean_cells = [
        {k: v for k, v in r.items() if k not in ("p5_student_diffs", "p5e_student_diffs")}
        for r in cell_results
    ]

    return {
        "eval_seed": eval_seed,
        "calibration_seed": calibration_seed,
        "n_students_per_cell": n_students,
        "n_bootstrap": n_bootstrap,
        "n_cells": len(cell_results),
        "strongest_baseline": strongest_baseline,
        "calibration_baseline_means": calibration_means,
        "extended_best_k": extended_best_k,
        "extended_k_calibration_table": extended_k_table,
        "mean_estimated_k_by_weight_shape": mean_k_by_shape,
        "P5_raw": p5_summary,
        "P5e_empirical_bayes": p5e_summary,
        "cells": clean_cells,
    }
