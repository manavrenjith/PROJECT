"""Tests for the pure-Python learner package, baselines, M1, metrics, replay, and DB loader."""

import ast
from datetime import datetime, timedelta, timezone
import math
from pathlib import Path
import sys
import uuid

import pytest

from app.core.security import hash_password
from app.db.models.answer_event import AnswerEvent
from app.db.models.concept import Concept
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.learner.db import hash_student_id, load_answer_observations
from app.learner.events import AnswerObs
from app.learner.metrics import accuracy, auc, brier, ece, log_loss
from app.learner.models.baselines import (
    CurrentPadamPredictor,
    EmaPredictor,
    GlobalMeanPredictor,
)
from app.learner.models.bkt_forget import (
    FORGETTING_F,
    BktForgetParams,
    BktForgetPredictor,
    forgetting_retention,
)
from app.learner.replay import (
    check_data_sufficiency,
    make_student_folds,
    run_replay,
    write_replay_outputs,
)
from app.learner.synthetic import (
    TRUE_MATCHING_PARAMS,
    generate_matching_students,
    generate_violating_students,
)
from scripts import replay_eval

BASE_T = 1700000000.0
DAY_SEC = 86400.0


def _obs(
    student: str = "s1",
    concept: str = "c1",
    t: float = BASE_T,
    score: float = 1.0,
    correct: bool = True,
    hints_used: int = 0,
    source: str = "QUIZ",
    grader: str = "DETERMINISTIC",
) -> AnswerObs:
    return AnswerObs(
        student=student,
        concept=concept,
        t=t,
        score=score,
        correct=correct,
        hints_used=hints_used,
        source=source,
        grader=grader,
    )


# ==============================================================================
# 1. PURE LIBRARY ISOLATION & FORGETTING IDENTITY
# ==============================================================================


def test_learner_library_avoids_fastapi_sqlalchemy_and_services():
    """All modules in app/learner except db.py must not import FastAPI, SQLAlchemy, or app.services."""
    learner_dir = Path(__file__).resolve().parent.parent / "app" / "learner"
    forbidden_prefixes = ("fastapi", "sqlalchemy", "app.services", "app.db", "app.core")

    py_files = [p for p in learner_dir.rglob("*.py") if p.name != "db.py"]
    assert len(py_files) >= 6

    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(forbidden_prefixes), (
                        f"{py_file} imports forbidden module {alias.name}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(forbidden_prefixes), (
                    f"{py_file} imports forbidden module {node.module}"
                )


def test_forgetting_curve_identity_at_dt_equals_s():
    """R(S, S) = (1 + (19/81) * S / S)^(-0.5) = (100/81)^(-0.5) = 0.9 exactly."""
    assert FORGETTING_F == pytest.approx(19.0 / 81.0, abs=1e-15)
    for stability in (0.5, 1.0, 4.0, 14.25, 60.0):
        assert forgetting_retention(stability, stability) == pytest.approx(0.9, abs=1e-12)
    assert forgetting_retention(0.0, 5.0) == pytest.approx(1.0, abs=1e-12)
    assert forgetting_retention(10.0, 5.0) < forgetting_retention(5.0, 5.0) < 1.0


# ==============================================================================
# 2. MODEL MECHANICS, HINTS, BOUNDS, AND FAST OBJECTIVE EQUIVALENCE
# ==============================================================================


def test_m1_fast_objective_matches_online_predict_update():
    """Ensure vectorized training loss helper matches online predict/update to machine precision."""
    students = generate_matching_students(n_students=12, n_concepts=4, events_per_student=15, seed=7)
    params = BktForgetParams(p_init=0.3, p_learn=0.2, s=0.12, g=0.18, w_h=0.6, S0=3.5, a=1.4, f=0.55)
    model = BktForgetPredictor(params=params, l2_reg=1e-3)

    sequences, n_concepts, total_events = model._prepare_training_data(students)
    vec = [float(getattr(params, name)) for name in ("p_init", "p_learn", "s", "g", "w_h", "S0", "a", "f")]
    fast_obj = model._eval_objective_vec(sequences, n_concepts, total_events, vec)

    # Compute exact same objective using public new_state / predict / update
    total_loss = 0.0
    for sid in sorted(students.keys()):
        state = model.new_state()
        for obs in sorted(students[sid], key=lambda o: o.t):
            p = model.predict(state, obs.concept, obs.t)
            y = obs.score >= 0.6
            total_loss -= math.log(p) if y else math.log(1.0 - p)
            state = model.update(state, obs)
    manual_obj = (total_loss / float(total_events)) + model._l2_penalty(vec)

    assert fast_obj == pytest.approx(manual_obj, abs=1e-12)


