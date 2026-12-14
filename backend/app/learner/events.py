"""Observation schema and shared constants for the offline learner package."""

from dataclasses import dataclass
import math

CORRECT_SCORE_THRESHOLD: float = 0.6


def clamp_prob(p: float, eps: float = 1e-6) -> float:
    """Clamp a probability strictly inside (0, 1)."""
    val = float(p)
    if val < eps:
        return eps
    if val > 1.0 - eps:
        return 1.0 - eps
    return val


@dataclass(frozen=True)
class AnswerObs:
    """Immutable answer observation used for online prediction and replay."""

    student: str
    concept: str
    t: float
    score: float
    correct: bool
    hints_used: int
    source: str
    grader: str

    def __post_init__(self) -> None:
        if not math.isfinite(self.t):
            raise ValueError(f"Observation timestamp t must be finite, got {self.t!r}")
        if not math.isfinite(self.score) or not (0.0 <= self.score <= 1.0):
            raise ValueError(f"Observation score must be in [0, 1], got {self.score!r}")
        if self.hints_used < 0:
            raise ValueError(f"hints_used must be >= 0, got {self.hints_used!r}")
