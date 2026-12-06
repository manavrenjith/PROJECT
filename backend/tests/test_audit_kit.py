"""Tests for the human audit export & analysis kit (Part D)."""

import csv
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.core.security import hash_password
from app.db.models.answer_event import AnswerEvent
from app.db.models.concept import Concept
from app.db.models.quiz import Quiz, QuizAnswer, QuizAttempt, QuizQuestion
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.learner.audit import (
    AuditInputError,
    AuditRow,
    analyze_concept_mapping,
    analyze_grading,
    analyze_inter_rater,
    bootstrap_kappa_ci,
    cohens_kappa,
    parse_audit_dicts,
)
from scripts.audit_analyze import load_audit_csv, main as audit_analyze_main
from scripts.audit_export import AUDIT_EXPORT_COLUMNS, export_audit_sample


def test_known_cohens_kappa_and_bootstrap_ci():
    # Classic 2x2 confusion matrix:
    # A=yes,B=yes: 20; A=yes,B=no: 5; A=no,B=yes: 10; A=no,B=no: 15 (N=50)
    # p_o = 35/50 = 0.70
    # p_A(yes)=25/50=0.5, p_B(yes)=30/50=0.6 -> 0.30
    # p_A(no)=25/50=0.5, p_B(no)=20/50=0.4 -> 0.20 => p_e = 0.50
    # kappa = (0.70 - 0.50) / (1.0 - 0.50) = 0.40
    a = ["yes"] * 25 + ["no"] * 25
    b = ["yes"] * 20 + ["no"] * 5 + ["yes"] * 10 + ["no"] * 15
    kappa, raw = cohens_kappa(a, b)
    assert raw == pytest.approx(0.70, abs=1e-9)
    assert kappa == pytest.approx(0.40, abs=1e-9)

    ci = bootstrap_kappa_ci(a, b, n_boot=500, seed=42)
    assert ci.kappa == pytest.approx(0.40, abs=1e-9)
    assert ci.ci_low < ci.kappa < ci.ci_high
    assert -1.0 <= ci.ci_low and ci.ci_high <= 1.0


def test_concept_mapping_grading_false_rates_and_inter_rater():
    rows_a = [
        AuditRow("e1", "MCQ", "Alpha-Beta", True, None, "yes", True, 1.0, "L1"),
        AuditRow("e2", "MCQ", "Alpha-Beta", True, None, "no", True, 1.0, "L1"),  # false accept
        AuditRow("e3", "SHORT_ANSWER", "A* Search", False, "Heuristic Admissibility", "partially", True, 0.7, "L1"),
        AuditRow("e4", "SHORT_ANSWER", "A* Search", False, "Heuristic Admissibility", "yes", False, 0.0, "L1"),  # false reject
        AuditRow("e5", "SHORT_ANSWER", "CSP", True, None, "no", False, 0.0, "L1"),
    ]
    rows_b = [
        AuditRow("e1", "MCQ", "Alpha-Beta", True, None, "yes", True, 1.0, "L2"),
        AuditRow("e2", "MCQ", "Alpha-Beta", True, None, "no", True, 1.0, "L2"),
        AuditRow("e3", "SHORT_ANSWER", "A* Search", True, None, "yes", True, 0.7, "L2"),  # disagrees on e3
        AuditRow("e4", "SHORT_ANSWER", "A* Search", False, "Heuristic Admissibility", "yes", False, 0.0, "L2"),
        AuditRow("e5", "SHORT_ANSWER", "CSP", True, None, "no", False, 0.0, "L2"),
    ]

    c_sum = analyze_concept_mapping(rows_a)
    assert c_sum.n == 5
    assert c_sum.correct == 3
    assert c_sum.accuracy == pytest.approx(0.6)
    assert 0.0 < c_sum.ci_low < c_sum.accuracy < c_sum.ci_high < 1.0
    assert c_sum.confusion_pairs == (("A* Search", "Heuristic Admissibility", 2),)

    g_sum = analyze_grading(rows_a, n_boot=200, seed=42)
    assert g_sum.false_accept_count == 1
    assert g_sum.human_no_count == 2
    assert g_sum.false_accept_rate == pytest.approx(0.5)
    assert g_sum.false_reject_count == 1
    assert g_sum.human_yes_count == 2
    assert g_sum.false_reject_rate == pytest.approx(0.5)
    assert g_sum.partially_count == 1
    assert "MCQ" in g_sum.by_question_type and "SHORT_ANSWER" in g_sum.by_question_type

    ir = analyze_inter_rater(rows_a, rows_b, n_boot=200, seed=42)
    assert ir.n_matched == 5
    assert ir.disagreed_event_ids == ("e3",)
    assert ir.concept_kappa.kappa > 0.4


def test_missing_columns_and_empty_input_raise_clean_errors(tmp_path: Path):
    empty_csv = tmp_path / "empty.csv"
    empty_csv.write_text(
        "event_id,assigned_concept,concept_correct,answer_correct_human,system_is_correct\n",
        encoding="utf-8",
    )
    with pytest.raises(AuditInputError, match="0 rows"):
        load_audit_csv(empty_csv)
    assert audit_analyze_main(["--csv", str(empty_csv)]) == 2

    missing_col_csv = tmp_path / "missing_col.csv"
    missing_col_csv.write_text(
        "event_id,assigned_concept,concept_correct\n"
        "e1,A* Search,yes\n",
        encoding="utf-8",
    )
    with pytest.raises(AuditInputError, match="Missing required column"):
        load_audit_csv(missing_col_csv)
    assert audit_analyze_main(["--csv", str(missing_col_csv)]) == 2

    with pytest.raises(AuditInputError, match="blank"):
        parse_audit_dicts(
            [
                {
                    "event_id": "e1",
                    "assigned_concept": "A*",
                    "concept_correct": "",
                    "answer_correct_human": "",
                    "system_is_correct": "yes",
                }
            ],
            fieldnames=["event_id", "assigned_concept", "concept_correct", "answer_correct_human", "system_is_correct"],
        )


