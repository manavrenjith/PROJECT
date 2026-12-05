"""Tests for exam-aware scheduler (Part B) and policy simulator (Part C)."""

import ast
from pathlib import Path
import random
import time

import pytest

from app.learner.events import AnswerObs
from app.learner.models.bkt_forget import (
    DEFAULT_PARAMS,
    SECONDS_PER_DAY,
    BktForgetParams,
    BktForgetPredictor,
)
from app.learner.scheduler import (
    DEFAULT_ACTIVITY_CATALOGUE,
    ActivityType,
    ConceptInfo,
    estimate_empirical_bayes_k,
    expected_after,
    expected_after_and_collapsed_state,
    exact_activity_branches,
    p_exam,
    plan_day,
    plan_horizon,
    shrink_weights,
)
from app.learner.simulate import (
    P5eExamAwarePolicy,
    P5sExamAwarePolicy,
    P5uExamAwarePolicy,
    SchedulingPolicy,
    SimCellConfig,
    generate_true_student_spec,
    simulate_cell,
    simulate_student_trajectory,
)

BASE_T = 1700000000.0


def test_scheduler_and_simulate_are_pure_stdlib():
    """scheduler.py and simulate.py must not import FastAPI, SQLAlchemy, numpy, scipy, or pandas."""
    learner_dir = Path(__file__).resolve().parent.parent / "app" / "learner"
    forbidden = ("fastapi", "sqlalchemy", "numpy", "scipy", "pandas", "app.services", "app.db")
    for fname in ("scheduler.py", "simulate.py"):
        fpath = learner_dir / fname
        tree = ast.parse(fpath.read_text(encoding="utf-8"), filename=str(fpath))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(forbidden), f"{fname} imports {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(forbidden), f"{fname} imports {node.module}"


def test_p_exam_equals_m1_prediction_at_exam_time():
    """p_exam must match BktForgetPredictor.predict(state, concept, t_exam) exactly."""
    params = BktForgetParams(p_init=0.28, p_learn=0.20, s=0.09, g=0.18, w_h=0.5, S0=6.0, a=1.7, f=0.45)
    m1 = BktForgetPredictor(params=params)
    t_now = BASE_T + 3.0 * SECONDS_PER_DAY
    t_exam = BASE_T + 17.0 * SECONDS_PER_DAY

    # Unseen concept
    assert p_exam(None, t_now, t_exam, params=params) == pytest.approx(
        m1.predict({}, "c1", t_exam), abs=1e-12
    )

    # Seen concept
    st = (0.72, 8.5, BASE_T)
    assert p_exam(st, t_now, t_exam, params=params) == pytest.approx(
        m1.predict({"c1": st}, "c1", t_exam), abs=1e-12
    )


def test_expected_after_matches_monte_carlo_for_k2():
    """Exact 2^k branch enumeration for k=2 must match Monte Carlo simulation within tolerance."""
    params = DEFAULT_PARAMS
    m1 = BktForgetPredictor(params=params)
    act = ActivityType(name="ACT_2", minutes=4.0, n_questions=2)
    t_now = BASE_T + 5.0 * SECONDS_PER_DAY
    t_exam = BASE_T + 15.0 * SECONDS_PER_DAY
    init_entry = (0.45, 4.0, BASE_T)

    exact_val = expected_after(init_entry, act, t_now, t_exam, params=params)

    rng = random.Random(12345)
    n_mc = 10000
    dt_q_sec = (act.minutes * 60.0) / float(act.n_questions)
    mc_sum = 0.0
    for _ in range(n_mc):
        st_dict = {"c1": init_entry}
        for j in range(act.n_questions):
            t_j = t_now + float(j + 1) * dt_q_sec
            p_j = m1.predict(st_dict, "c1", t_j)
            y_ok = rng.random() < p_j
            st_dict = m1.update(
                st_dict,
                AnswerObs(
                    student="mc",
                    concept="c1",
                    t=t_j,
                    score=1.0 if y_ok else 0.0,
                    correct=y_ok,
                    hints_used=0,
                    source="QUIZ",
                    grader="DETERMINISTIC",
                ),
            )
        mc_sum += m1.predict(st_dict, "c1", t_exam)

    mc_mean = mc_sum / float(n_mc)
    assert exact_val == pytest.approx(mc_mean, abs=0.015)


