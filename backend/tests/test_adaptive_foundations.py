import asyncio
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from alembic import command
from alembic.config import Config
from httpx import AsyncClient
from sqlalchemy import create_engine, inspect, select, text

from app.core.config import Settings, get_settings
from app.core.security import create_access_token, hash_password
from app.db.models.academic_document import AcademicDocument
from app.db.models.answer_event import AnswerEvent
from app.db.models.concept import Concept
from app.db.models.daily_task import DailyTask
from app.db.models.document_chunk import DocumentChunk
from app.db.models.experiment_assignment import ExperimentAssignment
from app.db.models.quiz import Quiz, QuizAnswer, QuizAttempt, QuizQuestion
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.services import answer_events
from app.services.answer_events import record_answer_event
from app.services.concepts import normalize_canonical_key, resolve_concept
from app.services.experiments import choose_arm, get_arm, get_effective_arm
from scripts.backfill_answer_events import backfill_answer_events
from scripts.seed_concepts import seed_concepts


async def _create_student(
    username: str,
    email: str,
    branch: str = "CSE",
    semester: str = "S7",
) -> tuple[User, str]:
    async with async_session_factory() as session:
        user = User(
            username=username,
            email=email,
            password_hash=hash_password("SecurePassword123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        session.add(user)
        await session.flush()

        profile = StudentProfile(
            user_id=user.id,
            branch=branch,
            active_semester=semester,
        )
        session.add(profile)
        await session.commit()
        await session.refresh(user)

        token = create_access_token(
            {"sub": str(user.id), "username": user.username, "role": user.role}
        )
        return user, token


async def _create_subject(code: str = "CST401", name: str = "Artificial Intelligence") -> Subject:
    async with async_session_factory() as session:
        subj = Subject(
            code=code,
            name=name,
            branch="CSE",
            semester="S7",
            description=f"Syllabus for {name}",
        )
        session.add(subj)
        await session.commit()
        await session.refresh(subj)
        return subj


# ==============================================================================
# 1. MIGRATION UPGRADE / DOWNGRADE TESTS
# ==============================================================================


def test_alembic_upgrade_downgrade_and_existing_notifications_safe(tmp_path: Path):
    """Verify reversible migrations, including safe upgrade when notifications table already exists."""
    db_file = tmp_path / "alembic_test.db"
    sync_url = f"sqlite:///{db_file.as_posix()}"
    async_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"

    backend_dir = Path(__file__).resolve().parent.parent
    alembic_ini = backend_dir / "alembic.ini"

    prev_db_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = async_url
    get_settings.cache_clear()

    try:
        cfg = Config(str(alembic_ini))
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))

        # 1. Upgrade to pre-notification head a1e5c2b9f301
        command.upgrade(cfg, "a1e5c2b9f301")

        sync_engine = create_engine(sync_url)
        try:
            # Simulate an environment where notifications was already created by Base.metadata.create_all
            with sync_engine.begin() as conn:
                conn.execute(
                    text(
                        """
                        CREATE TABLE notifications (
                            id CHAR(32) NOT NULL PRIMARY KEY,
                            user_id CHAR(32) NOT NULL,
                            type VARCHAR(50) NOT NULL,
                            title VARCHAR(200) NOT NULL,
                            message TEXT NOT NULL,
                            link VARCHAR(255),
                            reference_id VARCHAR(100),
                            is_read BOOLEAN NOT NULL DEFAULT 0,
                            created_at DATETIME NOT NULL
                        )
                        """
                    )
                )

            # 2. Upgrade to head: must succeed without failing on existing notifications table
            command.upgrade(cfg, "head")

            insp = inspect(sync_engine)
            tables = set(insp.get_table_names())
            assert {"notifications", "concepts", "answer_events", "experiment_assignments"} <= tables

            ae_indexes = {idx["name"] for idx in insp.get_indexes("answer_events")}
            assert "ix_answer_events_user_created" in ae_indexes
            assert "ix_answer_events_concept_id" in ae_indexes
            assert "ix_answer_events_user_concept_created" in ae_indexes
            assert "uq_answer_events_user_attempt_question" in ae_indexes

            # 3. Downgrade both new revisions cleanly; notifications downgrade is a deliberate no-op
            command.downgrade(cfg, "a1e5c2b9f301")
            insp_after_down = inspect(sync_engine)
            tables_after_down = set(insp_after_down.get_table_names())
            assert "concepts" not in tables_after_down
            assert "answer_events" not in tables_after_down
            assert "experiment_assignments" not in tables_after_down
            assert "notifications" in tables_after_down

            # 4. Re-upgrade from a1e5c2b9f301 -> head safely with notifications still present
            command.upgrade(cfg, "head")
            insp_reup = inspect(sync_engine)
            assert {
                "notifications",
                "concepts",
                "answer_events",
                "experiment_assignments",
            } <= set(insp_reup.get_table_names())
        finally:
            sync_engine.dispose()

        # 5. Also verify fresh empty DB upgrade (notifications did not pre-exist)
        fresh_db = tmp_path / "alembic_fresh.db"
        os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{fresh_db.as_posix()}"
        get_settings.cache_clear()
        command.upgrade(cfg, "head")
        fresh_engine = create_engine(f"sqlite:///{fresh_db.as_posix()}")
        try:
            fresh_tables = set(inspect(fresh_engine).get_table_names())
            assert {
                "notifications",
                "concepts",
                "answer_events",
                "experiment_assignments",
            } <= fresh_tables
        finally:
            fresh_engine.dispose()
    finally:
        if prev_db_url is not None:
            os.environ["DATABASE_URL"] = prev_db_url
        else:
            os.environ.pop("DATABASE_URL", None)
        get_settings.cache_clear()