def test_dry_run_outputs_simulated_label_banner(capsys):
    rc = audit_analyze_main(["--dry-run", "--n", "40", "--seed", "7", "--boot", "100"])
    assert rc == 0
    captured = capsys.readouterr().out
    assert "[SIMULATED]" in captured
    assert "Concept mapping" in captured
    assert "Cohen's kappa (3-class" in captured
    assert "Inter-rater reliability" in captured


@pytest.mark.asyncio
async def test_audit_export_excludes_demo_and_pii_and_populates_candidates(tmp_path: Path):
    async with async_session_factory() as session:
        real_id = uuid.uuid4()
        demo_id = uuid.uuid4()
        secret_email = f"alice_audit_{real_id.hex[:8]}@example.com"
        real_user = User(
            id=real_id,
            username=f"alice_secret_{real_id.hex[:8]}",
            email=secret_email,
            password_hash=hash_password("Pass123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        demo_user = User(
            id=demo_id,
            username=f"demo_aud_{demo_id.hex[:8]}",
            email=f"demo_{demo_id.hex[:8]}@demo.padam.invalid",
            password_hash=hash_password("Pass123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        subj_code = f"AUD{real_id.hex[:4].upper()}"
        subject = Subject(
            id=uuid.uuid4(),
            code=subj_code,
            name="Audit Subject",
            branch="CSE",
            semester="S7",
            description="Test",
        )
        session.add_all([real_user, demo_user, subject])
        await session.flush()

        c1 = Concept(
            id=uuid.uuid4(),
            subject_id=subject.id,
            module="Module 1",
            topic="Heuristic Search",
            canonical_key="heuristic_search",
        )
        c2 = Concept(
            id=uuid.uuid4(),
            subject_id=subject.id,
            module="Module 2",
            topic="Alpha-Beta Pruning",
            canonical_key="alpha_beta_pruning",
        )
        session.add_all([c1, c2])
        await session.flush()

        quiz = Quiz(
            id=uuid.uuid4(),
            user_id=real_user.id,
            subject_id=subject.id,
            title="Audit Quiz",
            description="Desc",
            quiz_type="EXAM_PRACTICE",
            status="COMPLETED",
            question_count=1,
            estimated_minutes=5,
        )
        session.add(quiz)
        await session.flush()

        qq = QuizQuestion(
            id=uuid.uuid4(),
            quiz_id=quiz.id,
            question_order=1,
            question_type="SHORT_ANSWER",
            question_text="Define an admissible heuristic.",
            correct_answer="Never overestimates the true minimum cost to goal.",
            module="Module 1",
            topic="Heuristic Search",
        )
        att = QuizAttempt(
            id=uuid.uuid4(),
            quiz_id=quiz.id,
            user_id=real_user.id,
            score=1.0,
            total_questions=1,
            correct_answers=1,
            percentage=100.0,
        )
        session.add_all([qq, att])
        await session.flush()

        qa = QuizAnswer(
            id=uuid.uuid4(),
            attempt_id=att.id,
            question_id=qq.id,
            answer_text="h(n) <= h*(n), never overestimates actual remaining cost",
            is_correct=True,
            score=1.0,
            evaluated_by="DETERMINISTIC",
        )
        real_evt = AnswerEvent(
            id=uuid.uuid4(),
            user_id=real_user.id,
            subject_id=subject.id,
            concept_id=c1.id,
            question_id=qq.id,
            quiz_attempt_id=att.id,
            source="EXAM_PRACTICE",
            score=1.0,
            is_correct=True,
            grader="DETERMINISTIC",
            created_at=datetime.now(timezone.utc),
        )
        demo_evt = AnswerEvent(
            id=uuid.uuid4(),
            user_id=demo_user.id,
            subject_id=subject.id,
            concept_id=c2.id,
            source="EXAM_PRACTICE",
            score=0.0,
            is_correct=False,
            grader="DETERMINISTIC",
            created_at=datetime.now(timezone.utc),
        )
        session.add_all([qa, real_evt, demo_evt])
        await session.commit()

        out_csv = tmp_path / "audit_out.csv"
        res = await export_audit_sample(
            session,
            output_path=out_csv,
            n=100,
            seed=42,
            subject_code=subj_code,
            salt="audit-test-salt",
        )
        assert res["sampled_count"] == 1
        raw_text = out_csv.read_text(encoding="utf-8")
        assert secret_email not in raw_text
        assert real_user.username not in raw_text
        assert str(real_user.id) not in raw_text
        assert str(demo_user.id) not in raw_text

        with out_csv.open("r", newline="", encoding="utf-8") as fh:
            reader = list(csv.DictReader(fh))
        assert len(reader) == 1
        row = reader[0]
        assert list(row.keys()) == AUDIT_EXPORT_COLUMNS
        assert row["event_id"] == str(real_evt.id)
        assert row["student_answer"] == "h(n) <= h*(n), never overestimates actual remaining cost"
        assert "Heuristic Search (heuristic_search)" in row["candidate_concepts"]
        assert "Alpha-Beta Pruning (alpha_beta_pruning)" in row["candidate_concepts"]
        assert row["concept_correct"] == ""
        assert row["answer_correct_human"] == ""
