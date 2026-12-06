"""Tests for per-concept mastery and forgetting-curve endpoint (Part A2)."""

from datetime import date, datetime, time, timedelta, timezone
import uuid

from httpx import AsyncClient
import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.security import create_access_token, hash_password
from app.db.models.academic_document import AcademicDocument
from app.db.models.answer_event import AnswerEvent
from app.db.models.concept import Concept
from app.db.models.point_transaction import PointTransaction
from app.db.models.pyq_item import PyqItem
from app.db.models.recommendation_log import RecommendationLog
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.learner.events import AnswerObs
from app.learner.models.bkt_forget import (
    DEFAULT_PARAMS,
    DEFAULT_S_MIN,
    SECONDS_PER_DAY,
    m1_predict_entry,
)
from app.learner.scheduler import p_exam
from app.services.adaptive_plan import build_concepts_view, build_concept_states_from_obs


async def _setup_user_subject_concepts() -> tuple[User, str, Subject, list[Concept]]:
    async with async_session_factory() as session:
        user = User(
            username="concepts_stu",
            email="concepts@example.com",
            password_hash=hash_password("SecurePassword123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        session.add(user)
        await session.flush()
        session.add(StudentProfile(user_id=user.id, branch="CSE", active_semester="S7"))

        subj = Subject(
            code="CST401",
            name="Artificial Intelligence",
            branch="CSE",
            semester="S7",
            description="AI syllabus",
        )
        session.add(subj)
        await session.flush()

        doc = AcademicDocument(
            subject_id=subj.id,
            title="CST401 Notes",
            document_type="notes",
            file_name="notes.pdf",
            storage_path="notes.pdf",
            file_url="http://storage/notes.pdf",
        )
        session.add(doc)
        await session.flush()

        concepts = []
        for mod, topic in [
            ("Module 1", "A Star Search"),
            ("Module 2", "Bayesian Networks"),
            ("Module 3", "Alpha Beta Pruning"),
        ]:
            c = Concept(
                subject_id=subj.id,
                module=mod,
                topic=topic,
                canonical_key=topic.lower(),
            )
            session.add(c)
            concepts.append(c)
        await session.flush()

        for year in (2022, 2023, 2024):
            for idx, c in enumerate(concepts):
                session.add(
                    PyqItem(
                        subject_id=subj.id,
                        source_document_id=doc.id,
                        concept_id=c.id,
                        exam_year=year,
                        exam_session="DEC",
                        part="B",
                        module=c.module,
                        question_no=f"Q{idx + 1}",
                        marks=7,
                        question_text=f"Explain {c.topic} ({year}).",
                        review_status="REVIEWED",
                    )
                )

        await session.commit()
        await session.refresh(user)
        await session.refresh(subj)
        for c in concepts:
            await session.refresh(c)
        token = create_access_token(
            {"sub": str(user.id), "username": user.username, "role": user.role}
        )
        return user, token, subj, concepts


@pytest.mark.asyncio
async def test_adaptive_concepts_404_when_flag_off(async_client: AsyncClient):
    _, token, subj, _ = await _setup_user_subject_concepts()
    resp = await async_client.get(
        f"/api/v1/adaptive/concepts?subject_id={subj.id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_adaptive_concepts_exact_values_horizon_and_zero_db_writes(
    async_client: AsyncClient, monkeypatch
):
    user, token, subj, concepts = await _setup_user_subject_concepts()
    now_dt = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)

    # Seed history:
    # - concepts[0]: 12 consecutive correct events -> high stability, stays >= 0.8 beyond 21 days (review_due_in_days is None)
    # - concepts[1]: 2 correct events 2 days ago -> recall >= 0.8 now, drops < 0.8 within 21 days
    # - concepts[2]: no history (has_history=False, review_due_in_days == 0.0)
    async with async_session_factory() as session:
        obs_c0 = []
        for i in range(12):
            ts = now_dt - timedelta(days=24 - 2 * i)
            session.add(
                AnswerEvent(
                    user_id=user.id,
                    subject_id=subj.id,
                    concept_id=concepts[0].id,
                    source="QUIZ",
                    score=1.0,
                    is_correct=True,
                    grader="DETERMINISTIC",
                    created_at=ts,
                )
            )
            obs_c0.append(
                AnswerObs(
                    str(user.id),
                    f"{subj.id}:{concepts[0].canonical_key}",
                    float(ts.timestamp()),
                    1.0,
                    True,
                    0,
                    "QUIZ",
                    "DETERMINISTIC",
                )
            )

        obs_c1 = []
        for d in (6, 2):
            ts = now_dt - timedelta(days=d)
            session.add(
                AnswerEvent(
                    user_id=user.id,
                    subject_id=subj.id,
                    concept_id=concepts[1].id,
                    source="QUIZ",
                    score=1.0,
                    is_correct=True,
                    grader="DETERMINISTIC",
                    created_at=ts,
                )
            )
            obs_c1.append(
                AnswerObs(
                    str(user.id),
                    f"{subj.id}:{concepts[1].canonical_key}",
                    float(ts.timestamp()),
                    1.0,
                    True,
                    0,
                    "QUIZ",
                    "DETERMINISTIC",
                )
            )
        await session.commit()

        # Verify pure service output matches M1 & scheduler p_exam identically at now_dt
        exam_d = now_dt.date() + timedelta(days=10)
        view = await build_concepts_view(
            session, user.id, subj.id, exam_date=exam_d, now=now_dt
        )
        assert view.horizon_days == 10
        assert view.assumed_exam_date is False
        assert view.reliability == "insufficient_evidence"  # 14 < 20
        assert view.weights_confidence == "low"  # 9 tagged items < 10

        t_now = float(now_dt.timestamp())
        t_exam = float(datetime.combine(exam_d, time(23, 59, 59, tzinfo=timezone.utc)).timestamp())
        states_c0 = build_concept_states_from_obs(obs_c0)
        states_c1 = build_concept_states_from_obs(obs_c1)
        st0 = states_c0[f"{subj.id}:{concepts[0].canonical_key}"].state_tuple
        st1 = states_c1[f"{subj.id}:{concepts[1].canonical_key}"].state_tuple

        by_key = {c.concept_key: c for c in view.concepts}
        c0_item = by_key[f"{subj.id}:{concepts[0].canonical_key}"]
        c1_item = by_key[f"{subj.id}:{concepts[1].canonical_key}"]
        c2_item = by_key[f"{subj.id}:{concepts[2].canonical_key}"]

        assert c0_item.has_history is True
        assert c0_item.evidence_count == 12
        assert c0_item.last_practiced_at is not None
        assert c0_item.predicted_recall_now == pytest.approx(
            m1_predict_entry(st0, t_now, DEFAULT_PARAMS, DEFAULT_S_MIN), abs=1e-6
        )
        assert c0_item.p_exam == pytest.approx(p_exam(st0, t_now, t_exam), abs=1e-6)
        assert len(c0_item.forgetting_curve) == 11  # day_offset 0..10
        for pt in c0_item.forgetting_curve:
            expected_r = m1_predict_entry(
                st0, t_now + pt.day_offset * SECONDS_PER_DAY, DEFAULT_PARAMS, DEFAULT_S_MIN
            )
            assert pt.recall == pytest.approx(expected_r, abs=1e-6)
        assert c0_item.review_due_in_days is None  # stays above 0.8 for entire 10-day horizon

        assert c1_item.has_history is True
        assert c1_item.evidence_count == 2
        assert c1_item.predicted_recall_now == pytest.approx(
            m1_predict_entry(st1, t_now, DEFAULT_PARAMS, DEFAULT_S_MIN), abs=1e-6
        )
        assert c1_item.p_exam == pytest.approx(p_exam(st1, t_now, t_exam), abs=1e-6)

        assert c2_item.has_history is False
        assert c2_item.evidence_count == 0
        assert c2_item.last_practiced_at is None
        assert c2_item.predicted_recall_now == pytest.approx(
            m1_predict_entry(None, t_now, DEFAULT_PARAMS, DEFAULT_S_MIN), abs=1e-6
        )
        assert c2_item.p_exam == pytest.approx(p_exam(None, t_now, t_exam), abs=1e-6)
        assert c2_item.review_due_in_days == 0.0

    # HTTP endpoint check + assert zero DB writes across tables
    monkeypatch.setenv("ENABLE_ADAPTIVE_PLAN", "true")
    get_settings.cache_clear()
    try:
        async with async_session_factory() as session:
            before_rec = (await session.execute(select(func.count(RecommendationLog.id)))).scalar_one()
            before_ae = (await session.execute(select(func.count(AnswerEvent.id)))).scalar_one()
            before_pt = (await session.execute(select(func.count(PointTransaction.id)))).scalar_one()

        resp = await async_client.get(
            f"/api/v1/adaptive/concepts?subject_id={subj.id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        payload = resp.json()
        assert payload["assumed_exam_date"] is True
        assert payload["horizon_days"] == 21
        assert len(payload["concepts"]) == 3
        assert len(payload["concepts"][0]["forgetting_curve"]) == 22

        async with async_session_factory() as session:
            assert (await session.execute(select(func.count(RecommendationLog.id)))).scalar_one() == before_rec
            assert (await session.execute(select(func.count(AnswerEvent.id)))).scalar_one() == before_ae
            assert (await session.execute(select(func.count(PointTransaction.id)))).scalar_one() == before_pt
    finally:
        monkeypatch.delenv("ENABLE_ADAPTIVE_PLAN", raising=False)
        get_settings.cache_clear()
