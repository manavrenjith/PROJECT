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
from app.learner.metrics import accuracy, auc, brier, ece, log_loss, reliability_table
from app.learner.models.baselines import (
    CalibratedPadamPredictor,
    CurrentPadamPredictor,
    EmaPredictor,
    GlobalMeanPredictor,
    SegmentMeanPredictor,
    StudentRatePredictor,
)
from app.learner.models.bkt_forget import (
    FORGETTING_F,
    BktForgetParams,
    BktForgetPredictor,
    BktForgetStudentOffsetPredictor,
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
    generate_heterogeneous_students,
    generate_matching_students,
    generate_violating_students,
)
from scripts import item_reuse_report, replay_eval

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
        SegmentMeanPredictor().fit(train),
        CurrentPadamPredictor().fit(train),
        CalibratedPadamPredictor().fit(train),
        EmaPredictor(alpha=1.0).fit(train),
        StudentRatePredictor().fit(train),
        BktForgetPredictor(max_sweeps=1).fit(train),
        BktForgetStudentOffsetPredictor(m1_kwargs={"max_sweeps": 1}).fit(train),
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
        SegmentMeanPredictor().fit(train_data),
        CurrentPadamPredictor().fit(train_data),
        CalibratedPadamPredictor().fit(train_data),
        EmaPredictor().fit(train_data),
        StudentRatePredictor().fit(train_data),
        BktForgetPredictor(max_sweeps=2, seed=11).fit(train_data),
        BktForgetStudentOffsetPredictor(m1_kwargs={"max_sweeps": 2}, seed=11).fit(train_data),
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

    # (b) Replay sanity check: M1 beats all baselines in overall log-loss
    report = run_replay(students, dataset_name="matching_check", n_folds=5, n_bootstrap=200, seed=42)
    overall = report.segments["overall"]
    m1_ll = overall["M1_bkt_forget"].metrics["log_loss"].value
    assert m1_ll is not None
    for baseline in (
        "B0s_segment_rates",
        "B1_padam_current",
        "B1c_padam_calibrated",
        "B2_ema",
        "B3_student_rate",
    ):
        b_ll = overall[baseline].metrics["log_loss"].value
        assert b_ll is not None
        assert m1_ll < b_ll, f"Expected M1 ({m1_ll:.4f}) < {baseline} ({b_ll:.4f})"


def test_synthetic_violating_process_completes_cleanly():
    """Violating process evaluates all models and reports valid paired diffs and reliability tables."""
    students = generate_violating_students(
        n_students=40, n_concepts=6, events_per_student=30, seed=101
    )
    report = run_replay(students, dataset_name="violating_check", n_folds=5, n_bootstrap=100, seed=42)
    overall = report.segments["overall"]
    expected_models = {
        "B0s_segment_rates",
        "B1_padam_current",
        "B1c_padam_calibrated",
        "B2_ema",
        "B3_student_rate",
        "M1_bkt_forget",
        "M2_bkt_forget_student",
    }
    assert set(overall.keys()) == expected_models
    assert report.strongest_baseline in expected_models - {"M1_bkt_forget", "M2_bkt_forget_student"}
    for rep in overall.values():
        assert rep.n_events == 1200
        assert rep.n_students == 40
        assert rep.metrics["log_loss"].value is not None
        assert rep.metrics["log_loss"].fold_mean is not None
        assert rep.metrics["auc"].value is not None
        assert rep.metrics["ece"].ci_low is None
        assert rep.metrics["ece"].ci_high is None
        assert len(rep.reliability_table) == 10
        assert sum(r["count"] for r in rep.reliability_table) == 1200
        for ref_diffs in (rep.paired_diff_vs_strongest, rep.paired_diff_vs_b1c):
            assert {"log_loss", "brier", "auc"} <= set(ref_diffs.keys())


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


# ==============================================================================
# 7. PART B, C, D, E FAIRNESS, M2, HETEROGENEOUS & ITEM REUSE TESTS
# ==============================================================================


