"""Baseline learner models:
- B0_global_mean: legacy constant global mean
- B0s_segment_rates: segment-aware cold-start / warm base rates
- B1_padam_current: current PADAM mastery heuristic with fixed affine map
- B1c_padam_calibrated: current PADAM mastery heuristic with training-fitted logistic calibration
- B2_ema: per-concept exponential moving average
- B3_student_rate: Beta-shrunk per-student running accuracy across all prior answers
"""

import math
from typing import Dict, List, Optional, Set, Tuple

from app.learner.events import AnswerObs, clamp_prob
from app.learner.models.base import Predictor


def _sigmoid(z: float) -> float:
    if z >= 0.0:
        ez = math.exp(-z)
        return 1.0 / (1.0 + ez)
    ez = math.exp(z)
    return ez / (1.0 + ez)


def _logit(p: float, eps: float = 1e-4) -> float:
    pc = clamp_prob(p, eps=eps)
    return math.log(pc / (1.0 - pc))


def _sort_events(events: List[AnswerObs]) -> List[AnswerObs]:
    return [obs for _, obs in sorted(enumerate(events), key=lambda pair: (pair[1].t, pair[0]))]


def _mean_correctness(train_students: Dict[str, List[AnswerObs]]) -> float:
    total = 0
    correct = 0
    for events in train_students.values():
        for obs in events:
            total += 1
            if obs.correct:
                correct += 1
    if total == 0:
        return 0.5
    return clamp_prob(float(correct) / float(total))


def _segment_mean_correctness(
    train_students: Dict[str, List[AnswerObs]],
) -> Tuple[float, float, float]:
    """Compute (global_mean, first_attempt_mean, later_attempt_mean) on training students."""
    total_all = 0
    correct_all = 0
    total_cold = 0
    correct_cold = 0
    total_warm = 0
    correct_warm = 0

    for events in train_students.values():
        seen: Set[str] = set()
        for obs in _sort_events(events):
            y = 1 if obs.correct else 0
            total_all += 1
            correct_all += y
            if obs.concept not in seen:
                total_cold += 1
                correct_cold += y
                seen.add(obs.concept)
            else:
                total_warm += 1
                correct_warm += y

    g_mean = clamp_prob(float(correct_all) / float(total_all)) if total_all > 0 else 0.5
    cold_mean = clamp_prob(float(correct_cold) / float(total_cold)) if total_cold > 0 else g_mean
    warm_mean = clamp_prob(float(correct_warm) / float(total_warm)) if total_warm > 0 else g_mean
    return g_mean, cold_mean, warm_mean


class GlobalMeanPredictor(Predictor):
    """B0: Predicts the training-set global mean correctness for every event."""

    name: str = "B0_global_mean"

    def __init__(self, default_mean: float = 0.5) -> None:
        self.global_mean: float = clamp_prob(default_mean)

    def fit(self, train_students: Dict[str, List[AnswerObs]]) -> "GlobalMeanPredictor":
        self.global_mean = _mean_correctness(train_students)
        return self

    def new_state(self) -> None:
        return None

    def predict(self, state: None, concept: str, t: float) -> float:
        return self.global_mean

    def update(self, state: None, obs: AnswerObs) -> None:
        return None


class SegmentMeanPredictor(Predictor):
    """B0s: Segment-aware base rates (first-attempt rate vs. later-attempt rate)."""

    name: str = "B0s_segment_rates"

    def __init__(self, default_mean: float = 0.5) -> None:
        self.first_attempt_mean: float = clamp_prob(default_mean)
        self.later_attempt_mean: float = clamp_prob(default_mean)

    def fit(self, train_students: Dict[str, List[AnswerObs]]) -> "SegmentMeanPredictor":
        _, cold_mean, warm_mean = _segment_mean_correctness(train_students)
        self.first_attempt_mean = cold_mean
        self.later_attempt_mean = warm_mean
        return self

    def new_state(self) -> Set[str]:
        return set()

    def predict(self, state: Set[str], concept: str, t: float) -> float:
        if concept not in state:
            return self.first_attempt_mean
        return self.later_attempt_mean

    def update(self, state: Set[str], obs: AnswerObs) -> Set[str]:
        if obs.concept in state:
            return state
        next_state = set(state)
        next_state.add(obs.concept)
        return next_state