def test_m1_hint_tempering_stability_and_threshold():
    """Verify w_h hint tempering, stability growth/decay, and 0.6 correctness threshold."""
    params = BktForgetParams(p_init=0.30, p_learn=0.10, s=0.10, g=0.20, w_h=0.40, S0=5.0, a=2.0, f=0.5)
    model = BktForgetPredictor(params=params, s_min=0.25)

    # Hint tempering: a correct answer with hints moves m up less than without hints
    s0 = model.new_state()
    s_no_hint = model.update(s0, _obs(t=BASE_T, score=1.0, correct=True, hints_used=0))
    s_hinted = model.update(s0, _obs(t=BASE_T, score=1.0, correct=True, hints_used=2))
    assert s_no_hint["c1"][0] > s_hinted["c1"][0] > params.p_init

    # Stability grows more on larger gap (smaller R) when correct
    s_short_gap = model.update(s_no_hint, _obs(t=BASE_T + 0.5 * DAY_SEC, score=1.0, correct=True))
    s_long_gap = model.update(s_no_hint, _obs(t=BASE_T + 10.0 * DAY_SEC, score=1.0, correct=True))
    assert s_long_gap["c1"][1] > s_short_gap["c1"][1] > params.S0

    # Failure reduces stability down to floor s_min
    s_fail = model.update(s_no_hint, _obs(t=BASE_T + DAY_SEC, score=0.59, correct=False))
    assert s_fail["c1"][1] == pytest.approx(params.S0 * params.f, abs=1e-12)

    # Threshold 0.6 counts as correct
    s_thresh = model.update(s_no_hint, _obs(t=BASE_T + 5.0 * DAY_SEC, score=0.60, correct=True))
    assert s_thresh["c1"][1] > params.S0


def test_all_models_predict_strictly_between_0_and_1():
    """Every model must return predictions strictly inside (0, 1) across extreme histories."""
    train = {
        "tr_1": [_obs("tr_1", "c1", BASE_T + i * DAY_SEC, 1.0 if i % 2 == 0 else 0.0, i % 2 == 0) for i in range(10)],
        "tr_2": [_obs("tr_2", "c1", BASE_T + i * DAY_SEC, 0.0, False) for i in range(5)],
    }
    models = [
        GlobalMeanPredictor().fit(train),
        CurrentPadamPredictor().fit(train),
        EmaPredictor(alpha=1.0).fit(train),
        BktForgetPredictor(max_sweeps=1).fit(train),
    ]

    extremes = [
        _obs("te", "unseen", BASE_T, 0.0, False, hints_used=0),
        _obs("te", "c1", BASE_T + DAY_SEC, 0.0, False, hints_used=0),
        _obs("te", "c1", BASE_T + 2 * DAY_SEC, 1.0, True, hints_used=3),
        _obs("te", "c1", BASE_T + 5000 * DAY_SEC, 1.0, True, hints_used=0),
    ]
    for model in models:
        st = model.new_state()
        for obs in extremes:
            p = model.predict(st, obs.concept, obs.t)
            assert 0.0 < p < 1.0, f"{model.name} produced out-of-bounds p={p}"
            st = model.update(st, obs)


# ==============================================================================
# 3. METRICS AGAINST HAND-COMPUTED VALUES
# ==============================================================================


