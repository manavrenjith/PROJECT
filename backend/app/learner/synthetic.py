"""Deterministic synthetic student generators for testing and sanity checks only.

WARNING: Synthetic data generated under M1's own assumptions tests parameter recovery
and implementation sanity; beating baselines on matching synthetic data is NOT evidence
of real-world superiority.
"""

import math
import random
from typing import Dict, List, Optional, Tuple

from app.learner.events import CORRECT_SCORE_THRESHOLD, AnswerObs, clamp_prob
from app.learner.models.bkt_forget import (
    FORGETTING_F,
    MAX_STABILITY_DAYS,
    BktForgetParams,
    BktForgetPredictor,
    forgetting_retention,
)

TRUE_MATCHING_PARAMS = BktForgetParams(
    p_init=0.25,
    p_learn=0.22,
    s=0.10,
    g=0.20,
    w_h=0.45,
    S0=4.0,
    a=1.8,
    f=0.45,
)

BASE_UNIX_TS: float = 1700000000.0
SECONDS_PER_DAY: float = 86400.0


def _sample_irregular_gap_seconds(rng: random.Random) -> float:
    """Sample an irregular practice gap spanning hours to ~2 weeks."""
    u = rng.random()
    if u < 0.35:
        hours = rng.uniform(2.0, 18.0)
        return hours * 3600.0
    if u < 0.75:
        days = rng.uniform(1.0, 4.0)
        return days * SECONDS_PER_DAY
    days = rng.uniform(5.0, 14.0)
    return days * SECONDS_PER_DAY


def generate_matching_students(
    n_students: int = 100,
    n_concepts: int = 6,
    events_per_student: int = 40,
    params: Optional[BktForgetParams] = None,
    hint_prob: float = 0.20,
    seed: int = 42,
) -> Dict[str, List[AnswerObs]]:
    """Generate synthetic student histories following M1's exact generative process."""
    rng = random.Random(seed)
    true_params = params or TRUE_MATCHING_PARAMS
    model = BktForgetPredictor(params=true_params)
    concepts = [f"concept_{c:02d}" for c in range(n_concepts)]

    students: Dict[str, List[AnswerObs]] = {}
    for s_idx in range(n_students):
        sid = f"synth_match_{s_idx:03d}"
        state = model.new_state()
        t = BASE_UNIX_TS + rng.uniform(0.0, 7.0 * SECONDS_PER_DAY)
        obs_list: List[AnswerObs] = []

        for step in range(events_per_student):
            if step > 0:
                t += _sample_irregular_gap_seconds(rng)
            concept = rng.choice(concepts)
            p = model.predict(state, concept, t)
            correct = rng.random() < p
            score = 1.0 if correct else 0.0
            hints_used = 1 if rng.random() < hint_prob else 0
            obs = AnswerObs(
                student=sid,
                concept=concept,
                t=t,
                score=score,
                correct=correct,
                hints_used=hints_used,
                source="QUIZ",
                grader="DETERMINISTIC",
            )
            obs_list.append(obs)
            state = model.update(state, obs)

        students[sid] = obs_list

    return students


def _sigmoid(z: float) -> float:
    if z >= 0.0:
        ez = math.exp(-z)
        return 1.0 / (1.0 + ez)
    ez = math.exp(z)
    return ez / (1.0 + ez)


def _logit(p: float) -> float:
    pc = clamp_prob(p, eps=1e-6)
    return math.log(pc / (1.0 - pc))


