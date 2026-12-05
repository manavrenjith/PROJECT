"""Abstract online predictor interface with strict temporal causality."""

from abc import ABC, abstractmethod
from typing import Any, Dict, List

from app.learner.events import AnswerObs


class Predictor(ABC):
    """Base class for sequential student-concept correctness predictors."""

    name: str = "base"

    @abstractmethod
    def fit(self, train_students: Dict[str, List[AnswerObs]]) -> "Predictor":
        """Fit model parameters using only training students' observations."""

    @abstractmethod
    def new_state(self) -> Any:
        """Create a fresh per-student online state before any observations."""

    @abstractmethod
    def predict(self, state: Any, concept: str, t: float) -> float:
        """Predict P(correct) in (0, 1) at time ``t`` using only history strictly before ``t``."""

    @abstractmethod
    def update(self, state: Any, obs: AnswerObs) -> Any:
        """Return updated state incorporating ``obs`` without mutating prior predictions."""
