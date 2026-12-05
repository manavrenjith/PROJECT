"""Model M1: Bayesian Knowledge Tracing with power-law memory decay and hint tempering."""

from dataclasses import asdict, dataclass
import math
import random
from typing import Dict, List, Optional, Tuple

from app.learner.events import CORRECT_SCORE_THRESHOLD, AnswerObs, clamp_prob
from app.learner.models.base import Predictor

FORGETTING_F: float = 19.0 / 81.0
SECONDS_PER_DAY: float = 86400.0
DEFAULT_S_MIN: float = 0.25
MAX_STABILITY_DAYS: float = 36500.0

# Parameter bounds and whether coordinate search operates in log-space
# Format: name -> (low, high, is_log_scale)
PARAM_SPECS: Dict[str, Tuple[float, float, bool]] = {
    "p_init": (0.01, 0.90, False),
    "p_learn": (0.01, 0.70, False),
    "s": (0.01, 0.40, False),
    "g": (0.01, 0.40, False),
    "w_h": (0.05, 1.00, False),
    "S0": (0.50, 60.0, True),
    "a": (0.05, 10.0, True),
    "f": (0.10, 0.95, False),
}

PARAM_NAMES: Tuple[str, ...] = tuple(PARAM_SPECS.keys())


def forgetting_retention(
    dt_days: float,
    stability_days: float,
    s_min: float = DEFAULT_S_MIN,
) -> float:
    """Compute FSRS-style power-law retention R(dt, S) = (1 + F * dt / S)^(-0.5).

    With ``F = 19/81``, ``R(S, S) = (1 + 19/81)^(-0.5) = (100/81)^(-0.5) = 0.9`` exactly.
    """
    dt = max(0.0, float(dt_days))
    s_eff = max(float(s_min), float(stability_days))
    return (1.0 + FORGETTING_F * (dt / s_eff)) ** (-0.5)


@dataclass(frozen=True)
class BktForgetParams:
    """Shared parameters for M1 (BKT with memory decay)."""

    p_init: float = 0.25
    p_learn: float = 0.15
    s: float = 0.10
    g: float = 0.20
    w_h: float = 0.50
    S0: float = 5.0
    a: float = 1.5
    f: float = 0.50

    def __post_init__(self) -> None:
        for name, (lo, hi, _) in PARAM_SPECS.items():
            val = float(getattr(self, name))
            if not math.isfinite(val) or not (lo <= val <= hi):
                raise ValueError(f"Parameter {name}={val} out of bounds [{lo}, {hi}]")
        if self.s + self.g >= 1.0:
            raise ValueError(f"Require s + g < 1.0, got s={self.s}, g={self.g}")

    def to_dict(self) -> Dict[str, float]:
        return {k: float(v) for k, v in asdict(self).items()}


DEFAULT_PARAMS = BktForgetParams()


def m1_predict_entry(
    entry: Optional[Tuple[float, float, float]],
    t: float,
    params: BktForgetParams = DEFAULT_PARAMS,
    s_min: float = DEFAULT_S_MIN,
) -> float:
    """Predict P(correct) at time ``t`` from a single ``(m, S, t_last)`` state tuple."""
    if entry is None:
        m = params.p_init
        r = 1.0
    else:
        m, stability, t_last = entry
        dt_days = (float(t) - t_last) / SECONDS_PER_DAY
        if dt_days <= 0.0:
            r = 1.0
        else:
            s_eff = stability if stability > s_min else s_min
            r = (1.0 + FORGETTING_F * (dt_days / s_eff)) ** (-0.5)
    p = params.g + (1.0 - params.s - params.g) * m * r
    if p < 1e-6:
        return 1e-6
    if p > 1.0 - 1e-6:
        return 1.0 - 1e-6
    return p