def generate_heterogeneous_students(
    n_students: int = 100,
    n_concepts: int = 6,
    events_per_student: int = 40,
    params: Optional[BktForgetParams] = None,
    ability_sd: float = 1.0,
    hint_prob: float = 0.20,
    seed: int = 42,
) -> Dict[str, List[AnswerObs]]:
    """Generate synthetic students with per-student logit ability offsets on p_init and p_learn.

    For each student, an ability offset ``z_u ~ Normal(0, ability_sd^2)`` is drawn and
    applied on the logit scale to ``p_init`` and ``p_learn``:
      ``p_init_u = sigmoid(logit(p_init) + z_u)``
      ``p_learn_u = sigmoid(logit(p_learn) + z_u)``
    All other dynamics (power-law forgetting, slip, guess, hint tempering, stability growth
    and decay, and irregular practice gaps) match ``generate_matching_students``.
    """
    rng = random.Random(seed)
    base = params or TRUE_MATCHING_PARAMS
    base_init_logit = _logit(base.p_init)
    base_learn_logit = _logit(base.p_learn)
    concepts = [f"concept_{c:02d}" for c in range(n_concepts)]
    s_min = 0.25

    students: Dict[str, List[AnswerObs]] = {}
    for s_idx in range(n_students):
        sid = f"synth_hetero_{s_idx:03d}"
        z_u = rng.gauss(0.0, float(ability_sd))
        p_init_u = clamp_prob(_sigmoid(base_init_logit + z_u), eps=1e-4)
        p_learn_u = clamp_prob(_sigmoid(base_learn_logit + z_u), eps=1e-4)

        state: Dict[str, Tuple[float, float, float]] = {}
        t = BASE_UNIX_TS + rng.uniform(0.0, 7.0 * SECONDS_PER_DAY)
        obs_list: List[AnswerObs] = []

        for step in range(events_per_student):
            if step > 0:
                t += _sample_irregular_gap_seconds(rng)
            concept = rng.choice(concepts)

            entry = state.get(concept)
            if entry is None:
                m_prior = p_init_u
                s_curr = max(s_min, base.S0)
                r = 1.0
            else:
                m_prior, s_prev, t_last = entry
                s_curr = max(s_min, s_prev)
                dt_days = max(0.0, (t - t_last) / SECONDS_PER_DAY)
                r = forgetting_retention(dt_days, s_curr, s_min)

            p = clamp_prob(base.g + (1.0 - base.s - base.g) * m_prior * r)
            correct = rng.random() < p
            score = 1.0 if correct else 0.0
            hints_used = 1 if rng.random() < hint_prob else 0

            obs = AnswerObs(
                student=sid,
                concept=concept,
                t=t,
                score=score,
                correct=correct,
                hints_used=hints_used,
                source="QUIZ",
                grader="DETERMINISTIC",
            )
            obs_list.append(obs)

            # Exact M1 update using student-specific p_learn_u
            m_eff = m_prior * r
            y = obs.score >= CORRECT_SCORE_THRESHOLD
            l1 = (1.0 - base.s) if y else base.s
            l0 = base.g if y else (1.0 - base.g)
            if hints_used > 0:
                l1 = l1 ** base.w_h
                l0 = l0 ** base.w_h
            num = m_eff * l1
            den = num + (1.0 - m_eff) * l0
            posterior = num / den if den > 0.0 else m_eff
            m_next = posterior + (1.0 - posterior) * p_learn_u

            if y:
                s_next = min(
                    MAX_STABILITY_DAYS,
                    s_curr * (1.0 + base.a * (1.0 - r) * posterior),
                )
            else:
                s_next = max(s_min, s_curr * base.f)
            state[concept] = (m_next, s_next, t)

        students[sid] = obs_list

    return students


def generate_violating_students(
    n_students: int = 100,
    n_concepts: int = 6,
    events_per_student: int = 40,
    seed: int = 101,
) -> Dict[str, List[AnswerObs]]:
    """Generate synthetic student histories that violate M1's assumptions.

    Violations relative to M1:
      1. Concept-specific slip, guess, initial mastery, and learning rates (half easy,
         half high-slip/trick concepts instead of shared parameters).
      2. Student-specific baseline ability offset.
      3. Exponential forgetting ``exp(-dt / tau_c)`` with fixed concept decay constants
         instead of practice-dependent power-law stability ``S``.
    """
    rng = random.Random(seed)
    concepts = [f"concept_{c:02d}" for c in range(n_concepts)]

    # Concept-specific parameters: alternating easy vs tricky/high-slip concepts
    concept_cfg: Dict[str, Tuple[float, float, float, float, float]] = {}
    for idx, c in enumerate(concepts):
        if idx % 2 == 0:
            # (p_init, p_learn, slip, guess, tau_days)
            concept_cfg[c] = (0.45, 0.32, 0.03, 0.30, 14.0)
        else:
            concept_cfg[c] = (0.12, 0.06, 0.34, 0.05, 3.0)

    students: Dict[str, List[AnswerObs]] = {}
    for s_idx in range(n_students):
        sid = f"synth_violate_{s_idx:03d}"
        ability_offset = rng.uniform(-0.15, 0.15)
        t = BASE_UNIX_TS + rng.uniform(0.0, 7.0 * SECONDS_PER_DAY)

        # State per concept: (mastery, t_last)
        c_state: Dict[str, Tuple[float, Optional[float]]] = {}
        obs_list: List[AnswerObs] = []

        for step in range(events_per_student):
            if step > 0:
                t += _sample_irregular_gap_seconds(rng)
            concept = rng.choice(concepts)
            p_init, p_learn, slip, guess, tau_days = concept_cfg[concept]

            if concept not in c_state:
                m_eff = clamp_prob(p_init + ability_offset, eps=0.02)
            else:
                m_prev, t_last = c_state[concept]
                dt_days = max(0.0, (t - t_last) / SECONDS_PER_DAY) if t_last is not None else 0.0
                r_exp = math.exp(-dt_days / tau_days)
                m_eff = m_prev * r_exp

            p_raw = guess + (1.0 - slip - guess) * m_eff
            p = clamp_prob(p_raw, eps=0.01)
            correct = rng.random() < p
            score = 1.0 if correct else 0.0
            hints_used = 1 if rng.random() < 0.15 else 0

            # Posterior update with concept-specific slip/guess
            l1 = (1.0 - slip) if correct else slip
            l0 = guess if correct else (1.0 - guess)
            num = m_eff * l1
            den = num + (1.0 - m_eff) * l0
            post = num / den if den > 0.0 else m_eff
            m_next = post + (1.0 - post) * p_learn
            c_state[concept] = (m_next, t)

            obs_list.append(
                AnswerObs(
                    student=sid,
                    concept=concept,
                    t=t,
                    score=score,
                    correct=correct,
                    hints_used=hints_used,
                    source="QUIZ",
                    grader="DETERMINISTIC",
                )
            )

        students[sid] = obs_list

    return students


