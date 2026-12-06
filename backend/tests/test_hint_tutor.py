"""Tests for grounded hint-ladder tutor (Part C) using a fake LLM and no network."""

from typing import Any, Dict, List, Optional, Tuple
import uuid

from httpx import AsyncClient
import pytest

from app.core.config import Settings, get_settings
from app.core.security import create_access_token, hash_password
from app.db.models.quiz import Quiz, QuizAnswer, QuizAttempt, QuizQuestion
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.main import app
from app.services.hint_tutor import (
    HintTutorService,
    check_hint_leakage,
    get_hint_tutor_service,
)
from app.services.retrieval_validator import RetrievalValidationService


class FakeRetrievalService:
    """Deterministic in-memory retrieval stub returning scripted chunks."""

    def __init__(self, chunks: List[Dict[str, Any]]) -> None:
        self.chunks = chunks
        self.queries: List[str] = []

    async def search(self, query: str, **kwargs) -> List[Dict[str, Any]]:
        self.queries.append(query)
        return list(self.chunks)


class FakeLLMService:
    """Fake LLM service returning scripted responses and recording prompts (no network)."""

    def __init__(self, responses: List[str]) -> None:
        self._responses = list(responses)
        self.calls: List[Dict[str, Any]] = []

    async def generate(
        self,
        messages: List[Dict[str, str]],
        system_prompt: str,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> Tuple[str, str]:
        self.calls.append(
            {
                "messages": messages,
                "system_prompt": system_prompt,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        )
        if not self._responses:
            return "Default hint.", "fake"
        return self._responses.pop(0), "fake"


def _sample_chunks() -> List[Dict[str, Any]]:
    return [
        {
            "id": "doc-101_3",
            "score": 0.88,
            "content": (
                "Best-first informed search algorithms combine path cost from the start node "
                "with a heuristic estimate of remaining distance to the goal. "
                "When the heuristic is admissible, the search remains optimal."
            ),
            "metadata": {
                "document_id": "doc-101",
                "title": "CST401 AI Lecture Notes",
                "subject_code": "CST401",
                "subject": "Artificial Intelligence",
                "module": "Module 1",
                "page_number": 14,
                "chunk_index": 3,
                "semester": "S7",
            },
        }
    ]


async def _create_student_and_subject(username: str, email: str) -> tuple[User, str, Subject]:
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

        session.add(
            StudentProfile(
                user_id=user.id,
                branch="CSE",
                active_semester="S7",
            )
        )
        subj = Subject(
            code="CST401",
            name="Artificial Intelligence",
            branch="CSE",
            semester="S7",
            description="AI syllabus",
        )
        session.add(subj)
        await session.commit()
        await session.refresh(user)
        await session.refresh(subj)
        token = create_access_token(
            {"sub": str(user.id), "username": user.username, "role": user.role}
        )
        return user, token, subj


def test_check_hint_leakage_patterns():
    opts = [
        "A) g(n) only",
        "B) f(n) = g(n) + h(n)",
        "C) h(n) only",
        "D) g(n) - h(n)",
    ]
    ans = "B) f(n) = g(n) + h(n)"

    assert check_hint_leakage("The answer is (b) for this search.", ans, opts)[0] is True
    assert check_hint_leakage("Choose option B here.", ans, opts)[0] is True
    assert check_hint_leakage("Use f(n) = g(n) + h(n) as the formula.", ans, opts)[0] is True
    assert check_hint_leakage(
        "Think about combining the path cost so far with an estimate to the goal.", ans, opts
    )[0] is False


@pytest.mark.asyncio
async def test_hint_tutor_flag_off_returns_404(async_client: AsyncClient):
    _, token, subj = await _create_student_and_subject("ht_off", "ht_off@example.com")
    resp = await async_client.post(
        "/api/v1/tutor/hint",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "subject_id": str(subj.id),
            "question_stem": "What evaluation function does A* search use?",
            "level": 1,
        },
    )
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_hint_tutor_level_validation(async_client: AsyncClient, monkeypatch):
    _, token, subj = await _create_student_and_subject("ht_val", "ht_val@example.com")
    monkeypatch.setenv("ENABLE_HINT_TUTOR", "true")
    get_settings.cache_clear()
    try:
        for bad_level in (0, 5):
            resp = await async_client.post(
                "/api/v1/tutor/hint",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "subject_id": str(subj.id),
                    "question_stem": "What evaluation function does A* search use?",
                    "level": bad_level,
                },
            )
            assert resp.status_code == 422
    finally:
        monkeypatch.delenv("ENABLE_HINT_TUTOR", raising=False)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_hint_tutor_grounded_path_with_citations_and_max_level(
    async_client: AsyncClient, monkeypatch
):
    _, token, subj = await _create_student_and_subject("ht_ok", "ht_ok@example.com")
    fake_llm = FakeLLMService(
        [
            "This question is testing informed heuristic search evaluation functions.",
            "Informed search combines start-to-node path cost with a heuristic goal estimate (Module 1, p. 14).",
        ]
    )
    fake_ret = FakeRetrievalService(_sample_chunks())
    cfg = Settings(ENABLE_HINT_TUTOR=True, HINT_TUTOR_MAX_REQUESTS_PER_QUESTION=8)
    tutor = HintTutorService(
        retrieval_service=fake_ret,
        validator_service=RetrievalValidationService(settings=cfg),
        llm_service=fake_llm,
        settings=cfg,
    )

    monkeypatch.setenv("ENABLE_HINT_TUTOR", "true")
    get_settings.cache_clear()
    app.dependency_overrides[get_hint_tutor_service] = lambda: tutor
    try:
        q_id = str(uuid.uuid4())
        payload = {
            "subject_id": str(subj.id),
            "concept": "A Star Search",
            "question_id": q_id,
            "question_stem": "Which evaluation function does A* search minimize?",
            "options": [
                "A) g(n) only",
                "B) f(n) = g(n) + h(n)",
                "C) h(n) only",
                "D) g(n) - h(n)",
            ],
            "correct_answer": "B) f(n) = g(n) + h(n)",
            "level": 1,
        }
        r1 = await async_client.post(
            "/api/v1/tutor/hint",
            headers={"Authorization": f"Bearer {token}"},
            json=payload,
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["grounded"] is True
        assert d1["level"] == 1
        assert d1["max_level_reached"] == 1
        assert d1["fallback_used"] is False
        assert len(d1["citations"]) == 1
        assert d1["citations"][0]["document_id"] == "doc-101"
        assert d1["citations"][0]["page"] == 14
        assert d1["citations"][0]["chunk_id"] == "doc-101_3"

        # Correct answer must NEVER be sent into the LLM prompt
        assert "f(n) = g(n) + h(n)" in fake_llm.calls[0]["messages"][0]["content"]  # from options
        assert "correct_answer" not in fake_llm.calls[0]["messages"][0]["content"].lower()

        # Level 2 bumps max_level_reached to 2
        payload["level"] = 2
        r2 = await async_client.post(
            "/api/v1/tutor/hint",
            headers={"Authorization": f"Bearer {token}"},
            json=payload,
        )
        assert r2.status_code == 200
        assert r2.json()["max_level_reached"] == 2
    finally:
        app.dependency_overrides.clear()
        monkeypatch.delenv("ENABLE_HINT_TUTOR", raising=False)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_hint_tutor_abstention_when_validator_rejects(
    async_client: AsyncClient, monkeypatch
):
    _, token, subj = await _create_student_and_subject("ht_abs", "ht_abs@example.com")
    fake_llm = FakeLLMService(["Should never be called"])
    # Empty or off-topic low-score chunks trigger validator abstention
    fake_ret = FakeRetrievalService(
        [
            {
                "id": "unrelated_1",
                "score": 0.12,
                "content": "Unrelated industrial safety notes.",
                "metadata": {"subject_code": "MCN401", "module": "Module 1", "page_number": 1},
            }
        ]
    )
    cfg = Settings(ENABLE_HINT_TUTOR=True)
    tutor = HintTutorService(
        retrieval_service=fake_ret,
        validator_service=RetrievalValidationService(settings=cfg),
        llm_service=fake_llm,
        settings=cfg,
    )

    monkeypatch.setenv("ENABLE_HINT_TUTOR", "true")
    get_settings.cache_clear()
    app.dependency_overrides[get_hint_tutor_service] = lambda: tutor
    try:
        resp = await async_client.post(
            "/api/v1/tutor/hint",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "subject_id": str(subj.id),
                "question_stem": "Which evaluation function does A* search minimize?",
                "level": 2,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["grounded"] is False
        assert data["citations"] == []
        assert data["reason"] is not None
        assert "could not find sufficient" in data["hint"].lower()
        assert len(fake_llm.calls) == 0
    finally:
        app.dependency_overrides.clear()
        monkeypatch.delenv("ENABLE_HINT_TUTOR", raising=False)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_hint_tutor_leakage_regeneration_and_fallback(
    async_client: AsyncClient, monkeypatch
):
    _, token, subj = await _create_student_and_subject("ht_leak", "ht_leak@example.com")
    cfg = Settings(ENABLE_HINT_TUTOR=True, HINT_TUTOR_MAX_REQUESTS_PER_QUESTION=10)
    options = [
        "A) g(n) only",
        "B) f(n) = g(n) + h(n)",
        "C) h(n) only",
        "D) g(n) - h(n)",
    ]

    # Case 1: First response leaks "(b)"; regeneration succeeds cleanly
    llm_regen = FakeLLMService(
        [
            "The answer is (b) because A* sums both terms.",
            "Combine the actual cost from the start state with an admissible heuristic estimate.",
        ]
    )
    tutor_regen = HintTutorService(
        retrieval_service=FakeRetrievalService(_sample_chunks()),
        validator_service=RetrievalValidationService(settings=cfg),
        llm_service=llm_regen,
        settings=cfg,
    )

    monkeypatch.setenv("ENABLE_HINT_TUTOR", "true")
    get_settings.cache_clear()
    app.dependency_overrides[get_hint_tutor_service] = lambda: tutor_regen
    try:
        r_regen = await async_client.post(
            "/api/v1/tutor/hint",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "subject_id": str(subj.id),
                "concept": "A Star Search",
                "question_stem": "Which evaluation function does A* search minimize?",
                "options": options,
                "correct_answer": "B) f(n) = g(n) + h(n)",
                "level": 3,
            },
        )
        assert r_regen.status_code == 200
        d_regen = r_regen.json()
        assert d_regen["grounded"] is True
        assert d_regen["fallback_used"] is False
        assert len(llm_regen.calls) == 2
        assert "CRITICAL CONSTRAINT" in llm_regen.calls[1]["messages"][0]["content"]
        assert not check_hint_leakage(d_regen["hint"], "B) f(n) = g(n) + h(n)", options)[0]

        # Case 2: Both attempts leak -> falls back to cited templated hint from chunk
        llm_fail = FakeLLMService(
            [
                "The answer is (b).",
                "Pick option B: f(n) = g(n) + h(n).",
            ]
        )
        tutor_fb = HintTutorService(
            retrieval_service=FakeRetrievalService(_sample_chunks()),
            validator_service=RetrievalValidationService(settings=cfg),
            llm_service=llm_fail,
            settings=cfg,
        )
        app.dependency_overrides[get_hint_tutor_service] = lambda: tutor_fb

        r_fb = await async_client.post(
            "/api/v1/tutor/hint",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "subject_id": str(subj.id),
                "concept": "A Star Search",
                "question_stem": "Which evaluation function does A* search minimize?",
                "options": options,
                "correct_answer": "B) f(n) = g(n) + h(n)",
                "level": 2,
            },
        )
        assert r_fb.status_code == 200
        d_fb = r_fb.json()
        assert d_fb["grounded"] is True
        assert d_fb["fallback_used"] is True
        assert len(d_fb["citations"]) >= 1
        assert len(llm_fail.calls) == 2
        assert not check_hint_leakage(d_fb["hint"], "B) f(n) = g(n) + h(n)", options)[0]
    finally:
        app.dependency_overrides.clear()
        monkeypatch.delenv("ENABLE_HINT_TUTOR", raising=False)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_hint_tutor_level_4_allowed_to_contain_answer(
    async_client: AsyncClient, monkeypatch
):
    _, token, subj = await _create_student_and_subject("ht_l4", "ht_l4@example.com")
    options = [
        "A) g(n) only",
        "B) f(n) = g(n) + h(n)",
        "C) h(n) only",
        "D) g(n) - h(n)",
    ]
    fake_llm = FakeLLMService(
        ["The answer is (b) f(n) = g(n) + h(n), combining path cost and heuristic estimate."]
    )
    cfg = Settings(ENABLE_HINT_TUTOR=True)
    tutor = HintTutorService(
        retrieval_service=FakeRetrievalService(_sample_chunks()),
        validator_service=RetrievalValidationService(settings=cfg),
        llm_service=fake_llm,
        settings=cfg,
    )

    monkeypatch.setenv("ENABLE_HINT_TUTOR", "true")
    get_settings.cache_clear()
    app.dependency_overrides[get_hint_tutor_service] = lambda: tutor
    try:
        resp = await async_client.post(
            "/api/v1/tutor/hint",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "subject_id": str(subj.id),
                "concept": "A Star Search",
                "question_stem": "Which evaluation function does A* search minimize?",
                "options": options,
                "correct_answer": "B) f(n) = g(n) + h(n)",
                "level": 4,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["grounded"] is True
        assert data["fallback_used"] is False
        assert data["level"] == 4
        assert data["max_level_reached"] == 4
        assert data["hint"].startswith("Full Solution:")
        assert "(b)" in data["hint"]
        assert len(fake_llm.calls) == 1
    finally:
        app.dependency_overrides.clear()
        monkeypatch.delenv("ENABLE_HINT_TUTOR", raising=False)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_hint_tutor_rate_limit_per_user_and_question(
    async_client: AsyncClient, monkeypatch
):
    _, token1, subj = await _create_student_and_subject("ht_rl1", "ht_rl1@example.com")
    # Create second student
    async with async_session_factory() as session:
        u2 = User(
            username="ht_rl2",
            email="ht_rl2@example.com",
            password_hash=hash_password("SecurePassword123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        session.add(u2)
        await session.flush()
        session.add(StudentProfile(user_id=u2.id, branch="CSE", active_semester="S7"))
        await session.commit()
        token2 = create_access_token(
            {"sub": str(u2.id), "username": u2.username, "role": u2.role}
        )

    fake_llm = FakeLLMService(["Hint 1.", "Hint 2.", "Hint 3.", "Hint 4."])
    cfg = Settings(
        ENABLE_HINT_TUTOR=True,
        HINT_TUTOR_MAX_REQUESTS_PER_QUESTION=2,
        HINT_TUTOR_RATE_WINDOW_SECONDS=300,
    )
    tutor = HintTutorService(
        retrieval_service=FakeRetrievalService(_sample_chunks()),
        validator_service=RetrievalValidationService(settings=cfg),
        llm_service=fake_llm,
        settings=cfg,
    )

    monkeypatch.setenv("ENABLE_HINT_TUTOR", "true")
    monkeypatch.setenv("HINT_TUTOR_MAX_REQUESTS_PER_QUESTION", "2")
    get_settings.cache_clear()
    app.dependency_overrides[get_hint_tutor_service] = lambda: tutor
    try:
        q1 = str(uuid.uuid4())
        q2 = str(uuid.uuid4())
        base_body = {
            "subject_id": str(subj.id),
            "concept": "A Star Search",
            "question_id": q1,
            "question_stem": "Which evaluation function does A* search minimize?",
            "level": 1,
        }

        assert (await async_client.post("/api/v1/tutor/hint", headers={"Authorization": f"Bearer {token1}"}, json=base_body)).status_code == 200
        assert (await async_client.post("/api/v1/tutor/hint", headers={"Authorization": f"Bearer {token1}"}, json={**base_body, "level": 2})).status_code == 200
        r3 = await async_client.post("/api/v1/tutor/hint", headers={"Authorization": f"Bearer {token1}"}, json={**base_body, "level": 3})
        assert r3.status_code == 429

        # Different question for user 1 is still allowed
        assert (await async_client.post("/api/v1/tutor/hint", headers={"Authorization": f"Bearer {token1}"}, json={**base_body, "question_id": q2})).status_code == 200
        # Same question for user 2 is still allowed
        assert (await async_client.post("/api/v1/tutor/hint", headers={"Authorization": f"Bearer {token2}"}, json=base_body)).status_code == 200
    finally:
        app.dependency_overrides.clear()
        monkeypatch.delenv("ENABLE_HINT_TUTOR", raising=False)
        monkeypatch.delenv("HINT_TUTOR_MAX_REQUESTS_PER_QUESTION", raising=False)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_hint_tutor_free_text_mode_without_answer_sets_leakage_checked_false(
    async_client: AsyncClient, monkeypatch
):
    _, token, subj = await _create_student_and_subject("ht_ft", "ht_ft@example.com")
    fake_llm = FakeLLMService(["Focus on how A* combines path cost and heuristic estimates."])
    cfg = Settings(ENABLE_HINT_TUTOR=True)
    tutor = HintTutorService(
        retrieval_service=FakeRetrievalService(_sample_chunks()),
        validator_service=RetrievalValidationService(settings=cfg),
        llm_service=fake_llm,
        settings=cfg,
    )
    monkeypatch.setenv("ENABLE_HINT_TUTOR", "true")
    get_settings.cache_clear()
    app.dependency_overrides[get_hint_tutor_service] = lambda: tutor
    try:
        resp = await async_client.post(
            "/api/v1/tutor/hint",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "subject_id": str(subj.id),
                "question_stem": "Which evaluation function does A* search minimize?",
                "options": ["A) g(n) only", "B) f(n) = g(n) + h(n)"],
                "level": 2,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["grounded"] is True
        assert data["leakage_checked"] is False
        assert data["max_level_allowed"] == 4
    finally:
        app.dependency_overrides.clear()
        monkeypatch.delenv("ENABLE_HINT_TUTOR", raising=False)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_hint_tutor_question_ref_resolution_ownership_caps_and_graded_refusal(
    async_client: AsyncClient, monkeypatch
):
    user1, token1, subj = await _create_student_and_subject("ht_ref1", "ht_ref1@example.com")
    async with async_session_factory() as session:
        user2 = User(
            username="ht_ref2",
            email="ht_ref2@example.com",
            password_hash=hash_password("SecurePassword123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        session.add(user2)
        await session.flush()
        session.add(StudentProfile(user_id=user2.id, branch="CSE", active_semester="S7"))

        # 1. Active quiz question belonging to user1
        quiz = Quiz(
            title="AI Quiz",
            description="A* quiz",
            subject_id=subj.id,
            module="Module 1",
            topic="A Star Search",
            quiz_type="KNOWLEDGE_CHECK",
            user_id=user1.id,
            status="IN_PROGRESS",
            question_count=1,
            estimated_minutes=5,
        )
        q_quiz = QuizQuestion(
            question_order=1,
            question_type="MCQ",
            question_text="Which evaluation function does A* search minimize?",
            options_json=["A) g(n) only", "B) f(n) = g(n) + h(n)", "C) h(n) only"],
            correct_answer="B) f(n) = g(n) + h(n)",
            explanation="A* sums g(n) and h(n).",
            module="Module 1",
            topic="A Star Search",
        )
        quiz.questions.append(q_quiz)

        # 2. Active daily task verification question belonging to user1
        dt_quiz = Quiz(
            title="Daily Task Verification",
            description="Verify A*",
            subject_id=subj.id,
            module="Module 1",
            topic="A Star Search",
            quiz_type="DAILY_TASK_VERIFICATION",
            user_id=user1.id,
            status="PENDING",
            question_count=1,
            estimated_minutes=10,
        )
        q_dt = QuizQuestion(
            question_order=1,
            question_type="MCQ",
            question_text="When is A* search optimal?",
            options_json=["A) Always", "B) When the heuristic is admissible"],
            correct_answer="B) When the heuristic is admissible",
            module="Module 1",
            topic="A Star Search",
        )
        dt_quiz.questions.append(q_dt)

        # 3. Graded / answered quiz question belonging to user1
        graded_quiz = Quiz(
            title="Completed Exam Practice",
            description="Exam practice",
            subject_id=subj.id,
            module="Module 1",
            topic="A Star Search",
            quiz_type="EXAM_PRACTICE",
            user_id=user1.id,
            status="IN_PROGRESS",
            question_count=1,
            estimated_minutes=5,
        )
        q_graded = QuizQuestion(
            question_order=1,
            question_type="MCQ",
            question_text="What does h(n) estimate in A* search?",
            options_json=["A) Past cost", "B) Remaining cost to goal"],
            correct_answer="B) Remaining cost to goal",
            module="Module 1",
            topic="A Star Search",
        )
        graded_quiz.questions.append(q_graded)
        session.add_all([quiz, dt_quiz, graded_quiz])
        await session.flush()

        att = QuizAttempt(
            quiz_id=graded_quiz.id,
            user_id=user1.id,
            score=1.0,
            total_questions=1,
            correct_answers=1,
            percentage=100.0,
        )
        session.add(att)
        await session.flush()
        session.add(
            QuizAnswer(
                attempt_id=att.id,
                question_id=q_graded.id,
                answer_text="B) Remaining cost to goal",
                is_correct=True,
                score=1.0,
            )
        )
        await session.commit()
        token2 = create_access_token(
            {"sub": str(user2.id), "username": user2.username, "role": user2.role}
        )
        q_quiz_id, q_dt_id, q_graded_id = q_quiz.id, q_dt.id, q_graded.id

    fake_llm = FakeLLMService(
        [
            # First call leaks stored correct_answer despite client passing bogus correct_answer; retry is clean
            "The answer is (b) f(n) = g(n) + h(n).",
            "Consider combining path cost from start with the heuristic estimate.",
            # Level 4 explanation (stored answer appended without sending it to LLM)
            "A* balances exact cost from the start and heuristic estimate to the goal.",
            # Daily task level 3
            "Check the property required of the heuristic function for optimality.",
        ]
    )
    cfg = Settings(
        ENABLE_HINT_TUTOR=True,
        HINT_TUTOR_MAX_LEVEL_QUIZ=4,
        HINT_TUTOR_MAX_LEVEL_EXAM_PRACTICE=4,
        HINT_TUTOR_MAX_LEVEL_DAILY_TASK=3,
    )
    tutor = HintTutorService(
        retrieval_service=FakeRetrievalService(_sample_chunks()),
        validator_service=RetrievalValidationService(settings=cfg),
        llm_service=fake_llm,
        settings=cfg,
    )

    monkeypatch.setenv("ENABLE_HINT_TUTOR", "true")
    get_settings.cache_clear()
    app.dependency_overrides[get_hint_tutor_service] = lambda: tutor
    try:
        # A. Client passes spoofed stem, options, and bogus correct_answer; server ignores all three
        r_ref = await async_client.post(
            "/api/v1/tutor/hint",
            headers={"Authorization": f"Bearer {token1}"},
            json={
                "question_ref": {"source": "quiz", "id": str(q_quiz_id)},
                "question_stem": "COMPLETELY UNRELATED SPOOFED STEM",
                "options": ["X) Spoofed"],
                "correct_answer": "X) Spoofed",
                "level": 2,
            },
        )
        assert r_ref.status_code == 200
        d_ref = r_ref.json()
        assert d_ref["grounded"] is True
        assert d_ref["leakage_checked"] is True
        assert d_ref["max_level_allowed"] == 4
        assert len(fake_llm.calls) == 2  # regenerated because stored answer leaked in draft 1
        prompt_sent = fake_llm.calls[0]["messages"][0]["content"]
        assert "Which evaluation function does A* search minimize?" in prompt_sent
        assert "SPOOFED" not in prompt_sent
        assert "A* sums g(n) and h(n)" not in prompt_sent

        # B. Level 4 in question_ref mode reveals stored answer without sending it to LLM
        r_l4 = await async_client.post(
            "/api/v1/tutor/hint",
            headers={"Authorization": f"Bearer {token1}"},
            json={"question_ref": {"source": "quiz", "id": str(q_quiz_id)}, "level": 4},
        )
        assert r_l4.status_code == 200
        d_l4 = r_l4.json()
        assert d_l4["leakage_checked"] is False
        assert "B) f(n) = g(n) + h(n)" in d_l4["hint"]
        assert d_l4["hint"].startswith("Full Solution:")

        # C. Another user is refused with 404 (no existence leak)
        r_other = await async_client.post(
            "/api/v1/tutor/hint",
            headers={"Authorization": f"Bearer {token2}"},
            json={"question_ref": {"source": "quiz", "id": str(q_quiz_id)}, "level": 1},
        )
        assert r_other.status_code == 404

        # D. Daily task level cap is 3: level 4 is rejected with 4xx mentioning cap 3; level 3 succeeds
        r_dt_cap = await async_client.post(
            "/api/v1/tutor/hint",
            headers={"Authorization": f"Bearer {token1}"},
            json={"question_ref": {"source": "daily_task", "id": str(q_dt_id)}, "level": 4},
        )
        assert r_dt_cap.status_code == 400
        assert "3" in r_dt_cap.text

        r_dt_ok = await async_client.post(
            "/api/v1/tutor/hint",
            headers={"Authorization": f"Bearer {token1}"},
            json={"question_ref": {"source": "daily_task", "id": str(q_dt_id)}, "level": 3},
        )
        assert r_dt_ok.status_code == 200
        assert r_dt_ok.json()["max_level_allowed"] == 3
        assert r_dt_ok.json()["leakage_checked"] is True

        # E. Already-answered & graded question is refused
        r_graded = await async_client.post(
            "/api/v1/tutor/hint",
            headers={"Authorization": f"Bearer {token1}"},
            json={"question_ref": {"source": "exam_practice", "id": str(q_graded_id)}, "level": 1},
        )
        assert r_graded.status_code == 400
        assert "already been answered" in r_graded.text.lower()
    finally:
        app.dependency_overrides.clear()
        monkeypatch.delenv("ENABLE_HINT_TUTOR", raising=False)
        get_settings.cache_clear()
