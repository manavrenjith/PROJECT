"""Tests for flag-gated concept-targeted exam practice (Part A)."""

import json
import uuid
from typing import Any, Dict, List, Optional

from httpx import AsyncClient
import pytest
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.config import Settings, get_settings
from app.core.security import create_access_token, hash_password
from app.db.models.answer_event import AnswerEvent
from app.db.models.concept import Concept
from app.db.models.quiz import QuizQuestion
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.main import app
from app.schemas.exam_practice import ExamPracticeGenerateRequest
from app.schemas.quiz import QuizSubmitAnswerItem
from app.services.exam_practice import ExamPracticeService, get_exam_practice_service
from app.services.retrieval_validator import get_retrieval_validator


class FakeRetrievalService:
    """Fake retrieval tracking queries and optionally returning concept-less chunks."""

    def __init__(self, *, empty_for_concept_phrase: Optional[str] = None):
        self.queries: List[str] = []
        self.calls: List[Dict[str, Any]] = []
        self.empty_for_concept_phrase = empty_for_concept_phrase

    async def search(
        self,
        query: str,
        subject_code: Optional[str] = None,
        module: Optional[str] = None,
        branch: Optional[str] = None,
        semester: Optional[str] = None,
        document_type: Optional[str] = None,
        exclude_document_types: Optional[List[str]] = None,
        top_k: int = 6,
        db_session: Any = None,
    ) -> List[Dict[str, Any]]:
        self.queries.append(query)
        self.calls.append({"query": query, "subject_code": subject_code, "module": module})
        if self.empty_for_concept_phrase and self.empty_for_concept_phrase.lower() in query.lower():
            return []
        return [
            {
                "chunk_id": "chunk-1",
                "content": (
                    "Alpha-Beta Pruning eliminates branches in minimax adversarial game trees "
                    "whenever beta is less than or equal to alpha, preserving the exact minimax value "
                    "while reducing evaluated nodes. Module-level heuristic search also uses evaluation functions."
                ),
                "metadata": {
                    "subject_code": subject_code or "CST401",
                    "branch": branch or "CSE",
                    "semester": semester or "S7",
                    "module": module or "Module 2",
                    "document_id": str(uuid.uuid4()),
                    "document_title": "CST401 Module 2 Notes",
                    "file_name": "cst401_mod2.pdf",
                },
                "score": 0.91,
            }
        ]


class FakeLLMService:
    """Fake LLM returning well-formed grounded questions and capturing prompts."""

    def __init__(self, emitted_topic: str = "Adversarial Pruning Variants"):
        self.prompts: List[str] = []
        self.emitted_topic = emitted_topic

    async def generate(
        self,
        messages: List[Dict[str, str]],
        system_prompt: str = "",
        temperature: float = 0.2,
        max_tokens: int = 3000,
    ):
        prompt = messages[0]["content"]
        self.prompts.append(prompt)
        questions = [
            {
                "question_order": i + 1,
                "question_type": "MCQ",
                "concept": self.emitted_topic,
                "source_excerpt_index": 1,
                "grounding_evidence": "Alpha-Beta Pruning eliminates branches in minimax adversarial game trees",
                "question_text": (
                    f"Question {i + 1}: Under what condition does minimax branch elimination halt further "
                    f"node expansion in game trees ({i + 1})?"
                ),
                "options": [
                    "beta <= alpha",
                    "alpha == 0 only",
                    "depth == infinity",
                    "heuristic == 0",
                ],
                "correct_answer": "beta <= alpha",
                "explanation": "Branches are pruned when beta is less than or equal to alpha.",
            }
            for i in range(6)
        ]
        return json.dumps({"title": "Exam Practice", "description": "Concept check", "questions": questions}), "fake"