def test_gain_increases_with_weight_and_elapsed_time():
    """Higher exam weight and longer elapsed time since last practice both raise review gain."""
    act = ActivityType(name="QUIZ_3", minutes=6.0, n_questions=3)
    t_now = BASE_T + 14.0 * SECONDS_PER_DAY
    t_exam = BASE_T + 21.0 * SECONDS_PER_DAY

    # Same state, higher weight -> higher gain
    c_low = ConceptInfo("c_low", "M1", weight=2.0)
    c_high = ConceptInfo("c_high", "M1", weight=10.0)
    st = (0.80, 5.0, BASE_T + 7.0 * SECONDS_PER_DAY)
    dp = plan_day(
        {"c_low": st, "c_high": st},
        [c_low, c_high],
        activities=[act],
        t_now=t_now,
        t_exam=t_exam,
        minutes_budget=6.0,
    )
    assert len(dp.items) == 1
    assert dp.items[0].concept_id == "c_high"

    # Longer elapsed time since last practice -> larger gain of reviewing
    st_recent = (0.85, 5.0, t_now - 0.1 * SECONDS_PER_DAY)
    st_stale = (0.85, 5.0, t_now - 12.0 * SECONDS_PER_DAY)
    gain_recent = expected_after(st_recent, act, t_now, t_exam) - p_exam(st_recent, t_now, t_exam)
    gain_stale = expected_after(st_stale, act, t_now, t_exam) - p_exam(st_stale, t_now, t_exam)
    assert gain_stale > gain_recent > 0.0


def test_state_collapse_approximation_is_close_to_exact_mixture():
    """Collapsed (mean_m, mean_S) state produces exam predictions close to the exact branch mixture."""
    act = ActivityType(name="QUIZ_4", minutes=8.0, n_questions=4)
    follow_act = ActivityType(name="QUICK_2", minutes=4.0, n_questions=2)
    t_now = BASE_T + 4.0 * SECONDS_PER_DAY
    t_next = BASE_T + 7.0 * SECONDS_PER_DAY
    t_exam = BASE_T + 18.0 * SECONDS_PER_DAY

    test_states = [
        None,
        (0.25, 3.0, BASE_T),
        (0.65, 5.0, BASE_T),
        (0.90, 10.0, BASE_T),
    ]
    max_err_immediate = 0.0
    max_err_followup = 0.0
    for st in test_states:
        branches = exact_activity_branches(st, act, t_now)
        exact_p, collapsed = expected_after_and_collapsed_state(st, act, t_now, t_exam)
        collapsed_p = p_exam(collapsed, t_now, t_exam)
        max_err_immediate = max(max_err_immediate, abs(exact_p - collapsed_p))

        exact_followup = sum(
            prob * expected_after(b_st, follow_act, t_next, t_exam)
            for prob, b_st in branches
        )
        collapsed_followup = expected_after(collapsed, follow_act, t_next, t_exam)
        max_err_followup = max(max_err_followup, abs(exact_followup - collapsed_followup))

    assert max_err_immediate <= 0.02
    assert max_err_followup <= 0.02


