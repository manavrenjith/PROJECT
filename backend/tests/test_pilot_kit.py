"""Tests for the adaptive pilot kit: de-identified export, pure statistics, ITT/attrition, and simulation."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import uuid

import pytest

from app.core.config import Settings
from app.core.security import hash_password
from app.db.models.answer_event import AnswerEvent
from app.db.models.concept import Concept
from app.db.models.experiment_assignment import ExperimentAssignment
from app.db.models.recommendation_log import RecommendationLog
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.learner.pilot import (
    DelayedTestRow,
    PilotAnswerRow,
    PilotAssignmentRow,
    PilotRecItem,
    PilotRecommendationRow,
    ancova_adjusted_effect,
    analyze_primary_outcome,
    bootstrap_diff_ci,
    bootstrap_mean_ci,
    compute_engagement_by_arm,
    compute_follow_through,
    compute_mde,
    mde_table,
    permutation_test_diff,
    run_null_fpr_benchmark,
    simulate_pilot,
)
from scripts.pilot_analyze import format_analysis_report, load_pilot_csv_dir
from scripts.pilot_export import export_pilot_csvs


@pytest.mark.asyncio
async def test_pilot_export_excludes_demo_staff_and_contains_no_pii(tmp_path: Path):
    async with async_session_factory() as session:
        subj = Subject(code="CST401", name="AI", branch="CSE", semester="S7", description="AI")
        session.add(subj)
        await session.flush()

        concept = Concept(subject_id=subj.id, module="Module 1", topic="A Star", canonical_key="a_star")
        session.add(concept)
        await session.flush()

        real_u = User(
            username="alice_real_student",
            email="alice.real@ktu.edu.in",
            password_hash=hash_password("Pass12345!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        demo_u = User(
            username="demo_student_1",
            email="demo_student_1@demo.padam.invalid",
            password_hash=hash_password("Pass12345!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        admin_u = User(
            username="admin_staff",
            email="staff.admin@ktu.edu.in",
            password_hash=hash_password("Pass12345!"),
            role="admin",
            is_active=True,
            is_verified=True,
        )
        session.add_all([real_u, demo_u, admin_u])
        await session.flush()
        session.add_all([
            StudentProfile(user_id=real_u.id, branch="CSE", active_semester="S7"),
            StudentProfile(user_id=demo_u.id, branch="CSE", active_semester="S7"),
            StudentProfile(user_id=admin_u.id, branch="CSE", active_semester="S7"),
        ])

        now = datetime.now(timezone.utc)
        for u in (real_u, demo_u, admin_u):
            session.add(
                ExperimentAssignment(
                    user_id=u.id,
                    experiment="adaptive_study_plan_v1",
                    arm="treatment",
                    assigned_at=now,
                )
            )
            session.add(
                AnswerEvent(
                    user_id=u.id,
                    subject_id=subj.id,
                    concept_id=concept.id,
                    source="QUIZ",
                    score=1.0,
                    is_correct=True,
                    hints_used=0,
                    confidence=4,
                    grader="DETERMINISTIC",
                    created_at=now + timedelta(minutes=10),
                )
            )
            session.add(
                RecommendationLog(
                    user_id=u.id,
                    subject_id=subj.id,
                    generated_at=now,
                    arm="treatment",
                    policy_name="scheduler",
                    reliability="ok",
                    weights_confidence="high",
                    assumed_exam_date=True,
                    parameters_version="v1",
                    plan_json={"items": [{"concept_id": str(concept.id), "concept_key": f"{subj.id}:a_star"}]},
                )
            )
        await session.commit()

        out_dir = tmp_path / "pilot_out"
        summary = await export_pilot_csvs(
            session,
            output_dir=out_dir,
            settings=Settings(LEARNER_HASH_SALT="unit-test-salt-123"),
        )
        assert summary["answer_events_count"] == 1
        assert summary["recommendation_log_count"] == 1
        assert summary["arm_assignments_count"] == 1

        all_csv_text = ""
        for fname in ("answer_events.csv", "recommendation_log.csv", "arm_assignments.csv"):
            all_csv_text += (out_dir / fname).read_text(encoding="utf-8")

        for forbidden in (
            "alice.real@ktu.edu.in",
            "alice_real_student",
            str(real_u.id),
            "demo_student_1@demo.padam.invalid",
            "staff.admin@ktu.edu.in",
        ):
            assert forbidden not in all_csv_text


def test_follow_through_window_and_engagement_by_arm():
    t0 = 1700000000.0
    assns = [
        PilotAssignmentRow("s1", "exp", "treatment", t0 - 100),
        PilotAssignmentRow("s2", "exp", "treatment", t0 - 100),  # enrolled dropout with 0 answers
        PilotAssignmentRow("s3", "exp", "control", t0 - 100),
    ]
    recs = [
        PilotRecommendationRow(
            rec_id="r1",
            student_id="s1",
            subject_id="sub1",
            generated_at=t0,
            arm="treatment",
            policy_name="scheduler",
            items=(PilotRecItem("c1", "k1"), PilotRecItem("c2", "k2")),
        ),
        PilotRecommendationRow(
            rec_id="r2",
            student_id="s3",
            subject_id="sub1",
            generated_at=t0,
            arm="control",
            policy_name="fallback",
            items=(PilotRecItem("c1", "k1"),),
        ),
    ]
    evs = [
        # Within 48h window -> matches c1
        PilotAnswerRow("s1", "sub1", "c1", "k1", t0 + 3600.0, "2026-12-01", 1.0, True, hints_used=1, confidence=4),
        # Outside 48h window -> does NOT count as follow-through for c2
        PilotAnswerRow("s1", "sub1", "c2", "k2", t0 + 49 * 3600.0, "2026-12-03", 0.0, False, hints_used=0, confidence=None),
        # Before recommendation -> does NOT count
        PilotAnswerRow("s3", "sub1", "c1", "k1", t0 - 60.0, "2026-11-30", 1.0, True, hints_used=0, confidence=5),
    ]

    ft = compute_follow_through(recs, evs, window_hours=48.0, n_boot=200)
    assert ft["treatment"].n_concepts_practised == 1
    assert ft["treatment"].n_concepts_recommended == 2
    assert ft["treatment"].mean_rate == pytest.approx(0.5)
    assert ft["control"].n_concepts_practised == 0
    assert ft["control"].mean_rate == pytest.approx(0.0)

    eng = compute_engagement_by_arm(assns, evs)
    assert eng["treatment"].enrolled_students == 2
    assert eng["treatment"].active_students == 1
    assert eng["treatment"].mean_active_days == pytest.approx(1.0)
    assert eng["treatment"].mean_answers_per_student == pytest.approx(1.0)
    assert eng["treatment"].hint_usage_rate == pytest.approx(0.5)
    assert eng["treatment"].confidence_rating_rate == pytest.approx(0.5)
    assert eng["treatment"].mean_confidence == pytest.approx(4.0)


def test_primary_outcome_attrition_itt_empty_arms_and_missing_delayed_file(tmp_path: Path):
    assns = [
        PilotAssignmentRow("t1", "exp", "treatment", 1.0),
        PilotAssignmentRow("t2", "exp", "treatment", 1.0),  # dropout
        PilotAssignmentRow("c1", "exp", "control", 1.0),
        PilotAssignmentRow("c2", "exp", "control", 1.0),
    ]
    evs = [
        PilotAnswerRow("t1", "s", "c", "k", 2.0, "d1", 1.0, True),
        PilotAnswerRow("c1", "s", "c", "k", 2.0, "d1", 1.0, True),
        PilotAnswerRow("c2", "s", "c", "k", 2.0, "d1", 1.0, True),
    ]

    # 1. Missing delayed test (None or nonexistent path) does not crash
    missing_res = analyze_primary_outcome(assns, evs, None)
    assert missing_res.status == "missing_delayed_test"
    assert missing_res.complete_case_diff is None
    assert missing_res.itt_diff is None
    assert missing_res.attrition["treatment"].assigned_n == 2
    assert missing_res.attrition["treatment"].completed_n == 0

    _, _, _, loaded_delayed, missing_msg = load_pilot_csv_dir(
        tmp_path, delayed_test_csv=tmp_path / "does_not_exist.csv"
    )
    assert loaded_delayed is None
    assert missing_msg is not None and "not found" in missing_msg

    # 2. Empty control arm handled cleanly
    only_treat = [a for a in assns if a.arm == "treatment"]
    empty_res = analyze_primary_outcome(only_treat, evs, [DelayedTestRow("t1", "i1", 1.0)])
    assert empty_res.status == "insufficient_arms"
    assert empty_res.itt_diff is None

    # 3. Normal run with dropout in treatment -> attrition & ITT diff differ from complete-case
    delayed = [
        DelayedTestRow("t1", "i1", 1.0),
        DelayedTestRow("c1", "i1", 0.5),
        DelayedTestRow("c2", "i1", 0.5),
    ]
    ok_res = analyze_primary_outcome(assns, evs, delayed, n_perm=500, n_boot=300)
    assert ok_res.status == "ok"
    assert ok_res.attrition["treatment"].attrition_n == 1
    assert ok_res.attrition["treatment"].attrition_rate == pytest.approx(0.5)
    assert ok_res.attrition["control"].attrition_n == 0
    assert ok_res.complete_case_diff == pytest.approx(0.5)  # 1.0 vs 0.5
    assert ok_res.itt_diff == pytest.approx(0.0)  # (1.0+0.0)/2 vs (0.5+0.5)/2


def test_statistical_helpers_and_mde_table():
    mean, lo, hi = bootstrap_mean_ci([0.2, 0.4, 0.6, 0.8], n_boot=300)
    assert mean == pytest.approx(0.5)
    assert lo is not None and hi is not None and lo <= mean <= hi

    diff, p_val = permutation_test_diff([0.8, 0.85, 0.9, 0.82], [0.2, 0.25, 0.3, 0.22], n_perm=500)
    assert diff is not None and diff > 0.5
    assert p_val is not None and p_val < 0.05

    diff2, d_lo, d_hi = bootstrap_diff_ci([0.8, 0.9, 0.85], [0.2, 0.3, 0.25], n_boot=300)
    assert diff2 is not None and d_lo is not None and d_hi is not None and d_lo > 0.0

    # Empty arm handling
    assert permutation_test_diff([], [0.5]) == (None, None)
    assert bootstrap_diff_ci([0.5], []) == (None, None, None)

    adj = ancova_adjusted_effect([0.8, 0.9, 0.4, 0.5], [1, 1, 0, 0], [10.0, 20.0, 10.0, 20.0])
    assert adj == pytest.approx(0.4, abs=1e-6)

    rows = mde_table(n_values=(10, 20, 40), sd_values=(0.20,))
    assert [r.n_per_arm for r in rows] == [10, 20, 40]
    assert rows[0].mde_absolute > rows[1].mde_absolute > rows[2].mde_absolute
    assert compute_mde(10, 0.20).cohens_d > 1.2


def test_simulated_pilot_recovers_effect_and_null_fpr_is_calibrated():
    # Positive effect recovery
    assn, evs, recs, delayed = simulate_pilot(n_per_arm=30, true_arm_effect=0.14, seed=202)
    res = analyze_primary_outcome(assn, evs, delayed, n_perm=800, n_boot=300, seed=202)
    assert res.status == "ok"
    assert res.complete_case_diff is not None and res.complete_case_diff > 0.08
    assert res.complete_case_p_value is not None and res.complete_case_p_value < 0.05

    report_txt = format_analysis_report(
        assignments=assn,
        events=evs,
        recommendations=recs,
        delayed_test_rows=delayed,
        is_simulated=True,
        true_effect_for_label=0.14,
        null_fpr=0.05,
    )
    assert "SIMULATED" in report_txt

    # Empirical null false-positive rate across 120 simulated pilots near 5%
    fpr = run_null_fpr_benchmark(n_trials=120, n_per_arm=25, n_perm=250, base_seed=9100)
    assert 0.0 <= fpr <= 0.11
