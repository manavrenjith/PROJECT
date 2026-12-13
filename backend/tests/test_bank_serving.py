"""Tests for reviewed question-bank serving in exam practice (Part C)."""

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.config import Settings, get_settings
from app.core.security import hash_password
from app.db.models.answer_event import AnswerEvent
from app.db.models.concept import Concept
from app.db.models.question_bank_item import QuestionBankItem
from app.db.models.quiz import Quiz, QuizAnswer
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.schemas.exam_practice import ExamPracticeGenerateRequest
from app.schemas.quiz import QuizSubmitAnswerItem
from app.services.exam_practice import ExamPracticeService
from app.services.question_bank import normalise_and_hash
from app.services.quiz import QuizService
from app.services.retrieval_validator import get_retrieval_validator
from scripts.bank_item_stats import load_and_compute_item_stats


class FakeRetrieval:
    """Fake retrieval that tracks calls and emits grounded Alpha-Beta Pruning chunks."""

    def __init__(self) -> None:
        self.queries: List[str] = []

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
        return [
            {
                "chunk_id": "chunk-ab-1",
                "content": (
                    "Alpha-Beta Pruning eliminates minimax search branches when beta <= alpha, "
                    "preserving exact game-tree optimality while bounding evaluated nodes."
                ),
                "metadata": {
                    "subject_code": subject_code or "CST401",
                    "branch": branch or "CSE",
                    "semester": semester or "S7",
                    "module": module or "Module 2",
                    "document_id": str(uuid.uuid4()),
                    "document_title": "AI Module 2 Notes",
                    "file_name": "mod2.pdf",
                },
                "score": 0.92,
            }
        ]


class FakeLLM:
    """Fake LLM returning valid grounded questions and tracking call counts."""

    def __init__(self) -> None:
        self.prompts: List[str] = []

    async def generate(
        self,
        messages: List[Dict[str, str]],
        system_prompt: str = "",
        temperature: float = 0.2,
        max_tokens: int = 3000,
    ):
        self.prompts.append(messages[0]["content"])
        questions = [
            {
                "question_order": i + 1,
                "question_type": "MCQ",
                "concept": "Alpha-Beta Pruning",
                "source_excerpt_index": 1,
                "grounding_evidence": "Alpha-Beta Pruning eliminates minimax search branches when beta <= alpha",
                "question_text": (
                    f"LLM Generated Question {i + 1}: Under what inequality does Alpha-Beta Pruning "
                    f"terminate remaining minimax child nodes in adversarial trees ({i + 1})?"
                ),
                "options": [
                    "When beta <= alpha",
                    "When depth reaches infinity",
                    "When branching factor is zero",
                    "When heuristic score is negative",
                ],
                "correct_answer": "When beta <= alpha",
                "explanation": "Alpha-Beta Pruning terminates branch exploration when beta <= alpha.",
            }
            for i in range(6)
        ]
        return json.dumps({"title": "Generated Practice", "description": "Concept practice", "questions": questions}), "fake-llm"


async def _seed_user_subject_concept(
    session,
    *,
    email: Optional[str] = None,
    subject_code: Optional[str] = None,
) -> tuple[User, Subject, Concept]:
    uid = uuid.uuid4()
    subj_code = subject_code or f"TST{uid.hex[:5].upper()}"
    user = User(
        id=uid,
        username=f"bank_stu_{uid.hex[:8]}",
        email=email or f"student_{uid.hex[:8]}@example.com",
        password_hash=hash_password("Pass123!"),
        role="student",
        is_active=True,
        is_verified=True,
    )
    session.add(user)
    await session.flush()
    profile = StudentProfile(
        id=uuid.uuid4(),
        user_id=user.id,
        branch="CSE",
        active_semester="S7",
    )
    subject = Subject(
        id=uuid.uuid4(),
        code=subj_code,
        name="Artificial Intelligence",
        branch="CSE",
        semester="S7",
        description="AI",
    )
    session.add_all([profile, subject])
    await session.flush()
    concept = Concept(
        id=uuid.uuid4(),
        subject_id=subject.id,
        module="Module 2",
        topic="Alpha-Beta Pruning",
        canonical_key="alpha_beta_pruning",
    )
    session.add(concept)
    await session.commit()
    user = (
        await session.execute(
            select(User).options(selectinload(User.profile)).where(User.id == uid)
        )
    ).scalar_one()
    return user, subject, concept


