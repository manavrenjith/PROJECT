"""Postgres smoke test for all tables & check constraints added on feat/adaptive-foundations."""

import asyncio
from datetime import datetime, timezone
import os
from pathlib import Path
import sys
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.security import hash_password  # noqa: E402
from app.db.models.answer_event import AnswerEvent  # noqa: E402
from app.db.models.concept import Concept  # noqa: E402
from app.db.models.experiment_assignment import ExperimentAssignment  # noqa: E402
from app.db.models.pyq_item import PyqItem  # noqa: E402
from app.db.models.question_bank_item import QuestionBankItem  # noqa: E402
from app.db.models.recommendation_log import RecommendationLog  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.db.models.user import User  # noqa: E402


async def _expect_check_rejection(session: AsyncSession, label: str, bad_row: object) -> None:
    """Assert that inserting ``bad_row`` raises IntegrityError inside a savepoint."""
    try:
        async with session.begin_nested():
            session.add(bad_row)
            await session.flush()
    except IntegrityError:
        return
    raise AssertionError(f"Expected CHECK constraint rejection for {label}, but insert succeeded")


async def run_smoke(database_url: str) -> None:
    if database_url.startswith("postgresql://"):
        database_url = database_url.replace("postgresql://", "postgresql+asyncpg://", 1)

    engine = create_async_engine(database_url)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with factory() as session:
            # Parent fixtures: user + subject
            user = User(
                id=uuid.uuid4(),
                username=f"pg_smoke_{uuid.uuid4().hex[:8]}",
                email=f"pg_smoke_{uuid.uuid4().hex[:8]}@example.com",
                password_hash=hash_password("SmokeTestPass123!"),
                role="student",
                is_active=True,
                is_verified=True,
            )
            subject = Subject(
                id=uuid.uuid4(),
                code=f"PG{uuid.uuid4().hex[:4].upper()}",
                name="Postgres Smoke Subject",
                branch="CSE",
                semester="S7",
                description="Smoke test subject",
            )
            session.add_all([user, subject])
            await session.flush()

            # 1. concepts
            concept = Concept(
                id=uuid.uuid4(),
                subject_id=subject.id,
                module="Module 1",
                topic="A Star Search",
                canonical_key="a star search",
            )
            session.add(concept)
            await session.flush()
            got_concept = (
                await session.execute(select(Concept).where(Concept.id == concept.id))
            ).scalar_one()
            assert got_concept.canonical_key == "a star search"

            # 2. experiment_assignments
            exp = ExperimentAssignment(
                id=uuid.uuid4(),
                user_id=user.id,
                experiment="adaptive_study_plan_v1",
                arm="treatment",
            )
            session.add(exp)
            await session.flush()
            got_exp = (
                await session.execute(
                    select(ExperimentAssignment).where(ExperimentAssignment.id == exp.id)
                )
            ).scalar_one()
            assert got_exp.arm == "treatment"

            # 3. pyq_items
            pyq = PyqItem(
                id=uuid.uuid4(),
                subject_id=subject.id,
                concept_id=concept.id,
                exam_year=2024,
                exam_session="DEC",
                part="B",
                module="Module 1",
                question_no="Q1",
                marks=7,
                question_text="Explain A* admissibility.",
                review_status="REVIEWED",
            )
            session.add(pyq)
            await session.flush()
            got_pyq = (
                await session.execute(select(PyqItem).where(PyqItem.id == pyq.id))
            ).scalar_one()
            assert got_pyq.marks == 7

            # 4. question_bank_items
            qbi = QuestionBankItem(
                id=uuid.uuid4(),
                subject_id=subject.id,
                concept_id=concept.id,
                module="Module 1",
                source="PYQ",
                pyq_item_id=pyq.id,
                question_type="SHORT",
                stem="State the admissibility condition for A* search.",
                content_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                status="REVIEWED",
            )
            session.add(qbi)
            await session.flush()
            got_qbi = (
                await session.execute(
                    select(QuestionBankItem).where(QuestionBankItem.id == qbi.id)
                )
            ).scalar_one()
            assert got_qbi.status == "REVIEWED"

            # 5. answer_events
            ae = AnswerEvent(
                id=uuid.uuid4(),
                user_id=user.id,
                subject_id=subject.id,
                concept_id=concept.id,
                bank_item_id=qbi.id,
                source="QUIZ",
                score=1.0,
                is_correct=True,
                hints_used=0,
                confidence=5,
                grader="DETERMINISTIC",
                created_at=datetime.now(timezone.utc),
            )
            session.add(ae)
            await session.flush()
            got_ae = (
                await session.execute(select(AnswerEvent).where(AnswerEvent.id == ae.id))
            ).scalar_one()
            assert got_ae.confidence == 5

            # 6. recommendation_log
            rec = RecommendationLog(
                id=uuid.uuid4(),
                user_id=user.id,
                subject_id=subject.id,
                generated_at=datetime.now(timezone.utc),
                arm="treatment",
                policy_name="scheduler",
                reliability="ok",
                weights_confidence="high",
                assumed_exam_date=True,
                parameters_version="m1_default_v1+p5e_eb_v1",
                plan_json={"items": []},
            )
            session.add(rec)
            await session.flush()
            got_rec = (
                await session.execute(
                    select(RecommendationLog).where(RecommendationLog.id == rec.id)
                )
            ).scalar_one()
            assert got_rec.policy_name == "scheduler"

            # Verify CHECK constraints reject bad rows
            await _expect_check_rejection(
                session,
                "answer_events.score > 1.0",
                AnswerEvent(
                    user_id=user.id,
                    subject_id=subject.id,
                    source="QUIZ",
                    score=1.5,
                    is_correct=True,
                    grader="DETERMINISTIC",
                ),
            )
            await _expect_check_rejection(
                session,
                "answer_events.confidence = 9",
                AnswerEvent(
                    user_id=user.id,
                    subject_id=subject.id,
                    source="QUIZ",
                    score=1.0,
                    is_correct=True,
                    confidence=9,
                    grader="DETERMINISTIC",
                ),
            )
            await _expect_check_rejection(
                session,
                "answer_events.source = INVALID",
                AnswerEvent(
                    user_id=user.id,
                    subject_id=subject.id,
                    source="INVALID",
                    score=1.0,
                    is_correct=True,
                    grader="DETERMINISTIC",
                ),
            )
            await _expect_check_rejection(
                session,
                "pyq_items.part = Z",
                PyqItem(
                    subject_id=subject.id,
                    exam_year=2024,
                    part="Z",
                    question_no="Q99",
                    marks=5,
                    question_text="Bad part",
                    review_status="DRAFT",
                ),
            )
            await _expect_check_rejection(
                session,
                "pyq_items.marks <= 0",
                PyqItem(
                    subject_id=subject.id,
                    exam_year=2024,
                    part="A",
                    question_no="Q98",
                    marks=0,
                    question_text="Zero marks",
                    review_status="DRAFT",
                ),
            )
            await _expect_check_rejection(
                session,
                "question_bank_items.status = BAD",
                QuestionBankItem(
                    subject_id=subject.id,
                    source="MANUAL",
                    question_type="SHORT",
                    stem="Valid stem",
                    content_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    status="BAD",
                ),
            )
            await _expect_check_rejection(
                session,
                "question_bank_items.stem empty",
                QuestionBankItem(
                    subject_id=subject.id,
                    source="MANUAL",
                    question_type="SHORT",
                    stem="   ",
                    content_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    status="DRAFT",
                ),
            )
            await _expect_check_rejection(
                session,
                "recommendation_log.policy_name = invalid",
                RecommendationLog(
                    user_id=user.id,
                    subject_id=subject.id,
                    arm="treatment",
                    policy_name="invalid",
                    reliability="ok",
                    weights_confidence="high",
                    assumed_exam_date=True,
                    parameters_version="v1",
                    plan_json={},
                ),
            )

            await session.commit()
    finally:
        await engine.dispose()


def main() -> int:
    db_url = os.environ.get("DATABASE_URL", "").strip()
    if not db_url:
        print("FAIL [smoke_test]: DATABASE_URL is not set", file=sys.stderr)
        return 1
    asyncio.run(run_smoke(db_url))
    print("Postgres smoke test passed for all 6 branch tables and check constraints.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