def test_planner_constraints_horizon_edge_cases_and_speed():
    """Verify budget cap, per-concept cap, all edge cases, horizon rollout, and <100ms runtime."""
    concepts = [ConceptInfo(f"c{i:02d}", f"M{i % 5}", float(i + 1)) for i in range(60)]
    states = {f"c{i:02d}": (0.4, 4.0, BASE_T - 2.0 * SECONDS_PER_DAY) for i in range(0, 60, 2)}
    t_now = BASE_T
    t_exam = BASE_T + 14.0 * SECONDS_PER_DAY

    # 1. Performance (< 100 ms for 60 concepts x 3 activities)
    t0 = time.perf_counter()
    dp = plan_day(states, concepts, DEFAULT_ACTIVITY_CATALOGUE, t_now=t_now, t_exam=t_exam, minutes_budget=90.0)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 100.0, f"plan_day took {elapsed_ms:.2f} ms (>= 100 ms)"

    # Budget and per-concept cap (max 2)
    assert dp.minutes_used <= 90.0 + 1e-9
    per_c = {}
    for item in dp.items:
        per_c[item.concept_id] = per_c.get(item.concept_id, 0) + 1
        assert per_c[item.concept_id] <= 2

    # 2. Concept with no history
    dp_unseen = plan_day({}, [ConceptInfo("unseen_c", "M1", 5.0)], t_now=t_now, t_exam=t_exam, minutes_budget=10.0)
    assert len(dp_unseen.items) >= 1
    assert dp_unseen.items[0].days_since_last_practice is None

    # 3. All weights zero -> fallback equal small weights & flagged
    zero_concepts = [ConceptInfo("a", "M1", 0.0), ConceptInfo("b", "M1", 0.0)]
    dp_zero_w = plan_day({}, zero_concepts, t_now=t_now, t_exam=t_exam, minutes_budget=10.0)
    assert dp_zero_w.used_fallback_weights is True
    assert len(dp_zero_w.items) >= 1
    assert dp_zero_w.items[0].concept_id == "a"  # deterministic tie-break by concept_id

    # 4. No exam date -> 21-day default & assumed_exam_date=True
    dp_no_exam = plan_day({}, zero_concepts, t_now=t_now, t_exam=None, minutes_budget=10.0)
    assert dp_no_exam.assumed_exam_date is True
    assert len(dp_no_exam.items) >= 1

    # 5. Exam already past -> empty plan with reason
    dp_past = plan_day({}, concepts[:3], t_now=t_now, t_exam=t_now - 60.0, minutes_budget=30.0)
    assert dp_past.items == ()
    assert dp_past.reason is not None

    # 6. Zero budget -> empty plan with reason
    dp_zero_b = plan_day({}, concepts[:3], t_now=t_now, t_exam=t_exam, minutes_budget=0.0)
    assert dp_zero_b.items == ()
    assert dp_zero_b.reason is not None

    # 7. Horizon planning rolls expected states forward
    hp = plan_horizon({}, concepts[:5], n_days=3, daily_minutes_budget=12.0, t_now=t_now, t_exam=t_exam)
    assert len(hp.days) == 3
    assert hp.total_minutes_used > 0.0
    assert len(hp.final_states) > 0


def test_simulator_hides_true_state_and_is_deterministic():
    """Policies never receive true parameters/states, and identical seeds give identical outputs."""
    cell = SimCellConfig(
        days_left=5,
        budget=20.0,
        n_concepts=6,
        weight_shape="peaked",
        misspecification="moderate",
    )
    spec = generate_true_student_spec(cell, seed=99)

    seen_calls = []

    class SpyPolicy(SchedulingPolicy):
        name = "Spy"

        def plan(self, concepts, activities, t_now, t_exam, minutes_budget, rng):
            # Must receive ConceptInfo with noisy estimated_weights, never TrueStudentSpec
            assert tuple(concepts) == spec.estimated_weights
            assert all(isinstance(c, ConceptInfo) for c in concepts)
            seen_calls.append((t_now, minutes_budget))
            return [(concepts[0].concept_id, activities[0])]

        def observe(self, obs):
            assert isinstance(obs, AnswerObs)

    exp_s, samp_s = simulate_student_trajectory(
        spec, "Spy", seed=77, policy_factory=lambda: SpyPolicy()
    )
    assert len(seen_calls) > 0
    assert exp_s >= 0.0 and samp_s >= 0.0

    # Determinism across runs with same seed
    r1 = simulate_cell(cell, n_students=15, seed=42, n_bootstrap=50)
    r2 = simulate_cell(cell, n_students=15, seed=42, n_bootstrap=50)
    assert r1 == r2