def _sigmoid(z: float) -> float:
    if z >= 0.0:
        ez = math.exp(-z)
        return 1.0 / (1.0 + ez)
    ez = math.exp(z)
    return ez / (1.0 + ez)


def _logit(p: float) -> float:
    pc = clamp_prob(p, eps=1e-6)
    return math.log(pc / (1.0 - pc))


def generate_heterogeneous_students(
    n_students: int = 100,
    n_concepts: int = 6,
    events_per_student: int = 40,
    params: Optional[BktForgetParams] = None,
    ability_sd: float = 1.0,
    hint_prob: float = 0.20,
    seed: int = 42,
) -> Dict[str, List[AnswerObs]]:
    """Generate synthetic students with per-student logit ability offsets on p_init and p_learn.

    For each student, an ability offset ``z_u ~ Normal(0, ability_sd^2)`` is drawn and
    applied on the logit scale to ``p_init`` and ``p_learn``:
      ``p_init_u = sigmoid(logit(p_init) + z_u)``
      ``p_learn_u = sigmoid(logit(p_learn) + z_u)``
    All other dynamics (power-law forgetting, slip, guess, hint tempering, stability growth
    and decay, and irregular practice gaps) match ``generate_matching_students``.
    """
    rng = random.Random(seed)
    base = params or TRUE_MATCHING_PARAMS
    base_init_logit = _logit(base.p_init)
    base_learn_logit = _logit(base.p_learn)
    concepts = [f"concept_{c:02d}" for c in range(n_concepts)]
    s_min = 0.25

    students: Dict[str, List[AnswerObs]] = {}
    for s_idx in range(n_students):
        sid = f"synth_hetero_{s_idx:03d}"
        z_u = rng.gauss(0.0, float(ability_sd))
        p_init_u = clamp_prob(_sigmoid(base_init_logit + z_u), eps=1e-4)
        p_learn_u = clamp_prob(_sigmoid(base_learn_logit + z_u), eps=1e-4)

        state: Dict[str, Tuple[float, float, float]] = {}
        t = BASE_UNIX_TS + rng.uniform(0.0, 7.0 * SECONDS_PER_DAY)
        obs_list: List[AnswerObs] = []

        for step in range(events_per_student):
            if step > 0:
                t += _sample_irregular_gap_seconds(rng)
            concept = rng.choice(concepts)

            entry = state.get(concept)
            if entry is None:
                m_prior = p_init_u
                s_curr = max(s_min, base.S0)
                r = 1.0
            else:
                m_prior, s_prev, t_last = entry
                s_curr = max(s_min, s_prev)
                dt_days = max(0.0, (t - t_last) / SECONDS_PER_DAY)
                r = forgetting_retention(dt_days, s_curr, s_min)

            p = clamp_prob(base.g + (1.0 - base.s - base.g) * m_prior * r)
            correct = rng.random() < p
            score = 1.0 if correct else 0.0
            hints_used = 1 if rng.random() < hint_prob else 0

            obs = AnswerObs(
                student=sid,
                concept=concept,
                t=t,
                score=score,
                correct=correct,
                hints_used=hints_used,
                source="QUIZ",
                grader="DETERMINISTIC",
            )
            obs_list.append(obs)

            # Exact M1 update using student-specific p_learn_u
            m_eff = m_prior * r
            y = obs.score >= CORRECT_SCORE_THRESHOLD
            l1 = (1.0 - base.s) if y else base.s
            l0 = base.g if y else (1.0 - base.g)
            if hints_used > 0:
                l1 = l1 ** base.w_h
                l0 = l0 ** base.w_h
            num = m_eff * l1
            den = num + (1.0 - m_eff) * l0
            posterior = num / den if den > 0.0 else m_eff
            m_next = posterior + (1.0 - posterior) * p_learn_u

            if y:
                s_next = min(
                    MAX_STABILITY_DAYS,
                    s_curr * (1.0 + base.a * (1.0 - r) * posterior),
                )
            else:
                s_next = max(s_min, s_curr * base.f)
            state[concept] = (m_next, s_next, t)

        students[sid] = obs_list

    return students