def test_metrics_against_hand_computed_values_and_auc_ties():
    """Verify auc (with ties), log_loss, brier, ece (10 bins), and accuracy@0.5 by hand."""
    # Hand-computed dataset:
    # y = [1, 0, 1, 0]
    # p = [0.8, 0.5, 0.5, 0.2]
    #
    # 1. log_loss:
    #    - (ln(0.8) + ln(1 - 0.5) + ln(0.5) + ln(1 - 0.2)) / 4
    #    = -(2*ln(0.8) + 2*ln(0.5)) / 4 = -0.5 * (ln(0.8) + ln(0.5))
    # 2. brier:
    #    ((0.8-1)^2 + (0.5-0)^2 + (0.5-1)^2 + (0.2-0)^2) / 4
    #    = (0.04 + 0.25 + 0.25 + 0.04) / 4 = 0.58 / 4 = 0.145
    # 3. accuracy@0.5 (pred = 1 if p >= 0.5 else 0 -> [1, 1, 1, 0]):
    #    3 / 4 = 0.75
    # 4. ece (10 equal-width bins):
    #    - bin 2 [0.2, 0.3): {0.2 -> y=0}, n=1, |0 - 0.2| = 0.2
    #    - bin 5 [0.5, 0.6): {0.5 -> y=0, 0.5 -> y=1}, n=2, |0.5 - 0.5| = 0.0
    #    - bin 8 [0.8, 0.9): {0.8 -> y=1}, n=1, |1.0 - 0.8| = 0.2
    #    ECE = (1/4)*0.2 + (2/4)*0.0 + (1/4)*0.2 = 0.10
    # 5. auc with ties:
    #    Pairwise (pos, neg):
    #      (0.8 vs 0.5)=1.0, (0.8 vs 0.2)=1.0, (0.5 vs 0.5)=0.5, (0.5 vs 0.2)=1.0
    #    AUC = 3.5 / 4 = 0.875
    y = [1, 0, 1, 0]
    p = [0.8, 0.5, 0.5, 0.2]

    expected_ll = -0.5 * (math.log(0.8) + math.log(0.5))
    assert log_loss(y, p) == pytest.approx(expected_ll, abs=1e-12)
    assert brier(y, p) == pytest.approx(0.145, abs=1e-12)
    assert accuracy(y, p, threshold=0.5) == pytest.approx(0.75, abs=1e-12)
    assert ece(y, p, n_bins=10) == pytest.approx(0.10, abs=1e-12)
    assert auc(y, p) == pytest.approx(0.875, abs=1e-12)

    # Edge cases for AUC
    assert auc([0, 1, 0, 1], [0.1, 0.9, 0.2, 0.8]) == pytest.approx(1.0, abs=1e-12)
    assert auc([0, 1, 0, 1], [0.9, 0.1, 0.8, 0.2]) == pytest.approx(0.0, abs=1e-12)
    assert auc([0, 1, 0, 1], [0.5, 0.5, 0.5, 0.5]) == pytest.approx(0.5, abs=1e-12)
    assert math.isnan(auc([1, 1, 1], [0.7, 0.8, 0.9]))


# ==============================================================================
# 4. LEAKAGE, DISJOINT FOLDS, AND DETERMINISM TESTS
# ==============================================================================


def test_no_future_leakage_across_all_models():
    """Changing labels or timestamps at or after index i must never alter prediction for event i."""
    train_data = generate_matching_students(n_students=10, n_concepts=3, events_per_student=12, seed=11)
    models = [
        GlobalMeanPredictor().fit(train_data),
        CurrentPadamPredictor().fit(train_data),
        EmaPredictor().fit(train_data),
        BktForgetPredictor(max_sweeps=2, seed=11).fit(train_data),
    ]

    seq_orig = [
        _obs("te", "c1", BASE_T + 0 * DAY_SEC, 1.0, True, 0),
        _obs("te", "c2", BASE_T + 1 * DAY_SEC, 0.0, False, 1),
        _obs("te", "c1", BASE_T + 3 * DAY_SEC, 0.0, False, 0),
        _obs("te", "c1", BASE_T + 6 * DAY_SEC, 1.0, True, 0),
        _obs("te", "c1", BASE_T + 12 * DAY_SEC, 1.0, True, 0),
    ]

    for target_idx in range(len(seq_orig)):
        # Mutate labels, scores, hints, AND timestamps for events >= target_idx
        seq_mut = list(seq_orig)
        for k in range(target_idx, len(seq_mut)):
            o = seq_mut[k]
            # For event target_idx itself, keep query timestamp o.t unchanged when testing label/future mutation;
            # for strictly future events > target_idx, mutate both labels AND timestamps.
            new_t = o.t if k == target_idx else o.t + 999.0 * DAY_SEC
            seq_mut[k] = AnswerObs(
                student=o.student,
                concept=o.concept,
                t=new_t,
                score=0.0 if o.score >= 0.6 else 1.0,
                correct=not o.correct,
                hints_used=o.hints_used + 3,
                source=o.source,
                grader=o.grader,
            )

        for model in models:
            st_a = model.new_state()
            st_b = model.new_state()
            for j in range(target_idx):
                st_a = model.update(st_a, seq_orig[j])
                st_b = model.update(st_b, seq_mut[j])
            p_a = model.predict(st_a, seq_orig[target_idx].concept, seq_orig[target_idx].t)
            p_b = model.predict(st_b, seq_mut[target_idx].concept, seq_mut[target_idx].t)
            assert p_a == p_b, f"Future leakage detected in {model.name} at i={target_idx}"