def _make_bank_item(
    *,
    subject_id: uuid.UUID,
    concept_id: uuid.UUID,
    stem: str,
    question_type: str = "MCQ",
    options: Optional[List[str]] = None,
    correct_answer: Optional[str] = "B",
    key_points: Optional[List[str]] = None,
    status: str = "REVIEWED",
    held_out: bool = False,
) -> QuestionBankItem:
    content_hash = normalise_and_hash(stem, options, question_type)
    return QuestionBankItem(
        id=uuid.uuid4(),
        subject_id=subject_id,
        concept_id=concept_id,
        module="Module 2",
        source="LLM_DRAFT",
        question_type=question_type,
        stem=stem,
        options=options,
        correct_answer=correct_answer,
        key_points=key_points,
        marks=3,
        citation={"source_reference": "Module 2 Curated Bank"},
        status=status,
        held_out=held_out,
        frozen_at=datetime.now(timezone.utc) if held_out else None,
        reviewed_by="human-reviewer",
        content_hash=content_hash,
    )


def _build_service(
    *,
    enable_bank_serving: bool,
    enable_concept_targeting: bool = True,
) -> tuple[ExamPracticeService, FakeRetrieval, FakeLLM]:
    retrieval = FakeRetrieval()
    llm = FakeLLM()
    settings = Settings(
        ENABLE_CONCEPT_TARGETED_PRACTICE=enable_concept_targeting,
        ENABLE_BANK_SERVING=enable_bank_serving,
        ENABLE_QUESTION_BANK_CAPTURE=False,
        ENABLE_MASTERY_GAMIFICATION=False,
        EXAM_PRACTICE_MIN_QUESTION_COUNT=1,
        EXAM_PRACTICE_MAX_QUESTION_COUNT=10,
    )
    quiz_svc = QuizService(settings=settings, retrieval_service=retrieval, llm_service=llm)
    svc = ExamPracticeService(
        settings=settings,
        retrieval_service=retrieval,
        validator_service=get_retrieval_validator(),
        llm_service=llm,
        quiz_service=quiz_svc,
    )
    return svc, retrieval, llm


@pytest.mark.asyncio
async def test_bank_only_serving_skips_llm_and_sets_question_source():
    async with async_session_factory() as session:
        user, subject, concept = await _seed_user_subject_concept(session)
        items = [
            _make_bank_item(
                subject_id=subject.id,
                concept_id=concept.id,
                stem=f"Curated MCQ {i}: Which pruning rule bounds minimax search?",
                options=["Depth bound", "Alpha-Beta bound", "FIFO bound", "DFS stack"],
                correct_answer="Alpha-Beta bound",
            )
            for i in range(5)
        ]
        session.add_all(items)
        await session.commit()
        user = (
            await session.execute(
                select(User).options(selectinload(User.profile)).where(User.id == user.id)
            )
        ).scalar_one()

        svc, retrieval, llm = _build_service(enable_bank_serving=True)
        resp = await svc.generate_exam_practice(
            ExamPracticeGenerateRequest(
                subject_id=subject.id,
                mode="MODULE_PRACTICE",
                module="Module 2",
                concept_id=concept.id,
                question_count=5,
            ),
            user=user,
            db=session,
        )
        assert resp.question_source == "bank"
        assert resp.concept_targeting == "targeted"
        assert resp.question_count == 5
        assert len(resp.questions) == 5
        assert all(q.question_source == "bank" for q in resp.questions)
        assert len(llm.prompts) == 0
        assert len(retrieval.queries) == 0


@pytest.mark.asyncio
async def test_mixed_serving_tops_up_with_llm():
    async with async_session_factory() as session:
        user, subject, concept = await _seed_user_subject_concept(session)
        items = [
            _make_bank_item(
                subject_id=subject.id,
                concept_id=concept.id,
                stem=f"Bank Item {i}: What does alpha represent in Alpha-Beta Pruning?",
                options=["Lower bound for MAX", "Upper bound for MIN", "Branch factor", "Leaf depth"],
                correct_answer="Lower bound for MAX",
            )
            for i in range(2)
        ]
        session.add_all(items)
        await session.commit()
        user = (
            await session.execute(
                select(User).options(selectinload(User.profile)).where(User.id == user.id)
            )
        ).scalar_one()

        svc, retrieval, llm = _build_service(enable_bank_serving=True)
        resp = await svc.generate_exam_practice(
            ExamPracticeGenerateRequest(
                subject_id=subject.id,
                mode="MODULE_PRACTICE",
                module="Module 2",
                concept_id=concept.id,
                question_count=5,
            ),
            user=user,
            db=session,
        )
        assert resp.question_source == "mixed"
        assert resp.question_count == 5
        assert [q.question_source for q in resp.questions] == ["bank", "bank", "generated", "generated", "generated"]
        assert len(llm.prompts) == 1
        assert len(retrieval.queries) >= 1