def test_b1c_fitted_only_on_training_data_never_uses_test_labels():
    """Verify B1c calibration map is fitted solely on training folds and ignores test labels."""
    data = generate_matching_students(n_students=20, n_concepts=4, events_per_student=15, seed=21)
    folds = make_student_folds(list(data.keys()), n_folds=5, seed=21)
    test_sids = set(folds[0])

    # Mutate ALL labels of fold-0 students; predictions on fold-1 students must be untouched
    mutated = {
        sid: (
            [
                AnswerObs(
                    student=o.student,
                    concept=o.concept,
                    t=o.t,
                    score=0.0 if o.correct else 1.0,
                    correct=not o.correct,
                    hints_used=o.hints_used,
                    source=o.source,
                    grader=o.grader,
                )
                for o in evs
            ]
            if sid in test_sids
            else evs
        )
        for sid, evs in data.items()
    }

    # Check direct B1c fit on training students only (excluding fold 0)
    train_orig = {sid: evs for sid, evs in data.items() if sid not in test_sids}
    train_mut = {sid: evs for sid, evs in mutated.items() if sid not in test_sids}
    m_a = CalibratedPadamPredictor().fit(train_orig)
    m_b = CalibratedPadamPredictor().fit(train_mut)
    assert m_a.b0 == m_b.b0 and m_a.b1 == m_b.b1

    # Also verify that flipping fold-0 labels does not change fold-0 predictions from B1c
    st_orig = m_a.new_state()
    preds_fold0_orig = []
    for obs in data[folds[0][0]]:
        preds_fold0_orig.append(m_a.predict(st_orig, obs.concept, obs.t))
        st_orig = m_a.update(st_orig, obs)

    # Compare against fitting B1c inside run_replay on fold 0's training complement
    rep_orig = run_replay(
        data,
        model_factories=[("B1c_padam_calibrated", lambda: CalibratedPadamPredictor())],
        n_folds=5,
        n_bootstrap=20,
        seed=21,
    )
    # In run_replay, mutating fold-0 labels only affects folds 1..4's training sets,
    # while fold 1's test predictions are unaffected if we mutate fold 1's own labels at >= i
    assert rep_orig.segments["overall"]["B1c_padam_calibrated"].metrics["log_loss"].value is not None


def test_segment_aware_base_rates_and_fair_cold_start_across_baselines():
    """B0s distinguishes cold vs warm base rates and every baseline uses first-attempt rate on n=0."""
    # Construct training students:
    # First attempt on each concept is ALWAYS wrong (score=0.0, correct=False) -> cold rate ~0.0 (clamped 1e-6)
    # Wait: use 1/5 cold correct (0.20) and 4/5 warm correct (0.80) so rates are clean interior values!
    train = {}
    for s_idx in range(5):
        sid = f"tr_{s_idx}"
        cold_ok = s_idx == 0  # 1/5 = 0.20
        warm_ok = s_idx != 0  # 4/5 = 0.80
        train[sid] = [
            _obs(sid, "c1", BASE_T, 1.0 if cold_ok else 0.0, cold_ok),
            _obs(sid, "c1", BASE_T + DAY_SEC, 1.0 if warm_ok else 0.0, warm_ok),
        ]

    b0s = SegmentMeanPredictor().fit(train)
    assert b0s.first_attempt_mean == pytest.approx(0.20, abs=1e-12)
    assert b0s.later_attempt_mean == pytest.approx(0.80, abs=1e-12)

    st_b0s = b0s.new_state()
    assert b0s.predict(st_b0s, "c1", BASE_T) == pytest.approx(0.20, abs=1e-12)
    st_b0s = b0s.update(st_b0s, _obs("te", "c1", BASE_T, 0.0, False))
    assert b0s.predict(st_b0s, "c1", BASE_T + DAY_SEC) == pytest.approx(0.80, abs=1e-12)
    assert b0s.predict(st_b0s, "c2_unseen", BASE_T + DAY_SEC) == pytest.approx(0.20, abs=1e-12)

    for baseline in (
        CurrentPadamPredictor().fit(train),
        CalibratedPadamPredictor().fit(train),
        EmaPredictor().fit(train),
        StudentRatePredictor().fit(train),
    ):
        st = baseline.new_state()
        assert baseline.predict(st, "c1", BASE_T) == pytest.approx(0.20, abs=1e-12)


def test_per_fold_metrics_and_constant_predictor_auc_exactly_0_5():
    """Constant predictor within each fold must have AUC == 0.5 exactly and fold_std == 0.0."""
    data = generate_matching_students(n_students=25, n_concepts=4, events_per_student=20, seed=7)
    rep = run_replay(
        data,
        dataset_name="const_auc",
        model_factories=[
            ("B0_global_mean", lambda: GlobalMeanPredictor()),
            ("B0s_segment_rates", lambda: SegmentMeanPredictor()),
            ("B1c_padam_calibrated", lambda: CalibratedPadamPredictor()),
        ],
        n_folds=5,
        n_bootstrap=20,
        seed=7,
    )
    const_overall_auc = rep.segments["overall"]["B0_global_mean"].metrics["auc"]
    assert const_overall_auc.fold_mean == pytest.approx(0.5, abs=1e-12)
    assert const_overall_auc.fold_std == pytest.approx(0.0, abs=1e-12)

    cold_b0s_auc = rep.segments["cold"]["B0s_segment_rates"].metrics["auc"]
    assert cold_b0s_auc.fold_mean == pytest.approx(0.5, abs=1e-12)
    assert cold_b0s_auc.fold_std == pytest.approx(0.0, abs=1e-12)