class CurrentPadamPredictor(Predictor):
    """B1: Current PADAM mastery heuristic mapped with a fixed symmetric affine map.

    With ``n == 0`` prior observations on the concept, predicts ``first_attempt_mean``.
    With ``n >= 1``, computes ``raw_mastery = (sum(s_i)/n) * min(1, n/2)`` and maps
    via ``p = p_floor + (p_ceil - p_floor) * raw_mastery``.
    """

    name: str = "B1_padam_current"

    def __init__(
        self,
        p_floor: float = 0.05,
        p_ceil: float = 0.95,
        default_mean: float = 0.5,
    ) -> None:
        if not (0.0 < p_floor < p_ceil < 1.0):
            raise ValueError(f"Expected 0 < p_floor < p_ceil < 1, got ({p_floor}, {p_ceil})")
        self.p_floor = float(p_floor)
        self.p_ceil = float(p_ceil)
        self.first_attempt_mean: float = clamp_prob(default_mean)

    def fit(self, train_students: Dict[str, List[AnswerObs]]) -> "CurrentPadamPredictor":
        _, cold_mean, _ = _segment_mean_correctness(train_students)
        self.first_attempt_mean = cold_mean
        return self

    def new_state(self) -> Dict[str, Tuple[float, int]]:
        return {}

    def predict(
        self,
        state: Dict[str, Tuple[float, int]],
        concept: str,
        t: float,
    ) -> float:
        entry = state.get(concept)
        if entry is None:
            return self.first_attempt_mean
        score_sum, n = entry
        if n <= 0:
            return self.first_attempt_mean
        mean_score = score_sum / float(n)
        damping = min(1.0, float(n) / 2.0)
        raw_mastery = max(0.0, min(1.0, mean_score * damping))
        p = self.p_floor + (self.p_ceil - self.p_floor) * raw_mastery
        return clamp_prob(p)

    def update(
        self,
        state: Dict[str, Tuple[float, int]],
        obs: AnswerObs,
    ) -> Dict[str, Tuple[float, int]]:
        next_state = dict(state)
        score_sum, n = next_state.get(obs.concept, (0.0, 0))
        next_state[obs.concept] = (score_sum + float(obs.score), n + 1)
        return next_state