def test_student_folds_disjoint_and_replay_deterministic(tmp_path: Path):
    """Folds must be strictly disjoint and replay output must be identical for the same seed."""
    sids = [f"stu_{i:02d}" for i in range(25)]
    folds = make_student_folds(sids, n_folds=5, seed=99)
    assert len(folds) == 5
    seen = set()
    for f in folds:
        assert len(f) == 5
        assert seen.isdisjoint(f)
        seen.update(f)
    assert seen == set(sids)

    data = generate_matching_students(n_students=25, n_concepts=4, events_per_student=22, seed=5)
    r1 = run_replay(data, dataset_name="det_test", n_folds=5, n_bootstrap=50, seed=123)
    r2 = run_replay(data, dataset_name="det_test", n_folds=5, n_bootstrap=50, seed=123)
    assert r1.to_dict() == r2.to_dict()

    # Temporal split determinism
    rt1 = run_replay(data, dataset_name="det_temp", temporal_frac=0.7, n_bootstrap=50, seed=123)
    rt2 = run_replay(data, dataset_name="det_temp", temporal_frac=0.7, n_bootstrap=50, seed=123)
    assert rt1.to_dict() == rt2.to_dict()

    md_path, json_path = write_replay_outputs(r1, tmp_path, stem="det_test")
    assert md_path.exists() and json_path.exists()


# ==============================================================================
# 5. SYNTHETIC SANITY & VIOLATING PROCESS TESTS
# ==============================================================================


def test_synthetic_matching_parameter_recovery_and_sanity_ranking():
    """On M1-generated data, M1 recovers parameters within tolerance and beats B0, B1, B2 in log-loss."""
    students = generate_matching_students(
        n_students=120,
        n_concepts=6,
        events_per_student=45,
        params=TRUE_MATCHING_PARAMS,
        seed=42,
    )

    # (a) Parameter recovery check on full synthetic training set
    model = BktForgetPredictor(seed=42, max_sweeps=4)
    model.fit(students)
    fitted = model.params
    assert abs(fitted.p_init - TRUE_MATCHING_PARAMS.p_init) <= 0.08
    assert abs(fitted.p_learn - TRUE_MATCHING_PARAMS.p_learn) <= 0.08
    assert abs(fitted.s - TRUE_MATCHING_PARAMS.s) <= 0.06
    assert abs(fitted.g - TRUE_MATCHING_PARAMS.g) <= 0.06
    assert abs(fitted.w_h - TRUE_MATCHING_PARAMS.w_h) <= 0.35
    assert abs(fitted.S0 - TRUE_MATCHING_PARAMS.S0) <= 2.5
    assert abs(fitted.a - TRUE_MATCHING_PARAMS.a) <= 1.0
    assert abs(fitted.f - TRUE_MATCHING_PARAMS.f) <= 0.20

    # (b) Replay sanity check: M1 beats B0, B1, B2 in overall log-loss
    report = run_replay(students, dataset_name="matching_check", n_folds=5, n_bootstrap=200, seed=42)
    overall = report.segments["overall"]
    m1_ll = overall["M1_bkt_forget"].metrics["log_loss"].value
    assert m1_ll is not None
    for baseline in ("B0_global_mean", "B1_padam_current", "B2_ema"):
        b_ll = overall[baseline].metrics["log_loss"].value
        assert b_ll is not None
        assert m1_ll < b_ll, f"Expected M1 ({m1_ll:.4f}) < {baseline} ({b_ll:.4f})"


def test_synthetic_violating_process_completes_cleanly():
    """Violating process evaluates all models and reports valid paired bootstrap intervals."""
    students = generate_violating_students(
        n_students=40, n_concepts=6, events_per_student=30, seed=101
    )
    report = run_replay(students, dataset_name="violating_check", n_folds=5, n_bootstrap=100, seed=42)
    overall = report.segments["overall"]
    assert set(overall.keys()) == {"B0_global_mean", "B1_padam_current", "B2_ema", "M1_bkt_forget"}
    for rep in overall.values():
        assert rep.n_events == 1200
        assert rep.n_students == 40
        assert rep.metrics["log_loss"].value is not None
        assert rep.metrics["auc"].value is not None
        assert "log_loss" in rep.paired_diff_vs_b1
        assert "auc" in rep.paired_diff_vs_b1


