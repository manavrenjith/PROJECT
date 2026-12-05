"""Pure-Python learner modelling, baselines, metrics, and offline replay harness.

Note: ``app.learner.db`` is intentionally NOT imported here so that importing
``app.learner`` never touches SQLAlchemy, FastAPI, or application services.
"""

from app.learner.events import CORRECT_SCORE_THRESHOLD, AnswerObs, clamp_prob

__all__ = [
    "AnswerObs",
    "CORRECT_SCORE_THRESHOLD",
    "clamp_prob",
]
