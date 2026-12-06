"""Tests for demo student seeding safety checks, exclusion rules, and migration smoke helper."""

from datetime import datetime, timezone
import subprocess
import sys
import uuid

import pytest
from sqlalchemy import select

from app.core.security import hash_password
from app.db.models.answer_event import AnswerEvent
from app.db.models.concept import Concept
from app.db.models.question_bank_item import QuestionBankItem
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.learner.db import DEMO_EMAIL_SUFFIX, hash_student_id, load_answer_observations
from scripts.bank_item_stats import load_and_compute_item_stats
from scripts.item_reuse_report import compute_item_reuse_report
from scripts.seed_demo_student import assert_dev_database, seed_demo_students


def test_assert_dev_database_safety_checks():
    # Missing flag -> refuse
    with pytest.raises(RuntimeError, match="--i-know-this-is-dev"):
        assert_dev_database("sqlite+aiosqlite:///./ktu_dev.db", i_know_this_is_dev=False)

    # Production APP_ENV -> refuse
    with pytest.raises(RuntimeError, match="APP_ENV"):
        assert_dev_database(
            "sqlite+aiosqlite:///./ktu_dev.db",
            i_know_this_is_dev=True,
            app_env="production",
        )

    # Cloud / production-looking URLs -> refuse
    for bad_url in (
        "postgresql+asyncpg://u:p@db.abcdef.supabase.co:5432/postgres",
        "postgresql+asyncpg://u:p@mydb.cluster-xyz.us-east-1.rds.amazonaws.com:5432/app",
        "postgresql+asyncpg://u:p@ep-cool-123.us-east-2.aws.neon.tech/neondb",
        "postgresql+asyncpg://u:p@remote-db.example.com:5432/padam",
        "postgresql+asyncpg://u:p@localhost:5432/padam_prod",
    ):
        with pytest.raises(RuntimeError):
            assert_dev_database(bad_url, i_know_this_is_dev=True, app_env="development")

    # Local dev SQLite and localhost Postgres -> allowed
    assert_dev_database("sqlite+aiosqlite:///./ktu_dev.db", i_know_this_is_dev=True, app_env="development")
    assert_dev_database(
        "postgresql+asyncpg://padam:padam@127.0.0.1:5432/padam_dev",
        i_know_this_is_dev=True,
        app_env="development",
    )


def test_seed_demo_cli_refuses_without_dev_flag():
    proc = subprocess.run(
        [sys.executable, "-m", "scripts.seed_demo_student"],
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    assert "--i-know-this-is-dev" in (proc.stderr + proc.stdout)


@pytest.mark.asyncio
async def test_seed_demo_students_and_research_exclusion():
    async with async_session_factory() as session:
        summary = await seed_demo_students(session, count=1, subject_code="CST401", seed=42)
        await session.commit()

        assert summary["events_inserted"] >= 20
        demo_email = summary["demo_users"][0]
        assert demo_email.endswith(DEMO_EMAIL_SUFFIX)

        demo_user = (
            await session.execute(select(User).where(User.email == demo_email))
        ).scalar_one()
        demo_events = (
            await session.execute(
                select(AnswerEvent)
                .where(AnswerEvent.user_id == demo_user.id)
                .order_by(AnswerEvent.created_at.asc())
            )
        ).scalars().all()

        # Spans multiple weeks, has both strong & weak outcomes, hints, and confidence ratings
        span_days = (demo_events[-1].created_at - demo_events[0].created_at).total_seconds() / 86400.0
        assert span_days >= 14.0
        assert any(e.is_correct for e in demo_events)
        assert any(not e.is_correct for e in demo_events)
        assert any(e.hints_used > 0 for e in demo_events)
        assert any(e.confidence is not None for e in demo_events)

        # Idempotent re-run does not duplicate events
        summary_again = await seed_demo_students(session, count=1, subject_code="CST401", seed=42)
        assert summary_again["events_inserted"] == 0

        # Add one real student + bank item event so we test real vs demo isolation
        real_user = User(
            username="real_student",
            email="real_student@ktu.edu.example",
            password_hash=hash_password("Pass123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        session.add(real_user)
        await session.flush()

        subj = (
            await session.execute(select(Subject).where(Subject.code == "CST401"))
        ).scalar_one()
        concept = (
            await session.execute(select(Concept).where(Concept.subject_id == subj.id))
        ).scalars().first()
        qbi = QuestionBankItem(
            subject_id=subj.id,
            concept_id=concept.id,
            module=concept.module,
            source="MANUAL",
            question_type="SHORT",
            stem="Define heuristic admissibility.",
            content_hash="a" * 64,
            status="REVIEWED",
        )
        session.add(qbi)
        await session.flush()

        q_id = uuid.uuid4()
        session.add(
            AnswerEvent(
                user_id=real_user.id,
                subject_id=subj.id,
                concept_id=concept.id,
                question_id=q_id,
                bank_item_id=qbi.id,
                source="QUIZ",
                score=1.0,
                is_correct=True,
                grader="DETERMINISTIC",
                created_at=datetime.now(timezone.utc),
            )
        )
        # Also link one demo event to the bank item & question_id
        demo_events[0].bank_item_id = qbi.id
        demo_events[0].question_id = q_id
        await session.commit()

        # 1. load_answer_observations excludes demo by default
        real_hash = hash_student_id(real_user.id, "padam-offline-learner-salt-change-in-prod")
        demo_hash = hash_student_id(demo_user.id, "padam-offline-learner-salt-change-in-prod")

        obs_default = await load_answer_observations(db=session)
        assert real_hash in obs_default
        assert demo_hash not in obs_default

        obs_with_demo = await load_answer_observations(db=session, include_demo=True)
        assert real_hash in obs_with_demo
        assert demo_hash in obs_with_demo

        # 2. bank_item_stats excludes demo by default
        stats_default = await load_and_compute_item_stats(db=session, min_attempts=1)
        stats_with_demo = await load_and_compute_item_stats(
            db=session, min_attempts=1, include_demo=True
        )
        assert stats_default[0].attempts == 1
        assert stats_with_demo[0].attempts == 2

        # 3. item_reuse_report excludes demo by default
        reuse_default = await compute_item_reuse_report(db=session)
        reuse_with_demo = await compute_item_reuse_report(db=session, include_demo=True)
        all_default = next(r for r in reuse_default if r.source == "ALL")
        all_with_demo = next(r for r in reuse_with_demo if r.source == "ALL")
        assert all_default.total_events == 1
        assert all_with_demo.total_events > 1


@pytest.mark.asyncio
async def test_postgres_smoke_script_logic_on_sqlite(tmp_path):
    from sqlalchemy.ext.asyncio import create_async_engine
    from app.db.base import Base
    from scripts.verify_migrations_postgres_smoke import run_smoke

    db_url = f"sqlite+aiosqlite:///{tmp_path}/smoke_check.db"
    eng = create_async_engine(db_url)
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await eng.dispose()

    await run_smoke(db_url)