async def _seed_user_and_subjects():
    async with async_session_factory() as session:
        user = User(
            username="target_stu",
            email="target@example.com",
            password_hash=hash_password("SecurePassword123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        session.add(user)
        await session.flush()
        session.add(StudentProfile(user_id=user.id, branch="CSE", active_semester="S7"))

        subj_a = Subject(
            code="CST401",
            name="Artificial Intelligence",
            branch="CSE",
            semester="S7",
            description="AI",
        )
        subj_b = Subject(
            code="CST402",
            name="Distributed Systems",
            branch="CSE",
            semester="S7",
            description="DS",
        )
        session.add_all([subj_a, subj_b])
        await session.flush()

        c_a = Concept(
            subject_id=subj_a.id,
            module="Module 2",
            topic="Alpha-Beta Pruning",
            canonical_key="alpha_beta_pruning_v2",
        )
        c_b = Concept(
            subject_id=subj_b.id,
            module="Module 1",
            topic="Vector Clocks",
            canonical_key="vector_clocks",
        )
        session.add_all([c_a, c_b])
        await session.commit()
        token = create_access_token({"sub": str(user.id), "email": user.email, "role": user.role})
        return user, token, subj_a, subj_b, c_a, c_b


@pytest.mark.asyncio
async def test_targeted_generation_puts_concept_in_query_prompt_and_answer_events(monkeypatch):
    monkeypatch.setenv("ENABLE_ANSWER_EVENT_LOGGING", "true")
    monkeypatch.setenv("ENABLE_CONCEPT_TARGETED_PRACTICE", "true")
    get_settings.cache_clear()

    try:
        user, _tok, subj_a, _subj_b, c_a, _c_b = await _seed_user_and_subjects()
        fake_retrieval = FakeRetrievalService()
        fake_llm = FakeLLMService(emitted_topic="Completely Different Fuzzy Name")
        service = ExamPracticeService(
            retrieval_service=fake_retrieval,
            llm_service=fake_llm,
            validator_service=get_retrieval_validator(),
            settings=Settings(
                ENABLE_CONCEPT_TARGETED_PRACTICE=True,
                ENABLE_ANSWER_EVENT_LOGGING=True,
            ),
        )

        async with async_session_factory() as session:
            db_user = (
                await session.execute(
                    select(User).where(User.id == user.id).options(selectinload(User.profile))
                )
            ).scalar_one()
            req = ExamPracticeGenerateRequest(
                subject_id=subj_a.id,
                mode="MODULE_PRACTICE",
                module="Module 2",
                question_count=5,
                concept_id=c_a.id,
            )
            res = await service.generate_exam_practice(req, db_user, session)

            assert res.concept_targeting == "targeted"
            assert len(fake_retrieval.queries) == 1
            assert "Alpha-Beta Pruning" in fake_retrieval.queries[0]
            assert "alpha_beta_pruning_v2" in fake_retrieval.queries[0]
            assert len(fake_llm.prompts) == 1
            assert "Alpha-Beta Pruning" in fake_llm.prompts[0]
            assert "alpha_beta_pruning_v2" in fake_llm.prompts[0]

            # Stored QuizQuestions deterministically carry targeted_concept_id
            qs = list(
                (await session.execute(select(QuizQuestion).where(QuizQuestion.quiz_id == res.id)))
                .scalars()
                .all()
            )
            assert len(qs) == 5
            for q in qs:
                assert (q.metadata_json or {}).get("targeted_concept_id") == str(c_a.id)
                assert q.topic == "Alpha-Beta Pruning"

            # Submit resolves AnswerEvents directly to c_a.id (NOT fuzzy topic matching)
            answers = [QuizSubmitAnswerItem(question_id=q.id, answer="beta <= alpha") for q in qs]
            await service.submit_exam_practice(res.id, answers, db_user, session)

            evts = list(
                (
                    await session.execute(
                        select(AnswerEvent).where(AnswerEvent.user_id == user.id)
                    )
                )
                .scalars()
                .all()
            )
            assert len(evts) == 5
            assert all(e.concept_id == c_a.id for e in evts)
    finally:
        monkeypatch.delenv("ENABLE_ANSWER_EVENT_LOGGING", raising=False)
        monkeypatch.delenv("ENABLE_CONCEPT_TARGETED_PRACTICE", raising=False)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_targeted_practice_fallback_when_concept_retrieval_empty():
    user, _tok, subj_a, _subj_b, c_a, _c_b = await _seed_user_and_subjects()
    fake_retrieval = FakeRetrievalService(empty_for_concept_phrase="alpha_beta_pruning_v2")
    fake_llm = FakeLLMService(emitted_topic="General Adversarial Search")
    service = ExamPracticeService(
        retrieval_service=fake_retrieval,
        llm_service=fake_llm,
        validator_service=get_retrieval_validator(),
        settings=Settings(ENABLE_CONCEPT_TARGETED_PRACTICE=True),
    )

    async with async_session_factory() as session:
        db_user = (
            await session.execute(
                select(User).where(User.id == user.id).options(selectinload(User.profile))
            )
        ).scalar_one()
        req = ExamPracticeGenerateRequest(
            subject_id=subj_a.id,
            mode="MODULE_PRACTICE",
            module="Module 2",
            question_count=5,
            concept_id=c_a.id,
        )
        res = await service.generate_exam_practice(req, db_user, session)

        assert res.concept_targeting == "fallback_module"
        # First query was concept-targeted; second query fell back to module-level
        assert len(fake_retrieval.queries) == 2
        assert "alpha_beta_pruning_v2" in fake_retrieval.queries[0]
        assert "alpha_beta_pruning_v2" not in fake_retrieval.queries[1]
        assert "TARGETED CONCEPT FOCUS" not in fake_llm.prompts[0]

        qs = list(
            (await session.execute(select(QuizQuestion).where(QuizQuestion.quiz_id == res.id)))
            .scalars()
            .all()
        )
        for q in qs:
            assert (q.metadata_json or {}).get("targeted_concept_id") is None


@pytest.mark.asyncio
async def test_targeted_practice_refuses_wrong_subject_concept_and_hides_existence(
    async_client: AsyncClient, monkeypatch
):
    monkeypatch.setenv("ENABLE_CONCEPT_TARGETED_PRACTICE", "true")
    get_settings.cache_clear()
    try:
        user, token, subj_a, _subj_b, _c_a, c_b = await _seed_user_and_subjects()
        fake_retrieval = FakeRetrievalService()
        fake_llm = FakeLLMService()
        override_svc = ExamPracticeService(
            retrieval_service=fake_retrieval,
            llm_service=fake_llm,
            validator_service=get_retrieval_validator(),
            settings=Settings(ENABLE_CONCEPT_TARGETED_PRACTICE=True),
        )
        app.dependency_overrides[get_exam_practice_service] = lambda: override_svc

        headers = {"Authorization": f"Bearer {token}"}
        # Cross-subject concept returns 404 with generic message (same as missing UUID)
        r_cross = await async_client.post(
            "/api/v1/exam-practice/generate",
            json={"subject_id": str(subj_a.id), "mode": "MODULE_PRACTICE", "concept_id": str(c_b.id)},
            headers=headers,
        )
        r_missing = await async_client.post(
            "/api/v1/exam-practice/generate",
            json={"subject_id": str(subj_a.id), "mode": "MODULE_PRACTICE", "concept_id": str(uuid.uuid4())},
            headers=headers,
        )
        assert r_cross.status_code == 404
        assert r_missing.status_code == 404
        assert r_cross.json()["error"]["code"] == r_missing.json()["error"]["code"]
        assert r_cross.json()["error"]["message"] == r_missing.json()["error"]["message"]
        assert fake_retrieval.queries == []
    finally:
        app.dependency_overrides.clear()
        monkeypatch.delenv("ENABLE_CONCEPT_TARGETED_PRACTICE", raising=False)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_flag_off_and_absent_concept_id_identical_behaviour():
    user, _tok, subj_a, _subj_b, c_a, c_b = await _seed_user_and_subjects()

    ret_off = FakeRetrievalService()
    llm_off = FakeLLMService(emitted_topic="Module 2 Search")
    svc_off = ExamPracticeService(
        retrieval_service=ret_off,
        llm_service=llm_off,
        validator_service=get_retrieval_validator(),
        settings=Settings(ENABLE_CONCEPT_TARGETED_PRACTICE=False),
    )

    ret_absent = FakeRetrievalService()
    llm_absent = FakeLLMService(emitted_topic="Module 2 Search")
    svc_absent = ExamPracticeService(
        retrieval_service=ret_absent,
        llm_service=llm_absent,
        validator_service=get_retrieval_validator(),
        settings=Settings(ENABLE_CONCEPT_TARGETED_PRACTICE=True),
    )

    async with async_session_factory() as session:
        db_user = (
            await session.execute(
                select(User).where(User.id == user.id).options(selectinload(User.profile))
            )
        ).scalar_one()
        # Flag off ignores concept_id (even a cross-subject one) and stays module-level
        res_off = await svc_off.generate_exam_practice(
            ExamPracticeGenerateRequest(
                subject_id=subj_a.id,
                mode="MODULE_PRACTICE",
                module="Module 2",
                question_count=5,
                concept_id=c_b.id,
            ),
            db_user,
            session,
        )
        res_absent = await svc_absent.generate_exam_practice(
            ExamPracticeGenerateRequest(
                subject_id=subj_a.id,
                mode="MODULE_PRACTICE",
                module="Module 2",
                question_count=5,
                concept_id=None,
            ),
            db_user,
            session,
        )

    assert res_off.concept_targeting == "off"
    assert res_absent.concept_targeting == "off"
    assert ret_off.queries == ret_absent.queries
    assert llm_off.prompts == llm_absent.prompts
    assert [q.question_text for q in res_off.questions] == [q.question_text for q in res_absent.questions]
    assert [q.topic for q in res_off.questions] == [q.topic for q in res_absent.questions]