def m1_branch_split(
    entry: Optional[Tuple[float, float, float]],
    obs_t: float,
    params: BktForgetParams = DEFAULT_PARAMS,
    s_min: float = DEFAULT_S_MIN,
) -> Tuple[float, Tuple[float, float, float], Tuple[float, float, float]]:
    """Compute (p_correct, state_if_correct, state_if_incorrect) for unhinted M1 step in one pass."""
    p_init = params.p_init
    p_learn = params.p_learn
    s = params.s
    g = params.g
    a = params.a
    f = params.f

    if entry is None:
        m_prior = p_init
        s_curr = params.S0 if params.S0 > s_min else s_min
        r = 1.0
    else:
        m_prior, s_prev, t_last = entry
        s_curr = s_prev if s_prev > s_min else s_min
        dt_days = (float(obs_t) - t_last) / SECONDS_PER_DAY
        if dt_days <= 0.0:
            r = 1.0
        else:
            r = (1.0 + FORGETTING_F * (dt_days / s_curr)) ** (-0.5)

    m_eff = m_prior * r
    p = g + (1.0 - s - g) * m_eff
    if p < 1e-6:
        p = 1e-6
    elif p > 1.0 - 1e-6:
        p = 1.0 - 1e-6

    t_f = float(obs_t)

    # Branch y = 1 (correct, hints_used = 0)
    num1 = m_eff * (1.0 - s)
    den1 = num1 + (1.0 - m_eff) * g
    post1 = num1 / den1 if den1 > 0.0 else m_eff
    m1_next = post1 + (1.0 - post1) * p_learn
    s1_next = s_curr * (1.0 + a * (1.0 - r) * post1)
    if s1_next > MAX_STABILITY_DAYS:
        s1_next = MAX_STABILITY_DAYS

    # Branch y = 0 (incorrect, hints_used = 0)
    num0 = m_eff * s
    den0 = num0 + (1.0 - m_eff) * (1.0 - g)
    post0 = num0 / den0 if den0 > 0.0 else m_eff
    m0_next = post0 + (1.0 - post0) * p_learn
    s0_next = s_curr * f
    if s0_next < s_min:
        s0_next = s_min

    return p, (m1_next, s1_next, t_f), (m0_next, s0_next, t_f)


def m1_step_entry(
    entry: Optional[Tuple[float, float, float]],
    obs_t: float,
    score: float,
    hints_used: int,
    params: BktForgetParams = DEFAULT_PARAMS,
    s_min: float = DEFAULT_S_MIN,
) -> Tuple[float, float, float]:
    """Advance a single ``(m, S, t_last)`` state tuple using M1's exact update equations."""
    if entry is None:
        m_prior = params.p_init
        stability_curr = max(s_min, params.S0)
        r = 1.0
    else:
        m_prior, stability_prev, t_last = entry
        stability_curr = max(s_min, stability_prev)
        dt_days = max(0.0, (float(obs_t) - t_last) / SECONDS_PER_DAY)
        r = forgetting_retention(dt_days, stability_curr, s_min)

    # 1. Apply memory decay first
    m_eff = m_prior * r

    # 2. Tempered BKT posterior
    y = score >= CORRECT_SCORE_THRESHOLD
    if y:
        l1 = 1.0 - params.s
        l0 = params.g
    else:
        l1 = params.s
        l0 = 1.0 - params.g

    if hints_used > 0:
        l1 = l1 ** params.w_h
        l0 = l0 ** params.w_h

    num = m_eff * l1
    den = num + (1.0 - m_eff) * l0
    posterior = num / den if den > 0.0 else m_eff

    # 3. Learning transition
    m_next = posterior + (1.0 - posterior) * params.p_learn

    # 4. Stability update
    if y:
        stability_next = min(
            MAX_STABILITY_DAYS,
            stability_curr * (1.0 + params.a * (1.0 - r) * posterior),
        )
    else:
        stability_next = max(s_min, stability_curr * params.f)

    return (m_next, stability_next, float(obs_t))