class CalibratedPadamPredictor(Predictor):
    """B1c: Fair current-rule baseline with training-fitted logistic calibration.

    Computes the exact same raw PADAM mastery value ``m_raw = mean(scores) * min(1, n/2)``
    for ``n >= 1``, then transforms ``x = logit(clamp(m_raw, 1e-3, 1 - 1e-3))`` through
    a 2-parameter logistic calibration map ``p = sigmoid(b0 + b1 * x)`` fitted via
    L2-regularized Newton-Raphson exclusively on training-fold warm observations.
    With ``n == 0``, predicts the training first-attempt rate.
    """

    name: str = "B1c_padam_calibrated"

    def __init__(
        self,
        l2_reg: float = 1e-2,
        max_iter: int = 25,
        m_eps: float = 1e-3,
        default_mean: float = 0.5,
    ) -> None:
        self.l2_reg = float(l2_reg)
        self.max_iter = int(max_iter)
        self.m_eps = float(m_eps)
        self.first_attempt_mean: float = clamp_prob(default_mean)
        self.b0: float = 0.0
        self.b1: float = 1.0

    def fit(self, train_students: Dict[str, List[AnswerObs]]) -> "CalibratedPadamPredictor":
        _, cold_mean, _ = _segment_mean_correctness(train_students)
        self.first_attempt_mean = cold_mean

        xs: List[float] = []
        ys: List[float] = []
        for events in train_students.values():
            history: Dict[str, Tuple[float, int]] = {}
            for obs in _sort_events(events):
                entry = history.get(obs.concept)
                if entry is not None:
                    score_sum, n = entry
                    if n > 0:
                        m_raw = max(0.0, min(1.0, (score_sum / float(n)) * min(1.0, float(n) / 2.0)))
                        xs.append(_logit(m_raw, eps=self.m_eps))
                        ys.append(1.0 if obs.correct else 0.0)
                prev_sum, prev_n = history.get(obs.concept, (0.0, 0))
                history[obs.concept] = (prev_sum + float(obs.score), prev_n + 1)

        if not xs:
            self.b0 = 0.0
            self.b1 = 1.0
            return self

        # Damped Newton-Raphson minimizing sum NLL + 0.5 * lam * (b0^2 + (b1 - 1)^2)
        b0 = 0.0
        b1 = 1.0
        lam = max(1e-6, self.l2_reg)

        def _obj(c0: float, c1: float) -> float:
            nll = 0.0
            for x, y in zip(xs, ys):
                p = clamp_prob(_sigmoid(c0 + c1 * x), eps=1e-12)
                nll -= math.log(p) if y >= 0.5 else math.log(1.0 - p)
            return nll + 0.5 * lam * (c0 * c0 + (c1 - 1.0) * (c1 - 1.0))

        cur_obj = _obj(b0, b1)
        for _ in range(self.max_iter):
            g0 = lam * b0
            g1 = lam * (b1 - 1.0)
            h00 = lam
            h01 = 0.0
            h11 = lam
            for x, y in zip(xs, ys):
                p = _sigmoid(b0 + b1 * x)
                diff = p - y
                w = max(1e-12, p * (1.0 - p))
                g0 += diff
                g1 += diff * x
                h00 += w
                h01 += w * x
                h11 += w * x * x

            det = h00 * h11 - h01 * h01
            if det <= 1e-15:
                break
            d0 = (h11 * g0 - h01 * g1) / det
            d1 = (-h01 * g0 + h00 * g1) / det

            if max(abs(d0), abs(d1)) < 1e-8:
                break

            step = 1.0
            accepted = False
            for _ in range(12):
                cand0 = b0 - step * d0
                cand1 = b1 - step * d1
                cand_obj = _obj(cand0, cand1)
                if cand_obj <= cur_obj + 1e-12:
                    b0, b1, cur_obj = cand0, cand1, cand_obj
                    accepted = True
                    break
                step *= 0.5
            if not accepted:
                break

        self.b0 = float(b0)
        self.b1 = float(b1)
        return self

    def new_state(self) -> Dict[str, Tuple[float, int]]:
        return {}

    def predict(
        self,
        state: Dict[str, Tuple[float, int]],
        concept: str,
        t: float,
    ) -> float:
        entry = state.get(concept)
        if entry is None:
            return self.first_attempt_mean
        score_sum, n = entry
        if n <= 0:
            return self.first_attempt_mean
        m_raw = max(0.0, min(1.0, (score_sum / float(n)) * min(1.0, float(n) / 2.0)))
        x = _logit(m_raw, eps=self.m_eps)
        return clamp_prob(_sigmoid(self.b0 + self.b1 * x))

    def update(
        self,
        state: Dict[str, Tuple[float, int]],
        obs: AnswerObs,
    ) -> Dict[str, Tuple[float, int]]:
        next_state = dict(state)
        score_sum, n = next_state.get(obs.concept, (0.0, 0))
        next_state[obs.concept] = (score_sum + float(obs.score), n + 1)
        return next_state


class EmaPredictor(Predictor):
    """B2: Per-concept exponential moving average of correctness.

    With no history on a concept, predicts ``first_attempt_mean``.
    On each observation with correctness ``y in {0, 1}``:
      ``ema <- alpha * y + (1 - alpha) * ema``
    """

    name: str = "B2_ema"
    DEFAULT_ALPHA_GRID: Tuple[float, ...] = (0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.7)

    def __init__(
        self,
        alpha: Optional[float] = None,
        default_alpha: float = 0.3,
        default_mean: float = 0.5,
    ) -> None:
        if alpha is not None and not (0.0 < alpha <= 1.0):
            raise ValueError(f"alpha must be in (0, 1], got {alpha}")
        if not (0.0 < default_alpha <= 1.0):
            raise ValueError(f"default_alpha must be in (0, 1], got {default_alpha}")
        self._fixed_alpha = float(alpha) if alpha is not None else None
        self.alpha: float = float(alpha) if alpha is not None else float(default_alpha)
        self.default_alpha = float(default_alpha)
        self.first_attempt_mean: float = clamp_prob(default_mean)

    def fit(self, train_students: Dict[str, List[AnswerObs]]) -> "EmaPredictor":
        _, cold_mean, _ = _segment_mean_correctness(train_students)
        self.first_attempt_mean = cold_mean
        if self._fixed_alpha is not None:
            self.alpha = self._fixed_alpha
            return self

        sorted_students = [_sort_events(events) for events in train_students.values()]
        best_alpha = self.default_alpha
        best_loss = float("inf")
        for cand_alpha in self.DEFAULT_ALPHA_GRID:
            total_loss = 0.0
            n_obs = 0
            for events in sorted_students:
                ema_by_concept: Dict[str, float] = {}
                for obs in events:
                    p = clamp_prob(ema_by_concept.get(obs.concept, self.first_attempt_mean))
                    y = 1.0 if obs.correct else 0.0
                    total_loss -= math.log(p) if y >= 0.5 else math.log(1.0 - p)
                    n_obs += 1
                    prev = ema_by_concept.get(obs.concept, self.first_attempt_mean)
                    ema_by_concept[obs.concept] = cand_alpha * y + (1.0 - cand_alpha) * prev
            if n_obs > 0:
                mean_loss = total_loss / float(n_obs)
                if mean_loss < best_loss:
                    best_loss = mean_loss
                    best_alpha = cand_alpha

        self.alpha = best_alpha
        return self

    def new_state(self) -> Dict[str, float]:
        return {}

    def predict(
        self,
        state: Dict[str, float],
        concept: str,
        t: float,
    ) -> float:
        return clamp_prob(state.get(concept, self.first_attempt_mean))

    def update(
        self,
        state: Dict[str, float],
        obs: AnswerObs,
    ) -> Dict[str, float]:
        next_state = dict(state)
        prev = next_state.get(obs.concept, self.first_attempt_mean)
        y = 1.0 if obs.correct else 0.0
        next_state[obs.concept] = self.alpha * y + (1.0 - self.alpha) * prev
        return next_state