# ==============================================================================
# 2. CONCEPT RESOLUTION & SEEDING TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_concept_resolution_normalization_and_concurrency():
    """Verify key normalization, uniqueness, and race-safe concurrent resolve_concept calls."""
    subj = await _create_subject("CST401", "Artificial Intelligence")
    other_subj = await _create_subject("CST402", "Machine Learning")

    assert normalize_canonical_key("  A*   Search \n Algorithm ") == "a* search algorithm"
    assert normalize_canonical_key("   ") is None

    async with async_session_factory() as db:
        c1 = await resolve_concept(subj.id, "Module 2", "  A*   Search ", db=db)
        c2 = await resolve_concept(subj.id, "2", "a* search", db=db)
        c_other = await resolve_concept(other_subj.id, "Module 2", "A* Search", db=db)
        c_none = await resolve_concept(subj.id, "Module 1", "   ", db=db)
        await db.commit()

        assert c1 is not None and c2 is not None
        assert c1.id == c2.id
        assert c1.canonical_key == "a* search"
        assert c1.module == "Module 2"
        assert c_other is not None and c_other.id != c1.id
        assert c_none is None

    # Concurrent resolve_concept across separate sessions
    results = await asyncio.gather(
        *[
            resolve_concept(subj.id, "Module 3", "Heuristic   Admissibility")
            for _ in range(10)
        ]
    )
    ids = {c.id for c in results if c is not None}
    assert len(ids) == 1

    async with async_session_factory() as db:
        rows = (
            await db.execute(
                select(Concept).where(
                    Concept.subject_id == subj.id,
                    Concept.canonical_key == "heuristic admissibility",
                )
            )
        ).scalars().all()
        assert len(rows) == 1


@pytest.mark.asyncio
async def test_seed_concepts_idempotency_and_question_report():
    """Verify scripts/seed_concepts.py creates concepts from chunks idempotently and summarizes coverage."""
    subj = await _create_subject("MCN401", "Industrial Safety")

    async with async_session_factory() as db:
        doc = AcademicDocument(
            subject_id=subj.id,
            title="MCN401 Module 1 Notes",
            document_type="notes",
            file_name="m1.pdf",
            storage_path="notes/m1.pdf",
            file_url="http://storage/m1.pdf",
        )
        db.add(doc)
        await db.flush()

        db.add_all(
            [
                DocumentChunk(
                    document_id=doc.id,
                    chunk_index=0,
                    content="Hazard identification and risk assessment...",
                    metadata_json={"module": "Module 1", "topic": "Hazard Identification"},
                ),
                DocumentChunk(
                    document_id=doc.id,
                    chunk_index=1,
                    content="Duplicate topic chunk...",
                    metadata_json={"module": 1, "topic": "  hazard   identification "},
                ),
                DocumentChunk(
                    document_id=doc.id,
                    chunk_index=2,
                    content="Unusable topic chunk...",
                    metadata_json={"module": "Module 1", "topic": ""},
                ),
            ]
        )
        await db.commit()

    first = await seed_concepts()
    assert first.total_chunks == 3
    assert first.chunks_usable == 2
    assert first.chunks_no_usable_topic == 1
    assert first.concepts_created == 1
    assert first.concepts_per_subject_module == {"MCN401": {"Module 1": 1}}

    second = await seed_concepts()
    assert second.concepts_created == 0
    assert second.concepts_existing == 1