class BktForgetPredictor(Predictor):
    """M1: Bayesian Knowledge Tracing with power-law forgetting and hint tempering.

    State per ``(student, concept)`` is ``(m, S, t_last)``:
      - ``m``: probability the concept is learned
      - ``S``: memory stability in days
      - ``t_last``: unix timestamp (seconds) of the previous observation on this concept

    Prediction at time ``t``:
      - No history: ``m = p_init``, ``R = 1.0``
      - Prior history: ``dt_days = max(0, (t - t_last) / 86400)``, ``R = forgetting_retention(dt_days, S)``
      - ``p = g + (1 - s - g) * m * R``

    Update after observation ``obs`` (with ``y = obs.score >= 0.6``):
      1. Decay: ``m_eff = m * R``
      2. Tempered BKT posterior with likelihoods ``(1 - s, g)`` if ``y`` else ``(s, 1 - g)``,
         raised to ``w_h`` when ``obs.hints_used > 0``:
           ``posterior = (m_eff * L1^w) / (m_eff * L1^w + (1 - m_eff) * L0^w)``
      3. Learning transition: ``m <- posterior + (1 - posterior) * p_learn``
      4. Stability update:
           - if ``y``: ``S <- S * (1 + a * (1 - R) * posterior)``
           - else:     ``S <- max(s_min, S * f)``
         Here ``h(posterior) = posterior`` is the simplest strictly increasing function on
         ``[0, 1]``: it scales stability growth by posterior confidence that the correct
         answer reflects genuine recall rather than guessing (and automatically damps
         stability growth when hints were used).
    """

    name: str = "M1_bkt_forget"

    def __init__(
        self,
        params: Optional[BktForgetParams] = None,
        s_min: float = DEFAULT_S_MIN,
        l2_reg: float = 1e-3,
        seed: int = 42,
        max_sweeps: int = 4,
        grid_points: int = 11,
        golden_steps: int = 12,
    ) -> None:
        self.params: BktForgetParams = params or DEFAULT_PARAMS
        self.s_min: float = float(s_min)
        self.l2_reg: float = float(l2_reg)
        self.seed: int = int(seed)
        self.max_sweeps: int = int(max_sweeps)
        self.grid_points: int = int(grid_points)
        self.golden_steps: int = int(golden_steps)

    def get_params(self) -> Dict[str, float]:
        return self.params.to_dict()

    def new_state(self) -> Dict[str, Tuple[float, float, float]]:
        return {}

    def predict(
        self,
        state: Dict[str, Tuple[float, float, float]],
        concept: str,
        t: float,
    ) -> float:
        return m1_predict_entry(state.get(concept), t, self.params, self.s_min)

    def update(
        self,
        state: Dict[str, Tuple[float, float, float]],
        obs: AnswerObs,
    ) -> Dict[str, Tuple[float, float, float]]:
        next_entry = m1_step_entry(
            state.get(obs.concept),
            obs.t,
            obs.score,
            obs.hints_used,
            self.params,
            self.s_min,
        )
        next_state = dict(state)
        next_state[obs.concept] = next_entry
        return next_state

    @staticmethod
    def _prepare_training_data(
        train_students: Dict[str, List[AnswerObs]],
    ) -> Tuple[List[List[Tuple[int, float, bool, bool]]], int, int]:
        concept_to_idx: Dict[str, int] = {}
        sequences: List[List[Tuple[int, float, bool, bool]]] = []
        total_events = 0

        for sid in sorted(train_students.keys()):
            events = train_students[sid]
            if not events:
                continue
            ordered = [
                obs
                for _, obs in sorted(
                    enumerate(events), key=lambda pair: (pair[1].t, pair[0])
                )
            ]
            seq: List[Tuple[int, float, bool, bool]] = []
            for obs in ordered:
                c_idx = concept_to_idx.get(obs.concept)
                if c_idx is None:
                    c_idx = len(concept_to_idx)
                    concept_to_idx[obs.concept] = c_idx
                seq.append(
                    (
                        c_idx,
                        float(obs.t) / SECONDS_PER_DAY,
                        obs.score >= CORRECT_SCORE_THRESHOLD,
                        obs.hints_used > 0,
                    )
                )
                total_events += 1
            sequences.append(seq)

        return sequences, len(concept_to_idx), total_events

    def _l2_penalty(self, vec: List[float]) -> float:
        if self.l2_reg <= 0.0:
            return 0.0
        sq_sum = 0.0
        for idx, name in enumerate(PARAM_NAMES):
            lo, hi, is_log = PARAM_SPECS[name]
            default_val = float(getattr(DEFAULT_PARAMS, name))
            val = vec[idx]
            if is_log:
                z = (math.log(val) - math.log(default_val)) / (math.log(hi) - math.log(lo))
            else:
                z = (val - default_val) / (hi - lo)
            sq_sum += z * z
        return self.l2_reg * sq_sum

    def _eval_objective_vec(
        self,
        sequences: List[List[Tuple[int, float, bool, bool]]],
        n_concepts: int,
        total_events: int,
        vec: List[float],
    ) -> float:
        if total_events == 0:
            return self._l2_penalty(vec)

        p_init, p_learn, s, g, w_h, s0, a, f = vec
        one_minus_s_g = 1.0 - s - g
        one_minus_s = 1.0 - s
        one_minus_g = 1.0 - g
        l1_t_hint = one_minus_s ** w_h
        l0_t_hint = g ** w_h
        l1_f_hint = s ** w_h
        l0_f_hint = one_minus_g ** w_h
        s_min = self.s_min
        f_const = FORGETTING_F

        total_loss = 0.0
        for seq in sequences:
            # Per-concept state slots: None until first observation
            m_arr: List[float] = [-1.0] * n_concepts
            s_arr: List[float] = [s0] * n_concepts
            t_arr: List[float] = [0.0] * n_concepts

            for c_idx, t_days, y, hinted in seq:
                m_prev = m_arr[c_idx]
                if m_prev < 0.0:
                    m_prior = p_init
                    s_curr = s0 if s0 > s_min else s_min
                    r = 1.0
                else:
                    m_prior = m_prev
                    s_curr = s_arr[c_idx]
                    if s_curr < s_min:
                        s_curr = s_min
                    dt = t_days - t_arr[c_idx]
                    if dt < 0.0:
                        dt = 0.0
                    r = (1.0 + f_const * (dt / s_curr)) ** (-0.5)

                p = g + one_minus_s_g * m_prior * r
                if p < 1e-6:
                    p = 1e-6
                elif p > 1.0 - 1e-6:
                    p = 1.0 - 1e-6

                total_loss -= math.log(p) if y else math.log(1.0 - p)

                m_eff = m_prior * r
                if y:
                    if hinted:
                        l1, l0 = l1_t_hint, l0_t_hint
                    else:
                        l1, l0 = one_minus_s, g
                else:
                    if hinted:
                        l1, l0 = l1_f_hint, l0_f_hint
                    else:
                        l1, l0 = s, one_minus_g

                num = m_eff * l1
                den = num + (1.0 - m_eff) * l0
                posterior = num / den if den > 0.0 else m_eff
                m_next = posterior + (1.0 - posterior) * p_learn

                if y:
                    s_next = s_curr * (1.0 + a * (1.0 - r) * posterior)
                    if s_next > MAX_STABILITY_DAYS:
                        s_next = MAX_STABILITY_DAYS
                else:
                    s_next = s_curr * f
                    if s_next < s_min:
                        s_next = s_min

                m_arr[c_idx] = m_next
                s_arr[c_idx] = s_next
                t_arr[c_idx] = t_days

        return (total_loss / float(total_events)) + self._l2_penalty(vec)

    def fit(self, train_students: Dict[str, List[AnswerObs]]) -> "BktForgetPredictor":
        """Fit shared parameters via deterministic coordinate descent + golden-section search."""
        sequences, n_concepts, total_events = self._prepare_training_data(train_students)
        if total_events == 0:
            self.params = DEFAULT_PARAMS
            return self

        vec = [float(getattr(DEFAULT_PARAMS, name)) for name in PARAM_NAMES]
        best_obj = self._eval_objective_vec(sequences, n_concepts, total_events, vec)

        rng = random.Random(self.seed)
        phi = (math.sqrt(5.0) - 1.0) / 2.0  # ~0.6180339887

        for _sweep in range(self.max_sweeps):
            order = list(range(len(PARAM_NAMES)))
            rng.shuffle(order)
            prev_vec = list(vec)
            prev_obj = best_obj

            for idx in order:
                name = PARAM_NAMES[idx]
                lo, hi, is_log = PARAM_SPECS[name]
                u_lo = math.log(lo) if is_log else lo
                u_hi = math.log(hi) if is_log else hi

                def eval_u(u_val: float) -> float:
                    raw_val = math.exp(u_val) if is_log else u_val
                    cand_val = max(lo, min(hi, raw_val))
                    cand_vec = list(vec)
                    cand_vec[idx] = cand_val
                    return self._eval_objective_vec(
                        sequences, n_concepts, total_events, cand_vec
                    )

                # 1. Coarse bounded grid scan to bracket the global 1D minimum
                n_pts = max(3, self.grid_points)
                step = (u_hi - u_lo) / float(n_pts - 1)
                grid_u = [u_lo + k * step for k in range(n_pts)]
                grid_obj = [eval_u(u) for u in grid_u]

                # Also check current coordinate value
                u_cur = math.log(vec[idx]) if is_log else vec[idx]
                best_j = min(range(n_pts), key=lambda k: grid_obj[k])
                best_u = grid_u[best_j]
                best_local = grid_obj[best_j]
                if best_obj < best_local:
                    best_u = u_cur
                    best_local = best_obj

                # Bracket around best grid index
                left_j = max(0, best_j - 1)
                right_j = min(n_pts - 1, best_j + 1)
                a_u = grid_u[left_j]
                b_u = grid_u[right_j]

                # 2. Golden-section refinement on [a_u, b_u]
                x1 = b_u - phi * (b_u - a_u)
                x2 = a_u + phi * (b_u - a_u)
                f1 = eval_u(x1)
                f2 = eval_u(x2)
                for _ in range(self.golden_steps):
                    if f1 < f2:
                        b_u = x2
                        x2 = x1
                        f2 = f1
                        x1 = b_u - phi * (b_u - a_u)
                        f1 = eval_u(x1)
                    else:
                        a_u = x1
                        x1 = x2
                        f1 = f2
                        x2 = a_u + phi * (b_u - a_u)
                        f2 = eval_u(x2)

                u_opt = x1 if f1 < f2 else x2
                obj_opt = f1 if f1 < f2 else f2
                if best_local < obj_opt:
                    u_opt = best_u
                    obj_opt = best_local

                if obj_opt < best_obj:
                    raw_opt = math.exp(u_opt) if is_log else u_opt
                    vec[idx] = max(lo, min(hi, raw_opt))
                    best_obj = obj_opt

            max_rel_change = max(
                abs(vec[i] - prev_vec[i]) / max(1e-9, abs(prev_vec[i]))
                for i in range(len(vec))
            )
            if (prev_obj - best_obj) < 1e-6 and max_rel_change < 1e-3:
                break

        self.params = BktForgetParams(**{name: vec[i] for i, name in enumerate(PARAM_NAMES)})
        return self