@pytest.mark.asyncio
async def test_generated_only_when_no_reviewed_items_available():
    async with async_session_factory() as session:
        user, subject, concept = await _seed_user_subject_concept(session)
        draft = _make_bank_item(
            subject_id=subject.id,
            concept_id=concept.id,
            stem="Draft unreviewed question should never be served",
            options=["A", "B", "C", "D"],
            correct_answer="A",
            status="DRAFT",
        )
        retired = _make_bank_item(
            subject_id=subject.id,
            concept_id=concept.id,
            stem="Retired question should never be served",
            options=["A", "B", "C", "D"],
            correct_answer="A",
            status="RETIRED",
        )
        session.add_all([draft, retired])
        await session.commit()
        user = (
            await session.execute(
                select(User).options(selectinload(User.profile)).where(User.id == user.id)
            )
        ).scalar_one()

        svc, _, llm = _build_service(enable_bank_serving=True)
        resp = await svc.generate_exam_practice(
            ExamPracticeGenerateRequest(
                subject_id=subject.id,
                mode="MODULE_PRACTICE",
                module="Module 2",
                concept_id=concept.id,
                question_count=5,
            ),
            user=user,
            db=session,
        )
        assert resp.question_source == "generated"
        assert [q.question_source for q in resp.questions] == ["generated"] * 5
        assert len(llm.prompts) == 1


@pytest.mark.asyncio
async def test_held_out_items_are_never_served():
    async with async_session_factory() as session:
        user, subject, concept = await _seed_user_subject_concept(session)
        held_out_items = [
            _make_bank_item(
                subject_id=subject.id,
                concept_id=concept.id,
                stem=f"Held out item {i}: must remain confidential during practice",
                options=["Opt1", "Opt2", "Opt3", "Opt4"],
                correct_answer="Opt1",
                status="REVIEWED",
                held_out=True,
            )
            for i in range(3)
        ]
        session.add_all(held_out_items)
        await session.commit()
        user = (
            await session.execute(
                select(User).options(selectinload(User.profile)).where(User.id == user.id)
            )
        ).scalar_one()

        svc, _, llm = _build_service(enable_bank_serving=True)
        resp = await svc.generate_exam_practice(
            ExamPracticeGenerateRequest(
                subject_id=subject.id,
                mode="MODULE_PRACTICE",
                module="Module 2",
                concept_id=concept.id,
                question_count=5,
            ),
            user=user,
            db=session,
        )
        assert resp.question_source == "generated"
        assert all("must remain confidential" not in q.question_text for q in resp.questions)
        assert len(llm.prompts) == 1


@pytest.mark.asyncio
async def test_recently_seen_bank_item_deprioritised():
    async with async_session_factory() as session:
        user, subject, concept = await _seed_user_subject_concept(session)
        seen_item = _make_bank_item(
            subject_id=subject.id,
            concept_id=concept.id,
            stem="Recently seen bank item alpha pruning question",
            options=["A", "B", "C", "D"],
            correct_answer="A",
        )
        fresh_items = [
            _make_bank_item(
                subject_id=subject.id,
                concept_id=concept.id,
                stem=f"Fresh unseen bank item {i} alpha pruning question",
                options=["A", "B", "C", "D"],
                correct_answer="B",
            )
            for i in range(5)
        ]
        session.add_all([seen_item, *fresh_items])
        await session.flush()

        recent_evt = AnswerEvent(
            id=uuid.uuid4(),
            user_id=user.id,
            subject_id=subject.id,
            concept_id=concept.id,
            bank_item_id=seen_item.id,
            source="EXAM_PRACTICE",
            score=1.0,
            is_correct=True,
            grader="DETERMINISTIC",
            created_at=datetime.now(timezone.utc) - timedelta(hours=2),
        )
        session.add(recent_evt)
        await session.commit()
        user = (
            await session.execute(
                select(User).options(selectinload(User.profile)).where(User.id == user.id)
            )
        ).scalar_one()

        svc, _, llm = _build_service(enable_bank_serving=True)
        resp = await svc.generate_exam_practice(
            ExamPracticeGenerateRequest(
                subject_id=subject.id,
                mode="MODULE_PRACTICE",
                module="Module 2",
                concept_id=concept.id,
                question_count=5,
            ),
            user=user,
            db=session,
        )
        served_stems = {q.question_text for q in resp.questions}
        assert seen_item.stem not in served_stems
        assert served_stems == {f.stem for f in fresh_items}
        assert len(llm.prompts) == 0