# ==============================================================================
# 3. ANSWER EVENT IDEMPOTENCY & FAILURE ISOLATION TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_answer_event_idempotency_and_nullable_keys():
    """Verify duplicate (user_id, quiz_attempt_id, question_id) is idempotent while NULL keys allow multiple rows."""
    user, _ = await _create_student("evt_user", "evt@example.com")
    subj = await _create_subject("CST403", "Distributed Systems")
    attempt_id = uuid.uuid4()
    question_id = uuid.uuid4()

    async with async_session_factory() as db:
        e1 = await record_answer_event(
            user_id=user.id,
            subject_id=subj.id,
            question_id=question_id,
            quiz_attempt_id=attempt_id,
            source="QUIZ",
            score=1.0,
            is_correct=True,
            grader="RULE",
            module="Module 1",
            topic="Lamport Clocks",
            db=db,
        )
        e2 = await record_answer_event(
            user_id=user.id,
            subject_id=subj.id,
            question_id=question_id,
            quiz_attempt_id=attempt_id,
            source="QUIZ",
            score=0.5,
            is_correct=False,
            grader="RULE",
            module="Module 1",
            topic="Lamport Clocks",
            db=db,
        )
        # Tutor events without quiz_attempt_id should not collide
        t1 = await record_answer_event(
            user_id=user.id,
            subject_id=subj.id,
            question_id=None,
            quiz_attempt_id=None,
            source="TUTOR",
            score=0.8,
            is_correct=True,
            grader="LLM",
            grader_model="gemini-3.1-flash-lite",
            db=db,
        )
        t2 = await record_answer_event(
            user_id=user.id,
            subject_id=subj.id,
            question_id=None,
            quiz_attempt_id=None,
            source="TUTOR",
            score=1.0,
            is_correct=True,
            grader="LLM",
            grader_model="gemini-3.1-flash-lite",
            db=db,
        )
        await db.commit()

        assert e1 is not None and e2 is not None
        assert e1.id == e2.id
        assert e1.concept_id is not None
        assert t1 is not None and t2 is not None and t1.id != t2.id

        all_events = (
            await db.execute(select(AnswerEvent).where(AnswerEvent.user_id == user.id))
        ).scalars().all()
        assert len(all_events) == 3