# ==============================================================================
# 6. DATA-SUFFICIENCY GUARD & DB LOADER HASHING TESTS
# ==============================================================================


def test_data_sufficiency_guard_and_strict_cli(tmp_path: Path, monkeypatch):
    """Data-sufficiency guard warns below 20 students / 500 events and exits non-zero with --strict."""
    small = generate_matching_students(n_students=10, n_concepts=3, events_per_student=20, seed=1)
    status = check_data_sufficiency(small)
    assert status.is_sufficient is False
    assert status.warning is not None

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "replay_eval.py",
            "--data",
            "synthetic",
            "--synthetic-mode",
            "matching",
            "--n-students",
            "10",
            "--events-per-student",
            "20",
            "--bootstrap",
            "20",
            "--strict",
            "--output-dir",
            str(tmp_path),
        ],
    )
    exit_code = replay_eval.main()
    assert exit_code != 0


@pytest.mark.asyncio
async def test_db_loader_hashes_user_ids_and_applies_filters():
    """Verify db.py filters answer_events cleanly and one-way hashes user IDs with salt."""
    async with async_session_factory() as db:
        u1 = User(
            username="learner_u1",
            email="u1@example.com",
            password_hash=hash_password("Pass123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        u2 = User(
            username="learner_u2",
            email="u2@example.com",
            password_hash=hash_password("Pass123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        subj = Subject(code="CST401", name="AI", branch="CSE", semester="S7")
        db.add_all([u1, u2, subj])
        await db.flush()

        c1 = Concept(subject_id=subj.id, module="Module 1", topic="A* Search", canonical_key="a* search")
        db.add(c1)
        await db.flush()

        t0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
        events = [
            AnswerEvent(
                user_id=u1.id, subject_id=subj.id, concept_id=c1.id,
                source="QUIZ", grader="DETERMINISTIC", score=1.0, is_correct=True,
                hints_used=0, created_at=t0,
            ),
            AnswerEvent(
                user_id=u1.id, subject_id=subj.id, concept_id=c1.id,
                source="QUIZ", grader="DETERMINISTIC", score=0.0, is_correct=False,
                hints_used=1, created_at=t0 + timedelta(days=2),
            ),
            AnswerEvent(
                user_id=u1.id, subject_id=subj.id, concept_id=c1.id,
                source="LEGACY", grader="LEGACY", score=1.0, is_correct=True,
                hints_used=0, created_at=t0 + timedelta(days=5),
            ),
            AnswerEvent(
                user_id=u2.id, subject_id=subj.id, concept_id=c1.id,
                source="QUIZ", grader="DETERMINISTIC", score=1.0, is_correct=True,
                hints_used=0, created_at=t0 + timedelta(days=1),
            ),
        ]
        db.add_all(events)
        await db.commit()
        u1_id = u1.id
        u2_id = u2.id

    salt = "unit-test-salt"
    expected_u1_hash = hash_student_id(u1_id, salt)
    expected_u2_hash = hash_student_id(u2_id, salt)

    async with async_session_factory() as db:
        # Filter by source=QUIZ, min_events_per_student=2 -> only u1 returned (2 QUIZ rows, u2 has 1)
        loaded = await load_answer_observations(
            db=db,
            sources="QUIZ",
            graders="DETERMINISTIC",
            subject_code="CST401",
            start_date=t0 - timedelta(hours=1),
            end_date=t0 + timedelta(days=3),
            min_events_per_student=2,
            salt=salt,
        )

    assert list(loaded.keys()) == [expected_u1_hash]
    assert len(loaded[expected_u1_hash]) == 2
    assert expected_u1_hash != str(u1_id)
    assert expected_u2_hash != str(u2_id)
    for obs in loaded[expected_u1_hash]:
        assert str(u1_id) not in obs.student
        assert "learner_u1" not in obs.student
        assert "u1@example.com" not in obs.student
        assert obs.source == "QUIZ"
        assert obs.grader == "DETERMINISTIC"