def _sigmoid(z: float) -> float:
    if z >= 0.0:
        ez = math.exp(-z)
        return 1.0 / (1.0 + ez)
    ez = math.exp(z)
    return ez / (1.0 + ez)


def _logit(p: float, eps: float = 1e-6) -> float:
    pc = clamp_prob(p, eps=eps)
    return math.log(pc / (1.0 - pc))


class BktForgetStudentOffsetPredictor(Predictor):
    """M2: M1 plus an online per-student logit ability offset ``u_student``.

    Prediction:
      ``p = sigmoid(logit(p_M1) + u_student)``

    State per student:
      ``(m1_state, u_student, n_student)`` starting at ``(m1.new_state(), 0.0, 0)``.

    Update after observing ``obs`` (with ``p`` evaluated strictly BEFORE seeing ``y``):
      ``K_u = K0 / (1 + n_student / n0)``
      ``u_student <- clip(u_student + K_u * (y - p), -3.0, 3.0)``
      ``n_student <- n_student + 1``

    M1 parameters are fitted once per training split via ``BktForgetPredictor.fit`` and
    held fixed while ``(K0, n0)`` are selected on bounded training grids.
    """

    name: str = "M2_bkt_forget_student"
    K0_GRID: Tuple[float, ...] = (0.0, 0.05, 0.10, 0.20, 0.35, 0.50, 0.75, 1.0)
    N0_GRID: Tuple[float, ...] = (2.0, 5.0, 10.0, 20.0, 50.0)

    def __init__(
        self,
        k0: float = 0.20,
        n0: float = 10.0,
        m1_kwargs: Optional[Dict[str, object]] = None,
        seed: int = 42,
    ) -> None:
        self.k0: float = float(k0)
        self.n0: float = float(n0)
        self.seed: int = int(seed)
        kwargs = dict(m1_kwargs or {})
        kwargs.setdefault("seed", self.seed)
        self.m1: BktForgetPredictor = BktForgetPredictor(**kwargs)  # type: ignore[arg-type]

    def get_params(self) -> Dict[str, float]:
        out = self.m1.get_params()
        out["K0"] = float(self.k0)
        out["n0"] = float(self.n0)
        return out

    def fit(
        self,
        train_students: Dict[str, List[AnswerObs]],
    ) -> "BktForgetStudentOffsetPredictor":
        """Fit M1 parameters on training students, hold them fixed, and fit (K0, n0)."""
        self.m1.fit(train_students)

        # Precompute M1 logits per training student (M1 state trajectory is independent of u_student)
        student_trajs: List[List[Tuple[float, float]]] = []
        total_events = 0
        for sid in sorted(train_students.keys()):
            events = train_students[sid]
            if not events:
                continue
            ordered = [
                obs
                for _, obs in sorted(
                    enumerate(events), key=lambda pair: (pair[1].t, pair[0])
                )
            ]
            st = self.m1.new_state()
            traj: List[Tuple[float, float]] = []
            for obs in ordered:
                p_m1 = self.m1.predict(st, obs.concept, obs.t)
                y = 1.0 if obs.score >= CORRECT_SCORE_THRESHOLD else 0.0
                traj.append((_logit(p_m1), y))
                st = self.m1.update(st, obs)
                total_events += 1
            student_trajs.append(traj)

        if total_events == 0:
            return self

        best_k0 = self.k0
        best_n0 = self.n0
        best_loss = float("inf")

        for cand_k0 in self.K0_GRID:
            n0_candidates = (self.N0_GRID[0],) if cand_k0 == 0.0 else self.N0_GRID
            for cand_n0 in n0_candidates:
                total_loss = 0.0
                for traj in student_trajs:
                    u = 0.0
                    for n_stu, (logit_m1, y) in enumerate(traj):
                        p = clamp_prob(_sigmoid(logit_m1 + u))
                        total_loss -= math.log(p) if y >= 0.5 else math.log(1.0 - p)
                        k_u = cand_k0 / (1.0 + float(n_stu) / cand_n0)
                        u_next = u + k_u * (y - p)
                        u = -3.0 if u_next < -3.0 else (3.0 if u_next > 3.0 else u_next)
                mean_loss = total_loss / float(total_events)
                if mean_loss < best_loss - 1e-12:
                    best_loss = mean_loss
                    best_k0 = cand_k0
                    best_n0 = cand_n0

        self.k0 = float(best_k0)
        self.n0 = float(best_n0)
        return self

    def new_state(self) -> Tuple[Dict[str, Tuple[float, float, float]], float, int]:
        return (self.m1.new_state(), 0.0, 0)

    def predict(
        self,
        state: Tuple[Dict[str, Tuple[float, float, float]], float, int],
        concept: str,
        t: float,
    ) -> float:
        m1_state, u_student, _ = state
        p_m1 = self.m1.predict(m1_state, concept, t)
        return clamp_prob(_sigmoid(_logit(p_m1) + u_student))

    def update(
        self,
        state: Tuple[Dict[str, Tuple[float, float, float]], float, int],
        obs: AnswerObs,
    ) -> Tuple[Dict[str, Tuple[float, float, float]], float, int]:
        m1_state, u_student, n_student = state
        p = self.predict(state, obs.concept, obs.t)
        y = 1.0 if obs.score >= CORRECT_SCORE_THRESHOLD else 0.0
        k_u = self.k0 / (1.0 + float(n_student) / self.n0)
        u_next = u_student + k_u * (y - p)
        if u_next < -3.0:
            u_next = -3.0
        elif u_next > 3.0:
            u_next = 3.0
        next_m1_state = self.m1.update(m1_state, obs)
        return (next_m1_state, u_next, n_student + 1)