@pytest.mark.asyncio
async def test_event_logging_failure_does_not_break_submission(async_client: AsyncClient):
    """Verify both runtime exceptions and DB savepoint failures in event logging do not break submissions."""
    user, token = await _create_student("safe_submit", "safe_submit@example.com")
    subj = await _create_subject("CST405", "Compiler Design")

    async with async_session_factory() as db:
        quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            title="Compiler Quiz",
            description="Quiz on Lexical Analysis",
            module="Module 1",
            topic="Lexical Analysis",
            quiz_type="KNOWLEDGE_CHECK",
            status="PENDING",
            question_count=1,
            estimated_minutes=10,
        )
        db.add(quiz)
        await db.flush()

        q1 = QuizQuestion(
            quiz_id=quiz.id,
            question_order=1,
            question_type="MCQ",
            question_text="Which phase converts characters into tokens?",
            options_json=["Lexical Analyzer", "Parser", "Code Generator", "Optimizer"],
            correct_answer="Lexical Analyzer",
            module="Module 1",
            topic="Lexical Analysis",
        )
        db.add(q1)
        await db.commit()

    async def _failing_db_op(*args, **kwargs):
        db = kwargs["db"]
        await db.execute(text("INSERT INTO definitely_nonexistent_table VALUES (1)"))

    with patch.object(answer_events, "record_answer_event", side_effect=_failing_db_op):
        resp = await async_client.post(
            f"/api/v1/quizzes/{quiz.id}/submit",
            json={"answers": [{"question_id": str(q1.id), "answer": "Lexical Analyzer"}]},
            headers={"Authorization": f"Bearer {token}"},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["correct_answers"] == 1
    assert body["score"] == 1.0

    async with async_session_factory() as db:
        attempt_row = (
            await db.execute(select(QuizAttempt).where(QuizAttempt.quiz_id == quiz.id))
        ).scalar_one_or_none()
        assert attempt_row is not None
        events = (
            await db.execute(select(AnswerEvent).where(AnswerEvent.user_id == user.id))
        ).scalars().all()
        assert len(events) == 0

    # Also verify event-logging failure does not break daily task verification submit
    async with async_session_factory() as db:
        vq = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            title="Daily Verif Fail Safe",
            description="Verification",
            module="Module 1",
            topic="Lexical Analysis",
            quiz_type="DAILY_TASK_VERIFICATION",
            status="PENDING",
            question_count=1,
            estimated_minutes=10,
        )
        db.add(vq)
        await db.flush()
        vq_q = QuizQuestion(
            quiz_id=vq.id,
            question_order=1,
            question_type="TRUE_FALSE",
            question_text="Tokens are produced by lexical analysis.",
            options_json=["True", "False"],
            correct_answer="True",
            module="Module 1",
            topic="Lexical Analysis",
        )
        task = DailyTask(
            user_id=user.id,
            subject_id=subj.id,
            title="Review Lexical Analysis",
            description="Review",
            task_type="REVIEW",
            module="Module 1",
            topic="Lexical Analysis",
            status="PENDING",
            metadata_json={"verification_quiz_id": str(vq.id), "passing_threshold": 70.0},
        )
        db.add_all([vq_q, task])
        await db.commit()

    with patch.object(
        answer_events,
        "record_answer_event",
        side_effect=RuntimeError("simulated daily task event failure"),
    ):
        resp_dt = await async_client.post(
            f"/api/v1/daily-tasks/{task.id}/verification/submit",
            json={"answers": [{"question_id": str(vq_q.id), "answer": "True"}]},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert resp_dt.status_code == 200
    assert resp_dt.json()["passed"] is True


# ==============================================================================
# 4. SUBMIT PATH WIRING TESTS (QUIZ, EXAM_PRACTICE, DAILY_TASK)
# ==============================================================================


@pytest.mark.asyncio
async def test_submit_paths_wire_answer_events(async_client: AsyncClient):
    """Verify QUIZ, EXAM_PRACTICE, PYQ_PRACTICE, and DAILY_TASK submits record AnswerEvents with expected sources/graders."""
    user, token = await _create_student("wired_user", "wired@example.com")
    subj = await _create_subject("CST463", "Web Programming")
    headers = {"Authorization": f"Bearer {token}"}

    async with async_session_factory() as db:
        # 1. Knowledge Check Quiz (includes SHORT_ANSWER to check DETERMINISTIC grader)
        quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            title="HTML Quiz",
            description="HTML Basics",
            module="Module 1",
            topic="HTML5 Semantics",
            quiz_type="KNOWLEDGE_CHECK",
            status="PENDING",
            question_count=1,
            estimated_minutes=10,
        )
        # 2. Exam Practice
        exam = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            title="Exam Practice: PHP",
            description="PHP Superglobals",
            module="Module 3",
            topic="PHP Forms",
            quiz_type="EXAM_PRACTICE",
            status="PENDING",
            question_count=1,
            estimated_minutes=10,
        )
        # 3. PYQ Practice
        pyq = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            title="PYQ Practice: 2024",
            description="KTU PYQ",
            module="Module 4",
            topic="REST APIs",
            quiz_type="PYQ_PRACTICE",
            status="PENDING",
            question_count=1,
            estimated_minutes=10,
        )
        # 4. Daily Task + Verification Quiz
        verif_quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            title="Verification Test: CSS Grid",
            description="Verification",
            module="Module 2",
            topic="CSS Grid",
            quiz_type="DAILY_TASK_VERIFICATION",
            status="PENDING",
            question_count=1,
            estimated_minutes=10,
        )
        db.add_all([quiz, exam, pyq, verif_quiz])
        await db.flush()

        q_quiz = QuizQuestion(
            quiz_id=quiz.id,
            question_order=1,
            question_type="SHORT_ANSWER",
            question_text="Explain the purpose of semantic HTML tags.",
            options_json=None,
            correct_answer="Semantic tags describe element meaning and document structure clearly.",
            explanation="Semantic elements improve accessibility and SEO.",
            module="Module 1",
            topic="HTML5 Semantics",
        )
        q_exam = QuizQuestion(
            quiz_id=exam.id,
            question_order=1,
            question_type="MCQ",
            question_text="Which PHP superglobal collects POST form data?",
            options_json=["$_POST", "$_GET", "$_COOKIE", "$_ENV"],
            correct_answer="$_POST",
            module="Module 3",
            topic="PHP Superglobals",
        )
        q_pyq = QuizQuestion(
            quiz_id=pyq.id,
            question_order=1,
            question_type="MCQ",
            question_text="Which HTTP method is idempotent and retrieves resources?",
            options_json=["GET", "POST", "PATCH", "CONNECT"],
            correct_answer="GET",
            module="Module 4",
            topic="REST Principles",
        )
        q_verif = QuizQuestion(
            quiz_id=verif_quiz.id,
            question_order=1,
            question_type="TRUE_FALSE",
            question_text="CSS Grid supports two-dimensional layouts.",
            options_json=["True", "False"],
            correct_answer="True",
            module="Module 2",
            topic="CSS Grid",
        )
        task = DailyTask(
            user_id=user.id,
            subject_id=subj.id,
            title="Study CSS Grid",
            description="Review CSS Grid layouts",
            task_type="REVIEW",
            module="Module 2",
            topic="CSS Grid",
            status="PENDING",
            metadata_json={"verification_quiz_id": str(verif_quiz.id), "passing_threshold": 70.0},
        )
        db.add_all([q_quiz, q_exam, q_pyq, q_verif, task])
        await db.commit()

    r_quiz = await async_client.post(
        f"/api/v1/quizzes/{quiz.id}/submit",
        json={
            "answers": [
                {
                    "question_id": str(q_quiz.id),
                    "answer": "Semantic tags describe element meaning and document structure.",
                }
            ]
        },
        headers=headers,
    )
    assert r_quiz.status_code == 200

    r_exam = await async_client.post(
        f"/api/v1/exam-practice/{exam.id}/submit",
        json={"answers": [{"question_id": str(q_exam.id), "answer": "$_GET"}]},
        headers=headers,
    )
    assert r_exam.status_code == 200

    r_pyq = await async_client.post(
        f"/api/v1/exam-practice/{pyq.id}/submit",
        json={"answers": [{"question_id": str(q_pyq.id), "answer": "GET"}]},
        headers=headers,
    )
    assert r_pyq.status_code == 200

    r_daily = await async_client.post(
        f"/api/v1/daily-tasks/{task.id}/verification/submit",
        json={"answers": [{"question_id": str(q_verif.id), "answer": "True"}]},
        headers=headers,
    )
    assert r_daily.status_code == 200

    async with async_session_factory() as db:
        events = (
            await db.execute(select(AnswerEvent).where(AnswerEvent.user_id == user.id))
        ).scalars().all()
        by_source = {e.source: e for e in events}
        assert set(by_source.keys()) == {"QUIZ", "EXAM_PRACTICE", "PYQ_PRACTICE", "DAILY_TASK"}

        assert by_source["QUIZ"].is_correct is True
        assert by_source["QUIZ"].score >= 0.7
        assert by_source["QUIZ"].grader == "DETERMINISTIC"
        assert by_source["QUIZ"].concept_id is not None

        assert by_source["EXAM_PRACTICE"].is_correct is False
        assert by_source["EXAM_PRACTICE"].score == 0.0
        assert by_source["EXAM_PRACTICE"].grader == "DETERMINISTIC"
        assert by_source["EXAM_PRACTICE"].concept_id is not None

        assert by_source["PYQ_PRACTICE"].is_correct is True
        assert by_source["PYQ_PRACTICE"].score == 1.0
        assert by_source["PYQ_PRACTICE"].grader == "DETERMINISTIC"
        assert by_source["PYQ_PRACTICE"].concept_id is not None

        assert by_source["DAILY_TASK"].is_correct is True
        assert by_source["DAILY_TASK"].score == 1.0
        assert by_source["DAILY_TASK"].grader == "DETERMINISTIC"
        assert by_source["DAILY_TASK"].concept_id is not None