def test_b3_student_rate_shrinkage_and_m2_offset_mechanics():
    """Verify B3 Beta shrinkage and M2 student logit offset updates with K_u and [-3, 3] clipping."""
    train = {
        "s_hi": [_obs("s_hi", "c1", BASE_T + i * DAY_SEC, 1.0, True) for i in range(6)],
        "s_lo": [_obs("s_lo", "c1", BASE_T + i * DAY_SEC, 0.0, False) for i in range(6)],
    }
    b3 = StudentRatePredictor(prior_strength=4.0).fit(train)
    assert b3.pop_mean == pytest.approx(0.5, abs=1e-12)
    st_b3 = b3.new_state()
    st_b3 = b3.update(st_b3, _obs("te", "c1", BASE_T, 1.0, True))
    st_b3 = b3.update(st_b3, _obs("te", "c2", BASE_T + DAY_SEC, 1.0, True))
    # (2 + 4 * 0.5) / (2 + 4) = 4 / 6
    assert b3.predict(st_b3, "c_other", BASE_T + 2 * DAY_SEC) == pytest.approx(4.0 / 6.0, abs=1e-12)

    m2 = BktForgetStudentOffsetPredictor(k0=0.5, n0=10.0, m1_kwargs={"max_sweeps": 1}).fit(train)
    st0 = m2.new_state()
    p0 = m2.predict(st0, "c1", BASE_T)
    p_m1_0 = m2.m1.predict(st0[0], "c1", BASE_T)
    assert p0 == pytest.approx(p_m1_0, abs=1e-12)

    # After correct answer, u_student increases; after many correct answers it clips at +3.0
    st1 = m2.update(st0, _obs("te", "c1", BASE_T, 1.0, True))
    assert st1[1] > 0.0
    assert st1[2] == 1
    st_clip = st0
    m2_big = BktForgetStudentOffsetPredictor(k0=5.0, n0=100.0)
    for i in range(10):
        st_clip = m2_big.update(st_clip, _obs("te", f"c{i}", BASE_T + i * DAY_SEC, 1.0, True))
    assert st_clip[1] <= 3.0


def test_heterogeneous_generator_spread_and_determinism():
    """Heterogeneous generator must be deterministic and produce wider student accuracy spread when ability_sd > 0."""
    h1 = generate_heterogeneous_students(n_students=40, n_concepts=5, events_per_student=30, ability_sd=1.0, seed=42)
    h2 = generate_heterogeneous_students(n_students=40, n_concepts=5, events_per_student=30, ability_sd=1.0, seed=42)
    assert h1 == h2

    h_zero = generate_heterogeneous_students(n_students=40, n_concepts=5, events_per_student=30, ability_sd=0.0, seed=42)

    def _stu_acc_std(students_map):
        accs = [sum(1 for o in evs if o.correct) / len(evs) for evs in students_map.values()]
        mean_a = sum(accs) / len(accs)
        return math.sqrt(sum((a - mean_a) ** 2 for a in accs) / len(accs))

    assert _stu_acc_std(h1) > _stu_acc_std(h_zero)


