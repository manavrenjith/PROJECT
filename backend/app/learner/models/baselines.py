"""Baseline learner models (B0 global mean, B1 current PADAM rule, B2 per-concept EMA)."""

import math
from typing import Dict, List, Optional, Tuple

from app.learner.events import AnswerObs, clamp_prob
from app.learner.models.base import Predictor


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


class CurrentPadamPredictor(Predictor):
    """B1: Current PADAM mastery heuristic mapped to a calibrated probability.

    Current PADAM rule (see ``app.services.progress``):
      Given ``n`` prior observations on a concept with scores ``s_1..s_n`` in ``[0, 1]``:
        ``raw_mastery = (sum(s_i) / n) * min(1.0, n / 2.0)``

    Probability mapping:
      - If ``n == 0`` (no prior history on the concept): predict training-set ``global_mean``.
      - If ``n >= 1``: ``raw_mastery`` lies in ``[0, 1]`` and can hit exact 0.0 or 1.0
        (e.g. after 1 wrong answer, ``raw_mastery = 0.0``). To map this score to a proper
        probability in ``(0, 1)`` without catastrophic log-loss singularities while
        preserving ``0.5 -> 0.5`` and strict monotonicity, we apply the symmetric affine map:
          ``p = p_floor + (p_ceil - p_floor) * raw_mastery``
        with defaults ``p_floor = 0.05`` and ``p_ceil = 0.95`` (i.e. ``0.05 + 0.90 * raw_mastery``).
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
        self.global_mean: float = clamp_prob(default_mean)

    def fit(self, train_students: Dict[str, List[AnswerObs]]) -> "CurrentPadamPredictor":
        self.global_mean = _mean_correctness(train_students)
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
            return self.global_mean
        score_sum, n = entry
        if n <= 0:
            return self.global_mean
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


class EmaPredictor(Predictor):
    """B2: Per-concept exponential moving average of correctness.

    With no history on a concept, predicts ``global_mean``.
    On each observation with correctness ``y in {0, 1}``:
      ``ema <- alpha * y + (1 - alpha) * ema``
    If ``alpha`` is ``None``, ``fit()`` selects the rate from ``alpha_grid`` that
    minimises training-set prequential log-loss.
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
        self.global_mean: float = clamp_prob(default_mean)

    def fit(self, train_students: Dict[str, List[AnswerObs]]) -> "EmaPredictor":
        self.global_mean = _mean_correctness(train_students)
        if self._fixed_alpha is not None:
            self.alpha = self._fixed_alpha
            return self

        sorted_students = [
            [
                obs
                for _, obs in sorted(
                    enumerate(events), key=lambda pair: (pair[1].t, pair[0])
                )
            ]
            for events in train_students.values()
        ]

        best_alpha = self.default_alpha
        best_loss = float("inf")
        for cand_alpha in self.DEFAULT_ALPHA_GRID:
            total_loss = 0.0
            n_obs = 0
            for events in sorted_students:
                ema_by_concept: Dict[str, float] = {}
                for obs in events:
                    p = clamp_prob(ema_by_concept.get(obs.concept, self.global_mean))
                    y = 1.0 if obs.correct else 0.0
                    total_loss -= math.log(p) if y >= 0.5 else math.log(1.0 - p)
                    n_obs += 1
                    prev = ema_by_concept.get(obs.concept, self.global_mean)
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
        return clamp_prob(state.get(concept, self.global_mean))

    def update(
        self,
        state: Dict[str, float],
        obs: AnswerObs,
    ) -> Dict[str, float]:
        next_state = dict(state)
        prev = next_state.get(obs.concept, self.global_mean)
        y = 1.0 if obs.correct else 0.0
        next_state[obs.concept] = self.alpha * y + (1.0 - self.alpha) * prev
        return next_state
