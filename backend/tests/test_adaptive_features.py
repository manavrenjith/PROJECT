"""Tests for GET /api/v1/adaptive/features (Part B1)."""

from httpx import AsyncClient
import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.security import create_access_token, hash_password
from app.db.models.answer_event import AnswerEvent
from app.db.models.experiment_assignment import ExperimentAssignment
from app.db.models.point_transaction import PointTransaction
from app.db.models.recommendation_log import RecommendationLog
from app.db.models.student_profile import StudentProfile
from app.db.models.user import User
from app.db.session import async_session_factory


async def _create_auth_user() -> str:
    async with async_session_factory() as session:
        user = User(
            username="features_stu",
            email="features@example.com",
            password_hash=hash_password("SecurePassword123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        session.add(user)
        await session.flush()
        session.add(StudentProfile(user_id=user.id, branch="CSE", active_semester="S7"))
        await session.commit()
        return create_access_token({"sub": str(user.id), "email": user.email, "role": user.role})


@pytest.mark.asyncio
async def test_features_endpoint_requires_auth_and_defaults_false(async_client: AsyncClient):
    res_anon = await async_client.get("/api/v1/adaptive/features")
    assert res_anon.status_code == 401

    token = await _create_auth_user()
    res = await async_client.get(
        "/api/v1/adaptive/features",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    assert res.json() == {
        "adaptive_plan": False,
        "mastery_gamification": False,
        "hint_tutor": False,
        "concept_targeted_practice": False,
    }


@pytest.mark.asyncio
async def test_features_endpoint_reflects_flags_and_writes_no_rows(
    async_client: AsyncClient, monkeypatch
):
    token = await _create_auth_user()
    monkeypatch.setenv("ENABLE_ADAPTIVE_PLAN", "true")
    monkeypatch.setenv("ENABLE_MASTERY_GAMIFICATION", "true")
    monkeypatch.setenv("ENABLE_HINT_TUTOR", "true")
    monkeypatch.setenv("ENABLE_CONCEPT_TARGETED_PRACTICE", "true")
    get_settings.cache_clear()

    try:
        res = await async_client.get(
            "/api/v1/adaptive/features",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 200
        assert res.json() == {
            "adaptive_plan": True,
            "mastery_gamification": True,
            "hint_tutor": True,
            "concept_targeted_practice": True,
        }

        async with async_session_factory() as session:
            for model in (RecommendationLog, ExperimentAssignment, AnswerEvent, PointTransaction):
                cnt = (await session.execute(select(func.count()).select_from(model))).scalar_one()
                assert cnt == 0
    finally:
        for key in (
            "ENABLE_ADAPTIVE_PLAN",
            "ENABLE_MASTERY_GAMIFICATION",
            "ENABLE_HINT_TUTOR",
            "ENABLE_CONCEPT_TARGETED_PRACTICE",
        ):
            monkeypatch.delenv(key, raising=False)
        get_settings.cache_clear()