class StudentRatePredictor(Predictor):
    """B3: Student's running accuracy across all prior answers shrunk toward population mean.

    Uses ``first_attempt_mean`` before any student history (``n_student == 0``), and
    ``(k_correct + M * pop_mean) / (n_student + M)`` afterwards, where Beta prior
    strength ``M`` is selected from ``PRIOR_GRID`` on training students.
    """

    name: str = "B3_student_rate"
    DEFAULT_PRIOR_GRID: Tuple[float, ...] = (1.0, 2.0, 5.0, 10.0, 20.0, 50.0)

    def __init__(
        self,
        prior_strength: Optional[float] = None,
        default_prior: float = 5.0,
        default_mean: float = 0.5,
    ) -> None:
        if prior_strength is not None and prior_strength <= 0.0:
            raise ValueError(f"prior_strength must be > 0, got {prior_strength}")
        self._fixed_prior = float(prior_strength) if prior_strength is not None else None
        self.prior_strength: float = float(prior_strength) if prior_strength is not None else float(default_prior)
        self.default_prior = float(default_prior)
        self.pop_mean: float = clamp_prob(default_mean)
        self.first_attempt_mean: float = clamp_prob(default_mean)

    def fit(self, train_students: Dict[str, List[AnswerObs]]) -> "StudentRatePredictor":
        g_mean, cold_mean, _ = _segment_mean_correctness(train_students)
        self.pop_mean = g_mean
        self.first_attempt_mean = cold_mean

        if self._fixed_prior is not None:
            self.prior_strength = self._fixed_prior
            return self

        sorted_students = [_sort_events(events) for events in train_students.values()]
        best_m = self.default_prior
        best_loss = float("inf")
        for cand_m in self.DEFAULT_PRIOR_GRID:
            total_loss = 0.0
            n_obs = 0
            for events in sorted_students:
                k_corr = 0.0
                n_stu = 0
                for obs in events:
                    if n_stu == 0:
                        p = self.first_attempt_mean
                    else:
                        p = clamp_prob((k_corr + cand_m * self.pop_mean) / (float(n_stu) + cand_m))
                    y = 1.0 if obs.correct else 0.0
                    total_loss -= math.log(p) if y >= 0.5 else math.log(1.0 - p)
                    n_obs += 1
                    k_corr += y
                    n_stu += 1
            if n_obs > 0:
                mean_loss = total_loss / float(n_obs)
                if mean_loss < best_loss:
                    best_loss = mean_loss
                    best_m = cand_m

        self.prior_strength = best_m
        return self

    def new_state(self) -> Tuple[float, int]:
        return (0.0, 0)

    def predict(
        self,
        state: Tuple[float, int],
        concept: str,
        t: float,
    ) -> float:
        k_corr, n_stu = state
        if n_stu <= 0:
            return self.first_attempt_mean
        return clamp_prob(
            (k_corr + self.prior_strength * self.pop_mean) / (float(n_stu) + self.prior_strength)
        )

    def update(
        self,
        state: Tuple[float, int],
        obs: AnswerObs,
    ) -> Tuple[float, int]:
        k_corr, n_stu = state
        return (k_corr + (1.0 if obs.correct else 0.0), n_stu + 1)