def test_shrink_weights_properties():
    """Verify shrinkage sums correctly, matches raw at k=0, approaches uniform at large k, and gives zero-count > 0."""
    counts = [10.0, 5.0, 0.0, 3.0, 0.0]
    n = len(counts)
    total_marks = 100.0

    # 1. k=0 matches raw counts (scaled to total_marks when requested, or raw sum when None)
    w_raw = shrink_weights(counts, k=0.0, total_marks=None)
    assert w_raw == pytest.approx(counts, abs=1e-12)

    w_k0 = shrink_weights(counts, k=0.0, total_marks=total_marks)
    assert sum(w_k0) == pytest.approx(total_marks, abs=1e-12)
    expected_raw_scaled = [total_marks * (c / sum(counts)) for c in counts]
    assert w_k0 == pytest.approx(expected_raw_scaled, abs=1e-12)
    assert w_k0[2] == 0.0
    assert w_k0[4] == 0.0

    # 2. Positive k gives zero-count concepts strictly positive weight and preserves total_marks
    for k in (1.0, 2.0, 4.0, 8.0):
        w_k = shrink_weights(counts, k=k, total_marks=total_marks)
        assert sum(w_k) == pytest.approx(total_marks, abs=1e-12)
        assert w_k[2] > 0.0
        assert w_k[4] > 0.0
        # Zero-count weight formula: 100 * (k / n) / (total + k)
        expected_zero = total_marks * (k / n) / (sum(counts) + k)
        assert w_k[2] == pytest.approx(expected_zero, abs=1e-12)

    # 3. Large k approaches uniform (total_marks / n)
    w_large = shrink_weights(counts, k=1_000_000.0, total_marks=total_marks)
    assert sum(w_large) == pytest.approx(total_marks, abs=1e-12)
    uniform = total_marks / float(n)
    for w in w_large:
        assert w == pytest.approx(uniform, abs=1e-3)

    # 4. P5sExamAwarePolicy preserves total marks and gives unseen concepts positive weight
    concepts = [
        ConceptInfo(f"c{i}", "M1", c * (5.0 / 3.0))
        for i, c in enumerate(counts)
    ]
    p5s = P5sExamAwarePolicy(k=4.0)
    smoothed = p5s.smoothed_concepts(concepts)
    assert sum(c.weight for c in smoothed) == pytest.approx(sum(c.weight for c in concepts), abs=1e-12)
    assert all(c.weight > 0.0 for c in smoothed)


def test_p5u_and_p5e_empirical_bayes_shrinkage():
    """Verify P5u uniform weights and P5e dispersion-based k estimation bounds and behaviour."""
    concepts = [
        ConceptInfo("c0", "M1", 10.0),
        ConceptInfo("c1", "M1", 2.0),
        ConceptInfo("c2", "M1", 0.0),
        ConceptInfo("c3", "M1", 8.0),
    ]

    # P5u gives strictly uniform weights summing to total marks
    u_concepts = P5uExamAwarePolicy.uniform_concepts(concepts)
    assert len(u_concepts) == 4
    assert all(c.weight == pytest.approx(5.0, abs=1e-12) for c in u_concepts)

    # Pure uniform counts -> k_hat hits upper bound 64.0
    assert estimate_empirical_bayes_k([3, 3, 3, 3]) == pytest.approx(64.0, abs=1e-12)
    # Zero total -> 64.0
    assert estimate_empirical_bayes_k([0, 0, 0, 0]) == pytest.approx(64.0, abs=1e-12)
    # Concentrating all items in 1 concept -> k_hat hits lower bound 0.0
    assert estimate_empirical_bayes_k([60, 0, 0, 0]) == pytest.approx(0.0, abs=1e-12)

    # Peaked vs near-uniform counts: near-uniform gets larger k_hat than peaked
    k_flat_like = estimate_empirical_bayes_k([2, 1, 2, 1, 2, 1, 2, 1])
    k_peaked_like = estimate_empirical_bayes_k([10, 2, 0, 0, 0, 0, 0, 0])
    assert 0.0 <= k_peaked_like < k_flat_like <= 64.0

    # P5eExamAwarePolicy preserves total marks and stays bounded
    p5e = P5eExamAwarePolicy()
    smoothed = p5e.smoothed_concepts(concepts)
    assert sum(c.weight for c in smoothed) == pytest.approx(sum(c.weight for c in concepts), abs=1e-12)
    assert all(c.weight > 0.0 for c in smoothed)