# ==============================================================================
# 5. LEGACY BACKFILL IDEMPOTENCY TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_backfill_answer_events_dry_run_and_idempotency():
    """Verify dry-run makes no writes and live backfill is idempotent with LEGACY source/grader."""
    user, _ = await _create_student("legacy_user", "legacy@example.com")
    subj = await _create_subject("CST415", "Data Mining")

    async with async_session_factory() as db:
        quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            title="Legacy Quiz",
            description="Old quiz",
            module="Module 1",
            topic="Association Rules",
            status="COMPLETED",
            question_count=2,
            estimated_minutes=10,
        )
        db.add(quiz)
        await db.flush()

        q1 = QuizQuestion(
            quiz_id=quiz.id,
            question_order=1,
            question_type="MCQ",
            question_text="Q1",
            options_json=["A", "B"],
            correct_answer="A",
            module="Module 1",
            topic="Apriori Algorithm",
        )
        q2 = QuizQuestion(
            quiz_id=quiz.id,
            question_order=2,
            question_type="MCQ",
            question_text="Q2",
            options_json=["A", "B"],
            correct_answer="B",
            module="Module 1",
            topic=None,
        )
        db.add_all([q1, q2])
        await db.flush()

        attempt = QuizAttempt(
            quiz_id=quiz.id,
            user_id=user.id,
            score=1.0,
            total_questions=2,
            correct_answers=1,
            percentage=50.0,
            completed_at=datetime.now(timezone.utc),
        )
        db.add(attempt)
        await db.flush()

        db.add_all(
            [
                QuizAnswer(
                    attempt_id=attempt.id,
                    question_id=q1.id,
                    answer_text="A",
                    is_correct=True,
                    score=1.0,
                    evaluated_by="DETERMINISTIC",
                ),
                QuizAnswer(
                    attempt_id=attempt.id,
                    question_id=q2.id,
                    answer_text="A",
                    is_correct=False,
                    score=0.0,
                    evaluated_by="DETERMINISTIC",
                ),
            ]
        )
        await db.commit()

    dry = await backfill_answer_events(dry_run=True)
    assert dry.total_quiz_answers == 2
    assert dry.would_insert == 2
    assert dry.inserted == 0
    assert dry.mapped_to_concept == 2  # q2 inherits quiz.topic = 'Association Rules'

    async with async_session_factory() as db:
        count_after_dry = len((await db.execute(select(AnswerEvent))).scalars().all())
        assert count_after_dry == 0

    run1 = await backfill_answer_events(dry_run=False)
    assert run1.inserted == 2
    assert run1.already_present == 0

    run2 = await backfill_answer_events(dry_run=False)
    assert run2.inserted == 0
    assert run2.already_present == 2

    async with async_session_factory() as db:
        events = (
            await db.execute(select(AnswerEvent).where(AnswerEvent.user_id == user.id))
        ).scalars().all()
        assert len(events) == 2
        assert all(e.source == "LEGACY" and e.grader == "LEGACY" for e in events)