@pytest.mark.asyncio
async def test_flag_off_preserves_existing_behavior_without_question_source():
    async with async_session_factory() as session:
        user, subject, concept = await _seed_user_subject_concept(session)
        bank_item = _make_bank_item(
            subject_id=subject.id,
            concept_id=concept.id,
            stem="Curated item that must NOT be served when ENABLE_BANK_SERVING is off",
            options=["Yes", "No", "Maybe", "Never"],
            correct_answer="Yes",
        )
        session.add(bank_item)
        await session.commit()
        user = (
            await session.execute(
                select(User).options(selectinload(User.profile)).where(User.id == user.id)
            )
        ).scalar_one()

        svc, _, llm = _build_service(enable_bank_serving=False)
        resp = await svc.generate_exam_practice(
            ExamPracticeGenerateRequest(
                subject_id=subject.id,
                mode="MODULE_PRACTICE",
                module="Module 2",
                concept_id=concept.id,
                question_count=5,
            ),
            user=user,
            db=session,
        )
        assert resp.question_source is None
        assert all(q.question_source is None for q in resp.questions)
        assert all(q.question_text != bank_item.stem for q in resp.questions)
        assert len(llm.prompts) == 1


@pytest.mark.asyncio
async def test_end_to_end_serve_grade_answer_event_and_item_stats(monkeypatch):
    monkeypatch.setenv("ENABLE_ANSWER_EVENT_LOGGING", "true")
    get_settings.cache_clear()
    try:
        await _run_e2e_serve_grade_answer_event_and_item_stats()
    finally:
        get_settings.cache_clear()


async def _run_e2e_serve_grade_answer_event_and_item_stats():
    async with async_session_factory() as session:
        user, subject, concept = await _seed_user_subject_concept(session)
        mcq_items = [
            _make_bank_item(
                subject_id=subject.id,
                concept_id=concept.id,
                stem=f"MCQ Bank {i}: Which value updates lower bound at MAX nodes in Alpha-Beta Pruning?",
                options=["beta", "alpha", "gamma", "delta"],
                correct_answer="B",
            )
            for i in range(3)
        ]
        short_items = [
            _make_bank_item(
                subject_id=subject.id,
                concept_id=concept.id,
                stem=f"Short Bank {i}: State two key advantages of Alpha-Beta Pruning in game search.",
                question_type="SHORT",
                options=None,
                correct_answer=None,
                key_points=[
                    "eliminates suboptimal game tree branches early",
                    "preserves exact minimax optimal decision move",
                ],
            )
            for i in range(2)
        ]
        all_bank_items = mcq_items + short_items
        session.add_all(all_bank_items)
        await session.commit()
        user = (
            await session.execute(
                select(User).options(selectinload(User.profile)).where(User.id == user.id)
            )
        ).scalar_one()

        svc, retrieval, llm = _build_service(enable_bank_serving=True)
        generated = await svc.generate_exam_practice(
            ExamPracticeGenerateRequest(
                subject_id=subject.id,
                mode="MODULE_PRACTICE",
                module="Module 2",
                concept_id=concept.id,
                question_count=5,
            ),
            user=user,
            db=session,
        )
        assert generated.question_source == "bank"
        assert len(llm.prompts) == 0
        assert len(retrieval.queries) == 0

        answers_payload: List[QuizSubmitAnswerItem] = []
        for q in generated.questions:
            if q.question_type == "MCQ":
                answers_payload.append(QuizSubmitAnswerItem(question_id=q.id, answer="alpha"))
            else:
                answers_payload.append(
                    QuizSubmitAnswerItem(
                        question_id=q.id,
                        answer=(
                            "Alpha-Beta pruning eliminates suboptimal game tree branches early "
                            "and still preserves exact minimax optimal decision move."
                        ),
                    )
                )

        submit_resp = await svc.submit_exam_practice(
            practice_id=generated.id,
            answers=answers_payload,
            user=user,
            db=session,
        )
        assert submit_resp.correct_answers == 5
        assert submit_resp.score == pytest.approx(5.0)

        # Deterministic grading must have been used (no LLM calls)
        ans_rows = list(
            (await session.execute(select(QuizAnswer).where(QuizAnswer.attempt_id == submit_resp.attempt_id)))
            .scalars()
            .all()
        )
        assert len(ans_rows) == 5
        assert all(a.evaluated_by == "DETERMINISTIC" for a in ans_rows)
        assert len(llm.prompts) == 0

        # AnswerEvents capture both concept_id and bank_item_id
        evts = list(
            (await session.execute(select(AnswerEvent).where(AnswerEvent.quiz_attempt_id == submit_resp.attempt_id)))
            .scalars()
            .all()
        )
        assert len(evts) == 5
        assert {e.bank_item_id for e in evts} == {it.id for it in all_bank_items}
        assert all(e.concept_id == concept.id for e in evts)

        # Item stats CLI aggregator picks up all items cleanly
        stats = await load_and_compute_item_stats(subject=subject.code, min_attempts=1, db=session)
        by_id = {s.item_id: s for s in stats}
        for it in all_bank_items:
            assert str(it.id) in by_id
            assert by_id[str(it.id)].attempts == 1
            assert by_id[str(it.id)].correct_rate == pytest.approx(1.0)