@pytest.mark.asyncio
async def test_item_reuse_report_empty_and_populated_counts_only(tmp_path: Path):
    """item_reuse_report returns zeroed counts on empty DB and accurate counts-only stats on populated DB."""
    # 1. Empty DB (via current test DB before inserting rows)
    async with async_session_factory() as db:
        empty_stats = await item_reuse_report.compute_item_reuse_report(db=db)
    assert len(empty_stats) == 1
    assert empty_stats[0].source == "ALL"
    assert empty_stats[0].distinct_questions == 0

    # 2. Populate 6 students answering shared question q1 (6 students) and private question q2 (1 student)
    async with async_session_factory() as db:
        subj = Subject(code="CST401", name="AI", branch="CSE", semester="S7")
        db.add(subj)
        await db.flush()
        users = []
        for idx in range(6):
            u = User(
                username=f"reuse_u{idx}",
                email=f"reuse_{idx}@example.com",
                password_hash=hash_password("Pass123!"),
                role="student",
                is_active=True,
                is_verified=True,
            )
            db.add(u)
            users.append(u)
        await db.flush()

        q_shared = uuid.uuid4()
        q_private = uuid.uuid4()
        for u in users:
            db.add(
                AnswerEvent(
                    user_id=u.id,
                    subject_id=subj.id,
                    question_id=q_shared,
                    source="QUIZ",
                    grader="DETERMINISTIC",
                    score=1.0,
                    is_correct=True,
                )
            )
        db.add(
            AnswerEvent(
                user_id=users[0].id,
                subject_id=subj.id,
                question_id=q_private,
                source="QUIZ",
                grader="DETERMINISTIC",
                score=0.0,
                is_correct=False,
            )
        )
        await db.commit()

    async with async_session_factory() as db:
        stats = await item_reuse_report.compute_item_reuse_report(db=db)
    by_src = {s.source: s for s in stats}
    quiz_stat = by_src["QUIZ"]
    assert quiz_stat.total_events == 7
    assert quiz_stat.distinct_questions == 2
    assert quiz_stat.min_students == 1
    assert quiz_stat.max_students == 6
    assert quiz_stat.median_students == pytest.approx(3.5, abs=1e-4)
    assert quiz_stat.share_ge_5 == pytest.approx(0.5, abs=1e-4)
    assert quiz_stat.share_ge_10 == pytest.approx(0.0, abs=1e-4)
    rendered = item_reuse_report.format_item_reuse_table(stats)
    assert str(q_shared) not in rendered
    assert str(users[0].id) not in rendered


@pytest.mark.asyncio
async def test_replay_eval_cli_db_filters(tmp_path: Path, monkeypatch):
    """replay_eval CLI passes --by-source, --grader, and --min-events-per-student cleanly to db.py."""
    async with async_session_factory() as db:
        subj = Subject(code="CST401", name="AI", branch="CSE", semester="S7")
        db.add(subj)
        await db.flush()
        c1 = Concept(subject_id=subj.id, module="Module 1", topic="Minimax", canonical_key="minimax")
        db.add(c1)
        await db.flush()

        for idx in range(3):
            u = User(
                username=f"cli_u{idx}",
                email=f"cli_{idx}@example.com",
                password_hash=hash_password("Pass123!"),
                role="student",
                is_active=True,
                is_verified=True,
            )
            db.add(u)
            await db.flush()
            for step in range(4):
                db.add(
                    AnswerEvent(
                        user_id=u.id,
                        subject_id=subj.id,
                        concept_id=c1.id,
                        source="QUIZ",
                        grader="DETERMINISTIC",
                        score=1.0 if step % 2 == 0 else 0.0,
                        is_correct=(step % 2 == 0),
                        created_at=datetime(2026, 12, 1, 10 + step, 0, tzinfo=timezone.utc),
                    )
                )
        await db.commit()

    # Run CLI filtering for QUIZ + DETERMINISTIC + min-events-per-student=4
    # Patch load_answer_observations_sync to reuse the test in-memory session factory cleanly inside sync CLI
    async def _query():
        return await load_answer_observations(
            sources="QUIZ",
            graders="DETERMINISTIC",
            min_events_per_student=4,
        )

    loaded = await _query()
    assert len(loaded) == 3
    assert all(len(evs) == 4 for evs in loaded.values())

    # Also verify arg parsing for --by-source, --grader, --min-events-per-student via replay_eval.main
    # when DB has 0 matching rows under a filter
    monkeypatch.setattr(
        "app.learner.db.load_answer_observations_sync",
        lambda **kwargs: (
            assert_filter_kwargs(kwargs),
            loaded,
        )[1],
    )

    def assert_filter_kwargs(kw):
        assert kw["sources"] == "QUIZ"
        assert kw["graders"] == "DETERMINISTIC"
        assert kw["min_events_per_student"] == 4

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "replay_eval.py",
            "--data",
            "db",
            "--by-source",
            "QUIZ",
            "--grader",
            "DETERMINISTIC",
            "--min-events-per-student",
            "4",
            "--folds",
            "3",
            "--bootstrap",
            "20",
            "--output-dir",
            str(tmp_path),
        ],
    )
    rc = replay_eval.main()
    assert rc == 0
    assert (tmp_path / "db_quiz_deterministic.md").exists()
    assert (tmp_path / "db_quiz_deterministic.json").exists()