# ==============================================================================
# 6. EXPERIMENT ARM ASSIGNMENT STABILITY TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_experiment_arm_determinism_persistence_and_flag():
    """Verify deterministic hash distribution, DB persistence across weight changes, and default-OFF flag."""
    user, _ = await _create_student("exp_user", "exp@example.com")
    settings = Settings(
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        JWT_SECRET_KEY="test-secret-key-for-unit-testing-32-chars-long",
        EXPERIMENT_ARMS={"adaptive_v1": {"control": 0.7, "treatment": 0.3}},
    )

    arm1 = await get_arm(user.id, "adaptive_v1", settings=settings)
    arm2 = await get_arm(user.id, "adaptive_v1", settings=settings)
    assert arm1 in ("control", "treatment")
    assert arm1 == arm2

    # Changing weights later must NOT change already-persisted assignment
    flipped_settings = Settings(
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        JWT_SECRET_KEY="test-secret-key-for-unit-testing-32-chars-long",
        EXPERIMENT_ARMS={
            "adaptive_v1": {
                "control": 0.0 if arm1 == "control" else 1.0,
                "treatment": 1.0 if arm1 == "control" else 0.0,
            }
        },
    )
    arm3 = await get_arm(user.id, "adaptive_v1", settings=flipped_settings)
    assert arm3 == arm1

    async with async_session_factory() as db:
        rows = (
            await db.execute(
                select(ExperimentAssignment).where(
                    ExperimentAssignment.user_id == user.id,
                    ExperimentAssignment.experiment == "adaptive_v1",
                )
            )
        ).scalars().all()
        assert len(rows) == 1

    # Distribution sanity check across 200 synthetic UUIDs
    counts = {"control": 0, "treatment": 0}
    for i in range(200):
        uid = uuid.uuid5(uuid.NAMESPACE_DNS, f"student-{i}")
        chosen = choose_arm(uid, "adaptive_v1", {"control": 0.7, "treatment": 0.3})
        assert chosen == choose_arm(uid, "adaptive_v1", {"control": 0.7, "treatment": 0.3})
        counts[chosen] += 1
    assert 115 <= counts["control"] <= 165

    # Default-OFF flag check
    assert settings.ENABLE_ADAPTIVE_EXPERIMENTS is False
    eff_off = await get_effective_arm(user.id, "adaptive_v1", settings=settings)
    assert eff_off == "control"
